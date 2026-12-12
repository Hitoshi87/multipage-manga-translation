"""Benchmark The Chef translations against recorded human edits.

The default reads saved project results. Use --live on each pipeline version for
a controlled rerun of the same sample with the normal translation service.
Compare live reports with matching sample source digests and models. Archived
timings and token counts include whole groups that may span unsampled pages.
Live profiles derive examples and names from the local edit jobs outside the evaluation split.
"""

import argparse
from difflib import SequenceMatcher
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory
import unicodedata

ROOT = Path(__file__).resolve().parents[1]
if __package__ in (None, ""):
    sys.path.insert(0, str(ROOT))

from manga_ai.held_out import load_held_out_pages
from manga_ai.io import read_json, write_json
from manga_ai.runtime.resources import sha256_file
from manga_ai.translation import service
from manga_ai.translation.dialogue import strip_honorifics
from manga_ai.translation.prompts import STYLE_EXAMPLES_LIMIT, chef_profile
from manga_ai.translation.qa import qa_warnings
from tools.build_style_bank import checked_names, glossary_name_lines, read_edits, style_bank as build_style_bank

PROJECT_FILES = {
    31: "project_f0ff74fc1153db8a.json",
    32: "project_505f1c4cc14f311e.json",
    33: "project_ae7096fd75be6aaf.json",
}
CHEF_FORBIDDEN_TERMS = ("Ajizawa",)
QA_METRICS = {
    "forbidden_terms": "glossary_leftover",
    "honorific_left": "honorific_left",
    "ai_appositive": "ai_appositive",
    "choppy_commas": "choppy_commas",
}


def load_gold(repo):
    gold = {}
    manifests = {}
    for vol in PROJECT_FILES:
        path = repo / f"work/chef{vol}_image_compare_20261209/job-edit.json"
        for page in read_json(path):
            manifests[(vol, page["page"])] = Path(page["manifest"]).resolve()
            for edit in page["edits"]:
                key = (vol, page["page"], edit["id"])
                if key in gold:
                    raise ValueError(f"Bóng bị lặp trong tập chuẩn: {key}")
                gold[key] = {
                    "vol": vol, "page": page["page"], "id": edit["id"],
                    "old": edit["old"], "good": edit["after"], "reason": edit["reason"],
                }
    return gold, manifests


def live_profile(profile, names, style_bank):
    aliases = "Ajizawa → Ajisawa"
    glossary = profile["glossary"]
    existing = set(glossary.splitlines())
    names_to_add = [line for line in glossary_name_lines(names) if line not in existing]
    glossary = "\n\n".join(filter(None, (
        glossary, aliases if aliases not in existing else "", "\n".join(names_to_add),
    )))
    examples = profile.get("style_examples", "").strip()
    for index in range(max(map(len, style_bank.values()), default=0)):
        for pairs in style_bank.values():
            if index < len(pairs):
                pair = pairs[index]
                line = f"{pair['old']} → {pair['new']}"
                combined = "\n".join(filter(None, (examples, line)))
                if line not in examples.splitlines() and len(combined) <= STYLE_EXAMPLES_LIMIT:
                    examples = combined
    return chef_profile({
        **profile, "glossary": glossary, "style_examples": examples,
        "forbidden_terms": list(dict.fromkeys([*profile.get("forbidden_terms", []), *CHEF_FORBIDDEN_TERMS])),
    }, benchmark=True)


def translate_sample(state, pages, profile):
    with TemporaryDirectory(prefix="mmt-eval-") as directory:
        copy_path = Path(directory) / "project.json"
        service.save(copy_path, {**state, "pages": pages, "runs": []})
        service.save_profile(copy_path, profile)
        run = service.prepare(copy_path)["data"]
        for group in run["groups"]:
            service.run_group(copy_path, run["id"], group["id"])
        return service.load(copy_path)


def sampled_output(state, pages, vol, forbidden_terms=()):
    run = state["runs"][-1]
    sampled = {
        segment["id"]: (page, segment)
        for page in pages for segment in page["segments"]
    }
    results = {}
    groups = []
    for group in run["groups"]:
        targets = {target["id"] for target in group["targets"]}
        if targets.isdisjoint(sampled):
            continue
        attempt = group["attempts"][-1] if group["attempts"] else {}
        groups.append({
            "id": group["id"], "status": group["status"],
            "review_status": attempt.get("dialogue_review", {}).get("status"),
            "sampled_targets": len(targets & sampled.keys()),
            "total_targets": len(targets),
            "usage": {key: value for key, value in (attempt.get("usage") or {}).items()
                      if key in ("prompt_tokens", "completion_tokens", "total_tokens")},
            "usage_complete": attempt.get("usage_complete"),
            "draft_seconds": attempt.get("draft_seconds"),
            "review_seconds": attempt.get("review_seconds"),
            "latency_ms": attempt.get("latency_ms"),
            "model_returned": attempt.get("model_returned"),
        })
        results.update((row["id"], row) for row in group["results"] if row["id"] in sampled)

    rows = {}
    for segment_id, (page, segment) in sampled.items():
        key = (vol, Path(page["page_id"]).stem, segment["region_id"])
        row = results.get(segment_id)
        excluded = service.model_excluded(segment)
        valid = row is not None and service.same_source(row, segment, allow_model_exclusion=excluded)
        text = None
        if excluded:
            text = ""
        elif valid:
            text = row["semantic_translation"]
        warnings = qa_warnings(segment.get("jp") or "", text, forbidden_terms=forbidden_terms) if text else []
        if text and strip_honorifics(text)[1]:
            warnings.append("honorific_left")
        rows[key] = {
            "vol": key[0], "page": key[1], "id": key[2],
            "vi": text, "flags": row.get("flags", []) if valid else [],
            "qa_warnings": row.get("qa_warnings", []) if valid else [],
            "output_qa_warnings": sorted(set(warnings) & set(QA_METRICS.values())),
            "auto_excluded": excluded,
        }
    return rows, groups


def score(gold, rows, groups):
    def normalize(text):
        return " ".join(unicodedata.normalize("NFC", text).split())

    comparisons = []
    for key, edit in gold.items():
        row = rows.get(key)
        text = row["vi"] if row else None
        expected = normalize(edit["good"])
        old_score = SequenceMatcher(None, normalize(edit["old"]), expected, autojunk=False).ratio()
        new_score = (
            SequenceMatcher(None, normalize(text), expected, autojunk=False).ratio()
            if text is not None else None
        )
        comparisons.append({**edit, "vi": text, "old_similarity": old_score, "new_similarity": new_score})

    scored = [item for item in comparisons if item["new_similarity"] is not None]
    exact = sum(item["new_similarity"] == 1 for item in scored)
    missing = len(gold) - len(scored)
    tokens = []
    seconds = []
    for group in groups:
        usage = group["usage"]
        total = usage.get("total_tokens")
        if total is None and all(type(usage.get(k)) is int for k in ("prompt_tokens", "completion_tokens")):
            total = usage["prompt_tokens"] + usage["completion_tokens"]
        tokens.append(total)
        draft = group["draft_seconds"]
        if draft is None and group["latency_ms"] is not None:
            draft = group["latency_ms"] / 1000
        if group["review_status"] in ("completed", "failed") and group["review_seconds"] is None:
            seconds.append(None)
        else:
            seconds.append(draft + (group["review_seconds"] or 0) if draft is not None else None)

    summary = {
        "sampled_bubbles": len(rows),
        "bubbles_with_output": sum(row["vi"] is not None for row in rows.values()),
        "gold_bubbles": len(gold),
        "gold_missing_output": missing,
        "closer_to_gold": sum(item["new_similarity"] > item["old_similarity"] for item in scored),
        "further_from_gold": sum(item["new_similarity"] < item["old_similarity"] for item in scored),
        "unchanged_similarity": sum(item["new_similarity"] == item["old_similarity"] for item in scored),
        "exact_gold": exact,
        "known_nonmatching_or_missing_per_100_sampled": round(100 * (len(gold) - exact) / len(rows), 2) if rows else None,
        "needs_review": sum("needs_review" in row["flags"] for row in rows.values()),
        "dialogue_review_failed_bubbles": sum("dialogue_review_failed" in row["qa_warnings"] for row in rows.values()),
        "dialogue_review_failed_groups": sum(group["review_status"] == "failed" for group in groups),
        "dialogue_review_skipped_groups": sum(group["review_status"] == "skipped_input_limit" for group in groups),
        "no_dialogue_auto_excluded": sum(row.get("auto_excluded", False) for row in rows.values()),
        **{metric: sum(code in row.get("output_qa_warnings", []) for row in rows.values())
           for metric, code in QA_METRICS.items()},
        "groups_with_sampled_targets": len(groups),
        "groups_also_covering_other_pages": sum(g["sampled_targets"] < g["total_targets"] for g in groups),
        "api_tokens_recorded": sum(value for value in tokens if value is not None) if any(value is not None for value in tokens) else None,
        "groups_with_incomplete_token_data": sum(
            value is None or group["usage_complete"] is False for value, group in zip(tokens, groups)
        ),
        "api_seconds_recorded": round(sum(value for value in seconds if value is not None), 3) if any(value is not None for value in seconds) else None,
        "groups_with_incomplete_timing": seconds.count(None),
    }
    return summary, comparisons


def evaluate(variant, chef_root, repo=ROOT, live=False):
    selection = {int(vol): sorted(pages) for vol, pages in load_held_out_pages(repo / "tools/eval_pages.json").items()}
    gold, manifests = load_gold(repo)
    if live:
        # Rebuild examples from provenance-bearing edits; legacy banks contain only text pairs.
        edits = list(read_edits(repo))
        excluded = {str(vol): pages for vol, pages in selection.items()}
        verified_names = checked_names(edits, read_json(repo / "tools/verified_names.json"), excluded)
        style_bank = build_style_bank(edits, excluded)
    datasets = []
    for vol, names in selection.items():
        filename = PROJECT_FILES[vol]
        paths = list(chef_root.glob(f"*第{vol}巻/*/{filename}"))
        if len(paths) != 1:
            raise ValueError(f"Cần đúng một project Vol {vol}, tìm thấy {len(paths)}: {filename}")
        state = service.load(paths[0])
        pages = [page for page in state["pages"] if Path(page["page_id"]).stem in names]
        if sorted(Path(page["page_id"]).stem for page in pages) != sorted(names):
            raise ValueError(f"Thiếu hoặc trùng trang mẫu trong project Vol {vol}")
        for page in pages:
            if Path(page["manifest"]).resolve() != manifests.get((vol, Path(page["page_id"]).stem)):
                raise ValueError(f"Manifest không khớp tập chuẩn: Vol {vol} / {page['page_id']}")
            if live:
                image = Path(page["manifest"]).parent / "original.png"
                if not image.is_file() or sha256_file(image) != page["image_digest"]:
                    raise ValueError(f"Ảnh nguồn thiếu hoặc đã đổi: Vol {vol} / {page['page_id']}")
        datasets.append((vol, state, pages, filename))

    picked_gold = {key: edit for key, edit in gold.items() if key[1] in selection.get(key[0], ())}
    all_rows, all_groups, projects = {}, [], []
    for vol, state, pages, filename in datasets:
        output = state
        if live:
            configured = live_profile(state["profiles"][-1]["values"], verified_names, style_bank)
            output = translate_sample(state, pages, configured)
        run = output["runs"][-1]
        profile = next(record for record in output["profiles"] if record["revision"] == run["profile_revision"])
        terms = dict.fromkeys([*CHEF_FORBIDDEN_TERMS, *chef_profile(profile["values"], benchmark=True).get("forbidden_terms", [])])
        rows, groups = sampled_output(output, output["pages"] if live else pages, vol, terms)
        all_rows.update(rows)
        all_groups.extend(groups)
        projects.append({
            "vol": vol, "project": filename, "run_id": run["id"], "model": profile["values"]["model"],
            "profile_revision": profile["revision"], "prompt_revision": run.get("compiled_system_revision"),
            "forbidden_terms": list(terms),
            "style_examples_chars": len(profile["values"].get("style_examples", "")),
            "sample_source_digest": service.digest([
                {"page_id": page["page_id"], "image_digest": page["image_digest"],
                 "ordinal": page["ordinal"], "segments": page["segments"]} for page in pages
            ]),
        })
    summary, comparisons = score(picked_gold, all_rows, all_groups)
    return {
        "variant": variant, "mode": "live" if live else "archived",
        "pages": selection, "projects": projects, "gold_total": len(gold),
        "summary": summary, "comparisons": comparisons, "groups": all_groups,
        "translations": list(all_rows.values()),
    }


def render_markdown(report):
    def cell(text):
        if text is None:
            return "Chưa có bản dịch"
        if not text.strip():
            return "*(trống)*"
        return text.replace("\\", "\\\\").replace("|", "\\|").replace("\n", "<br>")

    lines = [
        f"# Benchmark {report['variant']} ({report['mode']})",
        "",
        "Cảnh báo định lượng đếm theo bóng trong đầu ra cuối. Độ giống văn bản là chỉ số tham khảo.",
        "",
        "| Chỉ số | Giá trị |",
        "| --- | ---: |",
    ]
    lines.extend(f"| {key} | {value if value is not None else 'N/A'} |" for key, value in report["summary"].items())
    lines.extend(["", "| Vol / Trang / ID | OLD | NEW | GOLD |", "| --- | --- | --- | --- |"])
    for item in report["comparisons"]:
        lines.append(f"| {item['vol']} / {item['page']} / {item['id']} | "
                     f"{cell(item['old'])} | {cell(item['vi'])} | {cell(item['good'])} |")
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--variant", required=True, help="Nhãn kết quả, ví dụ baseline hoặc integrated_v2.")
    parser.add_argument("--live", action="store_true", help="Dịch lại trên bản sao project, có gọi API thật.")
    parser.add_argument("--project-root", type=Path, required=True, help="Thư mục dữ liệu benchmark được phép sử dụng.")
    args = parser.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", args.variant):
        parser.error("--variant chỉ nhận chữ cái, chữ số, gạch nối hoặc gạch dưới")
    if not args.live and args.variant != "baseline":
        parser.error("Kết quả lưu sẵn chỉ dùng cho baseline; thêm --live để đo phiên bản đang checkout")
    path = ROOT / "tools/out" / f"eval_{args.variant}.json"
    if path.exists() and read_json(path).get("mode") != ("live" if args.live else "archived"):
        parser.error(f"Nhãn {args.variant} đã dùng cho chế độ khác; hãy chọn nhãn riêng, ví dụ baseline_live")
    try:
        report = evaluate(args.variant, args.project_root, live=args.live)
        write_json(path, report)
        markdown = path.with_suffix(".md")
        markdown.write_text(render_markdown(report), encoding="utf-8")
    except (OSError, ValueError, KeyError, IndexError, StopIteration) as exc:
        parser.exit(1, f"Không chạy được benchmark: {exc}\n")
    print(f"{args.variant} ({report['mode']}) | {sum(map(len, report['pages'].values()))} trang")
    print(f"{'Chỉ số':<47} Giá trị")
    for metric, value in report["summary"].items():
        print(f"{metric:<47} {value if value is not None else 'N/A'}")
    print(path)
    print(markdown)


if __name__ == "__main__":
    main()
