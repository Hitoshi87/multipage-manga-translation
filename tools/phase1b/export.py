"""Export the frozen development comparison from archived MMT projects."""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import random
import shutil
from tempfile import TemporaryDirectory

from PIL import Image

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
WORK = ROOT / "work"
PROJECTS = {31: "f0ff74fc1153db8a", 32: "505f1c4cc14f311e", 33: "ae7096fd75be6aaf"}
RISK = {"speaker_unclear", "ambiguous_reference", "address_terms_changed"}


def read(path):
    return json.loads(path.read_bytes())


def dump(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, indent=1)


def load_volume(vol, state, held, pilot):
    run = state["runs"][-1]
    if str(run["translation_quality_version"]) != "4":
        raise ValueError("Expected V4")
    pages = sorted(state["pages"], key=lambda p: p["ordinal"])
    ordered = [(p, s) for p in pages for s in sorted(p["segments"], key=lambda s: s["order"])
               if s["source_status"] != "excluded"]
    positions = {s["id"]: i for i, (_, s) in enumerate(ordered)}
    folder = WORK / f"chef{vol}_image_compare_20261209"
    jobs, logs = read(folder / "job-edit.json"), read(folder / "result.json")
    edited = {(p["page"], e["id"], p["manifest"]) for p in jobs for e in p["edits"]
              if any(x["id"] == e["id"] and x["after"] == e["after"]
                     for x in logs.get(p["page"], {}).get("edits", []))}
    rows = []
    held_count = 0
    for g in run["groups"]:
        attempt = g["attempts"][-1]
        status = attempt.get("dialogue_review", {}).get("status", "unknown")
        targets = {t["id"]: (i, t) for i, t in enumerate(g["targets"])}
        for r in g["results"]:
            pos, target = targets[r["id"]]
            page = Path(target["page_id"]).stem
            if page in held:
                held_count += 1
                continue
            if r["id"] in pilot or r["id"] not in positions:
                continue
            i = positions[r["id"]]
            p, s = ordered[i]
            if not (target["source_revision"] == s["source_revision"] == r["source_revision"]
                    and target["jp"] == s["jp"] and p["page_id"] == target["page_id"]):
                raise ValueError("Source mismatch: " + s["id"])
            flags = sorted(set(r.get("flags", [])) | set(r.get("qa_warnings", [])))
            draft, review = r["draft_translation"], r["semantic_translation"]
            neighbors = []
            for direction in [-1, 1]:
                for distance in [1, 2]:
                    j = i + direction * distance
                    if not 0 <= j < len(ordered):
                        break
                    np, ns = ordered[j]
                    if Path(np["page_id"]).stem in held or ns["id"] in pilot:
                        break
                    neighbors.append((j, np, ns))
            rows.append(dict(vol=vol, page=page, sid=s["id"], region=s["region_id"], group=g["id"],
                             position=pos, flags=flags, status=status, changed=draft != review,
                             edited=(page, s["region_id"], p["manifest"]) in edited,
                             draft=draft, review=review, source=p, seg=s, neighbors=sorted(neighbors)))
    return rows, held_count


def select(rows, rng):
    selected = []
    used = set()
    quotas = [
        ("risk", 20, lambda r: bool(RISK.intersection(r["flags"]))),
        ("boundary", 20, lambda r: r["position"] in (0, 1, 18, 19)),
        ("historical", 40, lambda r: not r["changed"] and r["edited"]),
        ("changed", 40, lambda r: r["changed"] and r["status"] == "completed"),
    ]
    for label, n, eligible in quotas:
        buckets = defaultdict(list)
        for row in rows:
            if row["sid"] not in used and eligible(row):
                buckets[row["vol"], row["status"], "ocr_suspect" in row["flags"]].append(row)
        keys = list(buckets)
        rng.shuffle(keys)
        for pool in buckets.values():
            rng.shuffle(pool)
        count = 0
        while count < n:
            available = [k for k in keys if buckets[k]]
            if not available:
                raise ValueError(f"Insufficient eligible rows for {label}")
            for k in available[:n-count]:
                row = buckets[k].pop()
                selected.append(dict(row, stratum=label))
                used.add(row["sid"])
                count += 1
    rng.shuffle(selected)
    return selected


def edit_groups(sample, rng):
    sizes = list(Counter(r["group"] for r in sample).items())
    rng.shuffle(sizes)
    ways = {0: ()}
    for group, size in sizes:
        for n, groups in list(ways.items()):
            if n + size <= 60:
                ways.setdefault(n + size, groups + (group,))
    return set(ways[60])


def export(folder, chef, seed):
    rng = random.Random(seed)
    held = read(ROOT / "tools/eval_pages.json")
    pilot = read(WORK / "p2_pilot_25_sandbox/pilot_batch_25.json")
    excluded = {r["segment_id"] for r in pilot["candidates"] + pilot["conflicts"]}
    rows, inputs, held_counts, telemetry, policies = [], {}, {}, {}, {}
    for vol in (*PROJECTS, 35):
        if vol == 35:
            path = chef / "Vol 35 - main 2846331/project_e1732ead21249f9f.json"
        else:
            path, = chef.glob(f"*第{vol}巻/*/project_{PROJECTS[vol]}.json")
        raw = path.read_bytes()
        inputs[vol] = hashlib.sha256(raw).hexdigest()
        state = json.loads(raw)
        telemetry[vol] = []
        for g in state["runs"][-1]["groups"]:
            for idx, a in enumerate(g["attempts"]):
                ir = a.get("dialogue_review", {})
                telemetry[vol].append(dict(group=g["id"], attempt=idx+1, bubbles=len(g["results"]),
                    status=a.get("status"), review_status=ir.get("status"), combined=a.get("usage"),
                    review=ir.get("usage"), complete=a.get("usage_complete"),
                    draft_seconds=a.get("draft_seconds"), review_seconds=a.get("review_seconds"),
                    draft_latency_ms=a.get("latency_ms"), review_latency_ms=ir.get("latency_ms"),
                    review_retry=bool(ir.get("retry_error"))))
        if vol in PROJECTS:
            run = state["runs"][-1]
            profile, = (p["values"] for p in state["profiles"] if p["revision"] == run["profile_revision"])
            policies[vol] = "\n\n".join(profile.get(f,"") for f in ("glossary","address_policy"))
            pool, held_counts[vol] = load_volume(vol, state, held[str(vol)], excluded)
            rows.extend(pool)
    if held_counts != {31: 29, 32: 25, 33: 62}:
        raise ValueError(f"Held-out manifest mismatch: {held_counts}")
    sample = select(rows, rng)
    first_draft = edit_groups(sample, rng)
    editor = folder / "editor"
    assets = editor / "assets"
    assets.mkdir(parents=True)
    key, items, images = {}, [], {}

    def page_image(page):
        digest = page["image_digest"]
        path = Path(page["manifest"]).with_name("original.png")
        if digest not in images:
            if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
                raise ValueError(f"Image mismatch: {path}")
            name = f"assets/page-{len(images)+1}.jpg"
            with Image.open(path) as im:
                im.convert("L").save(editor / name, quality=88)
            images[digest] = name
        return images[digest]

    for n, row in enumerate(sample, 1):
        sid = f"B{n:03}"
        page, seg = row["source"], row["seg"]
        image = page_image(page)
        crop = f"assets/{sid}.png"
        x, y, w, h = seg["box"]
        with Image.open(Path(page["manifest"]).with_name("original.png")) as im:
            if not (w > 0 and h > 0 and 0 <= x <= im.width-w and 0 <= y <= im.height-h):
                raise ValueError(f"Invalid box: {sid}")
            im.crop((x,y,x+w,y+h)).save(editor / crop)
        a_draft = bool(rng.getrandbits(1))
        a, b = (row["draft"], row["review"]) if a_draft else (row["review"], row["draft"])
        first = "A" if (row["group"] in first_draft) == a_draft else "B"
        context = [dict(before=jseg["page_ordinal"] < seg["page_ordinal"] or
                        (jp["page_id"] == page["page_id"] and jseg["order"] < seg["order"]),
                        jp=jseg["jp"], image=page_image(jp)) for _, jp, jseg in row["neighbors"]]
        items.append(dict(id=sid, jp=seg["jp"], crop=crop, image=image, context=context, policy=policies[row["vol"]],
                          box=seg["box"], A=a, B=b, first=first))
        key[sid] = {k:row[k] for k in ("sid","vol","page","region","group","status","position",
                                         "flags","stratum","edited","changed")}
        key[sid].update(A="draft" if a_draft else "review", first=first)
    batch = hashlib.sha256(dump([items,key,inputs]).encode()).hexdigest()
    (editor / "items.js").write_text("const batch = " + dump(dict(id=batch,items=items)) + ";\n")
    for name in ["index.html","rate.js"]:
        shutil.copyfile(HERE / name, editor / name)
    (folder / "key.json").write_text(dump(dict(version=1,batch=batch,seed=seed,inputs=inputs,
                                              held=held_counts,items=key,telemetry=telemetry)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chef", type=Path, required=True, help="Thư mục nguồn The Chef được phép dùng cho benchmark.")
    parser.add_argument("--seed", type=int, default=20261210)
    parser.add_argument("--output", type=Path, default=WORK / "translation_v4_phase1b_dev")
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Output already exists. Choose a new directory.")
    with TemporaryDirectory(dir=args.output.parent) as tmp:
        staging = Path(tmp) / "pack"
        export(staging, args.chef, args.seed)
        staging.rename(args.output)
