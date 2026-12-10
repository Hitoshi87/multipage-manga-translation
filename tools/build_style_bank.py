"""Build short dialogue examples from The Chef's four manually corrected edit files."""

import argparse
from pathlib import Path
import re
import stat
import sys

ROOT = Path(__file__).resolve().parents[1]
if __package__ in (None, ""):
    sys.path.insert(0, str(ROOT))

from manga_ai.held_out import is_held_out, protected_pages
from manga_ai.io import read_json, write_json
from manga_ai.translation.dialogue import ADDRESS
from manga_ai.translation.qa import qa_warnings

EDIT_JOBS = (
    (31, "image_compare"), (32, "image_compare"), (33, "image_compare"), (31, "dialogue_polish"),
)
REASONS = {
    "appositive": r"đồng vị|mệnh đề phụ",
    "choppy": r"phẩy vụn|phẩy thừa|ngắt vụn",
    "literal_idiom": r"thành ngữ|tục ngữ|dịch (?:từng chữ|sát chữ|đen|máy|theo mặt chữ)|dịch cứng",
    "interjection": r"thán từ|tiếng (?:khóc|cười|hét)|chào tạm biệt|tiếng nấc",
    "address": r"xưng hô|vai vế|tự xưng|người nói|người nghe",
    "name": r"furigana|tên riêng|đọc sai tên|tên (?:công ty|quán)|biển hiệu",
}
LITERAL = re.compile(r"\b(?:điều mà|bị đối xử|con ếch đẻ ra ếch|là cái gì thế)\b", re.I)
INTERJECTION = re.compile(r"^\W*(?:hê|hể|hôô|uia|ụk|hức|chà|áa|ôi|ơ|vâng|à)(?:\W|$)", re.I)
NAME = re.compile(r"\b[A-Z][a-z]+(?: [A-Z][a-z]+)*\b")
LETTER = re.compile(r"[^\W\d_]")


def read_edits(repo):
    for vol, job in EDIT_JOBS:
        path = repo / f"work/chef{vol}_{job}_20261209/job-edit.json"
        for page in read_json(path):
            for edit in page["edits"]:
                yield {**edit, "vol": vol, "page": page["page"], "job": job}


def style_bank(edits, benchmark_pages):
    """Keep WP0's fixed evaluation pages out of the example bank."""
    exclusions = protected_pages(benchmark_pages)
    candidates = {key: {} for key in REASONS}
    for edit in edits:
        if is_held_out(exclusions, edit["vol"], edit["page"]):
            continue
        old, new = (" ".join(edit[key].split()) for key in ("old", "after"))
        if old == new or max(len(old), len(new)) > 150 or not all(LETTER.search(text) for text in (old, new)):
            continue
        reason = edit.get("reason", "")
        improved = set(qa_warnings("", old)) - set(qa_warnings("", new))
        before_sound, after_sound = INTERJECTION.match(old), INTERJECTION.match(new)
        heuristic = {
            "appositive": "ai_appositive" in improved,
            "choppy": "choppy_commas" in improved,
            "literal_idiom": LITERAL.search(old) and not LITERAL.search(new),
            "interjection": before_sound and after_sound and before_sound[0].casefold() != after_sound[0].casefold(),
            "address": ADDRESS.findall(old.lower()) != ADDRESS.findall(new.lower()),
            "name": set(NAME.findall(old)) != set(NAME.findall(new)) and bool(re.search(r"[ぁ-ヿ一-鿿]", reason)),
        }
        for key, pattern in REASONS.items():
            explained = bool(re.search(pattern, reason, re.I))
            inferred = bool(heuristic[key])
            if explained or inferred:
                rank = (len(new) > len(old), not explained, not inferred, max(len(old), len(new)))
                pair = (old, new)
                candidates[key][pair] = min(rank, candidates[key].get(pair, rank))

    bank = {}
    used = set()
    for key, pairs in candidates.items():
        selected = [pair for pair in sorted(pairs, key=lambda pair: (pairs[pair], pair)) if pair not in used][:3]
        used.update(selected)
        bank[key] = [{"old": old, "new": new} for old, new in selected]
    return bank


def checked_names(edits, catalog, benchmark_pages=None):
    exclusions = protected_pages(benchmark_pages)
    names = []
    corrections = {(edit["vol"], edit["page"], edit["id"]): edit["after"]
                   for edit in edits if edit["job"] == "image_compare"}
    for item in catalog["verified_names"]:
        if is_held_out(exclusions, item["vol"], item["page"]):
            continue
        key = (item["vol"], item["page"], item["id"])
        if item["name"] not in corrections.get(key, ""):
            raise ValueError(f"Tên đã đối chiếu không khớp bản sửa Vol {key[0]} {key[1]} {key[2]}: {item['name']}")
        names.append(item)
    return names


def glossary_name_lines(names):
    for item in names:
        source = item["jp"]
        if item.get("furigana"):
            source += f"（{item['furigana']}）"
        yield f"{source} → {item['name']}"


def append_glossary_names(path, series, names):
    library = read_json(path)
    if library.get("schema") != 1:
        raise ValueError("Phiên bản thư viện văn phong không hỗ trợ")
    profiles = [profile for profile in library["profiles"] if profile["name"] == series]
    if len(profiles) != 1:
        raise ValueError(f"Cần đúng một profile có tên {series}")
    profile = profiles[0]
    previous = profile.get("glossary", "")
    existing = set(previous.splitlines())
    lines = []
    for line in glossary_name_lines(names):
        if line not in existing:
            lines.append(line)
            existing.add(line)
    count = len(lines)
    if count:
        heading = "Tên và thuật ngữ đã đối chiếu"
        if heading not in existing:
            lines.insert(0, heading)
        glossary = "\n\n".join(filter(None, (previous.rstrip(), "\n".join(lines))))
        if len(glossary) > 12000:
            raise ValueError("Glossary vượt quá giới hạn 12000 ký tự")
        profile["glossary"] = glossary
        mode = stat.S_IMODE(path.stat().st_mode)
        write_json(path, library)
        path.chmod(mode)
    return count


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "tools/out/style_bank.json")
    parser.add_argument("--dialogue-library", type=Path, help="Nối tên đã đối chiếu vào glossary của profile The Chef.")
    args = parser.parse_args()
    try:
        edits = list(read_edits(ROOT))
        catalog = read_json(ROOT / "tools/verified_names.json")
        names = checked_names(edits, catalog)
        bank = style_bank(edits, read_json(ROOT / "tools/eval_pages.json"))
        write_json(args.out, bank)
        print(f"{sum(map(len, bank.values()))} cặp mẫu từ {len(edits)} sửa tay: {args.out}")
        if args.dialogue_library is not None:
            count = append_glossary_names(args.dialogue_library, catalog["series"], names)
            print(f"{count} tên mới trong glossary của {catalog['series']}")
    except (OSError, ValueError, KeyError) as exc:
        parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    main()
