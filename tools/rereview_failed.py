"""List failed/skipped reviews from the latest run of each translation project.

Add --apply to rerun the review on the signed draft and update the project.
"""

import argparse
from pathlib import Path
import re
import sys

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from manga_ai.project_lock import project_lock
from manga_ai.translation import bilingual, service
from manga_ai.translation.grouping import reading_order


def rereview_project(path, *, apply=False):
    state = service.load(path)
    if not state["runs"]:
        return []
    run = state["runs"][-1]
    _, positions = reading_order(state)
    groups = [group for group in run["groups"]
              if service.dialogue_review_status(group) in service.REREVIEW_STATUSES]
    # Work backwards so changed translations cannot affect the draft signature
    # of a later group that is still waiting to be reviewed.
    groups.sort(key=lambda group: min(positions.get(target["id"], -1)
                                      for target in group["targets"]), reverse=True)
    report = []
    for group in groups:
        status = service.dialogue_review_status(group)
        item = {"group": group["id"], "before": status, "after": status,
                "draft_exists": bilingual.draft_file(path, run, group).is_file()}
        report.append(item)
        if not apply:
            continue
        try:
            result = service.run_group(path, run["id"], group["id"], rereview_only=True)["data"]
        except (OSError, ValueError) as exc:
            item["error"] = str(exc)
        else:
            review = result["attempts"][-1]["dialogue_review"]
            item["after"] = review["status"]
            if review.get("error"):
                item["error"] = review["error"]
    return report


def project_paths(paths):
    projects = set()
    for path in paths:
        if path.is_dir():
            matches = (item for item in path.rglob("project_*.json") if re.fullmatch(r"project_[^.]+\.json", item.name))
            projects.update(item.resolve() for item in matches)
        elif path.is_file():
            projects.add(path.resolve())
        else:
            raise ValueError(f"Không tìm thấy project hoặc thư mục: {path}")
    if not projects:
        raise ValueError("Không tìm thấy file project_*.json")
    return sorted(projects)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", type=Path, nargs="+", metavar="PROJECT_OR_DIR")
    parser.add_argument("--apply", action="store_true", help="Gọi API để rà lại và lưu kết quả vào project.")
    args = parser.parse_args()
    try:
        paths = project_paths(args.paths)
        incomplete = False
        for path in paths:
            if args.apply:
                with project_lock(path):
                    report = rereview_project(path, apply=True)
            else:
                report = rereview_project(path)
            remaining = sum(item["after"] != "completed" for item in report)
            print(f"{path} | {len(report)} nhóm cần rà lại, {remaining} nhóm còn lại", flush=True)
            for item in report:
                message = f"  {item['group']}: {item['before']} → {item['after']}"
                if not item["draft_exists"]:
                    message += " (thiếu checkpoint nháp)"
                if "error" in item:
                    message += f" ({item['error']})"
                print(message, flush=True)
            incomplete |= remaining > 0
    except (OSError, ValueError) as exc:
        parser.exit(1, f"{exc}\n")
    return int(args.apply and incomplete)


if __name__ == "__main__":
    raise SystemExit(main())
