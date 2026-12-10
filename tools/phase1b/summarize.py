"""Decode an editor export locally. Only confirmed ballots contribute quality labels."""
import argparse
from collections import Counter, defaultdict
import json
import math
from pathlib import Path
from statistics import median

WEIGHT = {"Minor": 1, "Major": 2, "Critical": 3}
AXES = set("meaning omission addition speaker addressee wrong_hierarchy intra_scene_drift directional_mismatch glossary terminology continuity propagation naturalness".split())


def rate(n, d):
    return round(n * 100 / d, 3) if d else None


def distance(a, b):
    previous = list(range(len(b)+1))
    for i, x in enumerate(a, 1):
        current = [i]
        for j, y in enumerate(b, 1):
            current.append(min(current[-1]+1, previous[j]+1, previous[j-1]+(x != y)))
        previous = current
    return previous[-1] / max(1,len(a),len(b))


def operational(records):
    last = {r["group"]:r for r in records}
    bubbles = sum(r["bubbles"] for r in last.values())
    result = dict(groups=len(last), bubbles=bubbles, attempts=len(records),
                  statuses=Counter(r["status"] for r in records),
                  review_groups=Counter(r["review_status"] or "unknown" for r in last.values()),
                  review_bubbles=Counter(), extra_group_attempts=len(records)-len(last),
                  observed_review_retries=sum(r["review_retry"] for r in records),
                  incomplete_usage=sum(r["complete"] is not True for r in records))
    for r in last.values():
        result["review_bubbles"][r["review_status"] or "unknown"] += r["bubbles"]
    for arm in ("draft","review"):
        tokens = defaultdict(list)
        for r in records:
            usage = (r["combined"] if arm=="draft" else r["review"]) or {}
            review = r["review"] or {}
            for k in ("prompt_tokens","completion_tokens"):
                if isinstance(usage.get(k),int):
                    value = usage[k]
                    if arm=="draft":
                        value -= review.get(k) or 0
                    tokens[k].append(value)
            for parent, k in (("prompt_tokens_details","cached_tokens"),("prompt_tokens_details","image_tokens"),
                              ("completion_tokens_details","reasoning_tokens")):
                v = (usage.get(parent) or {}).get(k)
                if isinstance(v,int):
                    tokens[k].append(v)
        seconds = [r[arm+"_seconds"] for r in records if r[arm+"_seconds"] is not None]
        latencies = sorted(r[arm+"_latency_ms"] for r in records if r[arm+"_latency_ms"] is not None)
        result[arm] = dict(observed_tokens={k:sum(v) for k,v in tokens.items()},
                           token_observations={k:len(v) for k,v in tokens.items()},
                           observed_tokens_per_100={k:rate(sum(v),bubbles) for k,v in tokens.items()},
                           seconds=sum(seconds) if seconds else None, seconds_observations=len(seconds),
                           latency_observations=len(latencies), latency_p50_ms=median(latencies) if latencies else None,
                           latency_p95_ms=latencies[math.ceil(.95*len(latencies))-1] if latencies else None)
    return result


def ballot_valid(r, q):
    if not all(isinstance(r.get(k),str) and r[k].strip() for k in ("speaker","addressee","final")):
        return False
    if r.get("visual") not in ("Có","Không","Chưa rõ") or r.get("winner") not in ("A","B","Ngang nhau"):
        return False
    if q["A"]==q["B"] and r["winner"]!="Ngang nhau":
        return False
    for k in ("semantic_ms","overhead_ms","excluded_gaps"):
        if type(r.get(k)) is not int or r[k]<0:
            return False
    for t in r["terms"]:
        if (t["scope"] not in ("glossary","chapter") or
                any(not t[k].strip() for k in ("jp","A","B")) or
                any(t[side+"_use"] not in ("ok","error") for side in ("A","B"))):
            return False
    return all(isinstance(r.get("errors",{}).get(arm),list) and
               all(e["axis"] in AXES and e["severity"] in WEIGHT and e["root"] in ("OCR_root","Translation_root")
                   for e in r["errors"][arm]) for arm in ("A","B"))


def summarize(pack, progress):
    key = json.loads((pack / "key.json").read_text())
    payload = (pack / "editor/items.js").read_text().removeprefix("const batch = ").removesuffix(";\n")
    batch = json.loads(payload)
    source = {q["id"]:q for q in batch["items"]}
    if batch["id"]!=key["batch"] or progress.get("batch")!=key["batch"] or progress.get("version")!=1:
        raise ValueError("Sai phiên bản hoặc batch")
    rows = progress["rows"]
    if set(rows)-source.keys():
        raise ValueError("ID ngoài gói")
    metrics = defaultdict(Counter)
    by_arm = defaultdict(lambda:defaultdict(Counter))
    effort = defaultdict(lambda:defaultdict(Counter))
    concepts = defaultdict(list)
    segments = defaultdict(Counter)
    for sid, r in rows.items():
        if r["stage"] not in ("done","edit","compare"):
            raise ValueError("Giai đoạn sai: "+sid)
        if r["stage"]!="done":
            continue
        q, k = source[sid], key["items"][sid]
        if not ballot_valid(r,q):
            raise ValueError("Phiếu chưa hợp lệ: "+sid)
        status = k["status"]
        totals = metrics[status]
        totals["ballots"]+=1
        totals["stratum_"+k["stratum"]]+=1
        segment = segments[f"{status}/vol{k['vol']}/{k['stratum']}"]
        segment["ballots"] += 1
        if k["changed"]:
            totals["changed"]+=1
            winner = r["winner"]
            effect = "Neutral" if winner=="Ngang nhau" else ("Helped" if (winner=="A")==(k["A"]=="review") else "Hurt")
            totals[effect]+=1
            segment[effect]+=1
            if "address_terms_changed" in k["flags"]:
                totals["address_terms_changed_"+effect]+=1
        boundary = "boundary" if k["position"] in (0,1,18,19) else "interior"
        for side in ("A","B"):
            arm = k["A"] if side=="A" else ("draft" if k["A"]=="review" else "review")
            counts = by_arm[status][arm]
            axes = {e["axis"] for e in r["errors"][side]}
            for axis in axes:
                counts["bubbles_"+axis]+=1
            wrong = bool(axes & {"speaker","addressee"})
            warned = bool(set(k["flags"]) & {"speaker_unclear","ambiguous_reference"})
            counts["role_error"]+=wrong
            counts["role_warning"]+=warned
            counts["role_error_and_warning"]+=wrong and warned
            counts["role_error_visual_"+r["visual"]]+=wrong
            counts["visual_"+r["visual"]]+=1
            counts[boundary+"_n"]+=1
            counts[boundary+"_error"]+=bool(axes & {"meaning","omission","addition","wrong_hierarchy",
                "intra_scene_drift","directional_mismatch","glossary","terminology","continuity","propagation"})
            counts["normalized_distance_sum"]+=distance(q[side],r["final"])
            for e in r["errors"][side]:
                counts[e["severity"]]+=1
                counts[e["root"]+"_"+e["severity"]]+=1
                counts[e["root"]+"_penalty"]+=WEIGHT[e["severity"]]
            for term in r["terms"]:
                wrong_term = term[side+"_use"] == "error"
                if term["scope"]=="glossary":
                    counts["glossary_occurrences"]+=1
                    counts["glossary_violations"]+=wrong_term
                else:
                    concepts[status,arm,k["vol"],term["jp"].strip()].append(
                        (sid,term[side].strip(),wrong_term))
            if side==q["first"]:
                t = effort[status][arm]
                t["n"]+=1
                t["zero_edits"]+=q[side]==r["final"]
                for field in ("semantic_ms","overhead_ms","excluded_gaps"):
                    t[field]+=r[field]
    for (status,arm,vol,jp),uses in concepts.items():
        if len({sid for sid,_,_ in uses})>=2:
            c = by_arm[status][arm]
            c["repeated_concepts"]+=1
            c["inconsistent_concepts"]+=len({vi for _,vi,_ in uses})>1 and any(err for _,_,err in uses)
    for status, arms in by_arm.items():
        for c in arms.values():
            n = metrics[status]["ballots"]
            c["glossary_violation_pct"] = rate(c["glossary_violations"],c["glossary_occurrences"])
            c["terminology_drift_pct"] = rate(c["inconsistent_concepts"],c["repeated_concepts"])
            c["role_warning_precision_pct"] = rate(c["role_error_and_warning"],c["role_warning"])
            c["role_warning_recall_pct"] = rate(c["role_error_and_warning"],c["role_error"])
            for field in [*WEIGHT,"Translation_root_penalty","OCR_root_penalty"]:
                c[field+"_per_100"] = rate(c[field],n)
            for axis in sorted(AXES):
                c["bubbles_"+axis+"_per_100"] = rate(c["bubbles_"+axis],n)
            c["mean_normalized_distance"] = c["normalized_distance_sum"]/n
            for label in ("boundary","interior"):
                c[label+"_error_pct"] = rate(c[label+"_error"],c[label+"_n"])
            if c["boundary_n"] and c["interior_n"]:
                c["boundary_minus_interior_pp"] = c["boundary_error_pct"]-c["interior_error_pct"]
        for arm,t in effort[status].items():
            for field in ("semantic_ms","overhead_ms"):
                t[field+"_minutes_per_100"] = rate(t[field]/60000,t["n"])
            t["zero_edit_pct"] = rate(t["zero_edits"],t["n"])
        for effect in ("Helped","Hurt","Neutral"):
            metrics[status][effect+"_pct_changed"] = rate(metrics[status][effect],metrics[status]["changed"])
    paired = {}
    for status, arms in by_arm.items():
        def serious(c):
            return c["Translation_root_Critical"] + c["Translation_root_Major"]
        edits = effort[status]
        paired[status] = dict(translation_serious_errors_avoided_per_100=rate(
            serious(arms["draft"])-serious(arms["review"]),metrics[status]["ballots"]),
            observed_semantic_minutes_saved_per_100=(
                edits["draft"]["semantic_ms_minutes_per_100"]-edits["review"]["semantic_ms_minutes_per_100"]
                if "draft" in edits and "review" in edits else None))
    confirmed = sum(m["ballots"] for m in metrics.values())
    return dict(batch=key["batch"], confirmed=confirmed, remaining=len(source)-confirmed,
                paired_sample_deltas=paired, sample_review_status=Counter(k["status"] for k in key["items"].values()),
                volume_stratum_status=segments, by_review_status=metrics, errors_by_status_and_arm=by_arm, effort_by_status_and_arm=effort,
                archive_by_volume={v:operational(records) for v,records in key["telemetry"].items()},
                lettering_minutes=None, billed_usd=None)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pack",type=Path)
    parser.add_argument("progress",type=Path,nargs="?",help="JSON exported by editor")
    args=parser.parse_args()
    progress=json.loads(args.progress.read_text()) if args.progress else dict(version=1,rows={},
        batch=json.loads((args.pack/"key.json").read_text())["batch"])
    print(json.dumps(summarize(args.pack,progress),ensure_ascii=False,indent=2,allow_nan=False))
