#!/usr/bin/env python3
"""CLI and Photoshop JSON worker entry point. Use .venv/bin/python."""
import os
import subprocess
import sys
from pathlib import Path

# JSON diagnostics redirected by Windows Photoshop must remain UTF-8,
# including Vietnamese paths on machines using a legacy ANSI code page.
if sys.platform == 'win32':
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8', errors='replace')

_NON_RETRYABLE_OPS = frozenset((
    'translation_run_group', 'translation_review_group', 'translation_autopilot',
    'translation_visual_ocr_page', 'translation_visual_ocr_batch',
    'translation_visual_qa', 'translation_visual_qa_preview',
    'translation_address_step', 'translation_auto_shorten',
    'translation_memory', 'translation_cast_analyse',
    'translation_repair_quote', 'translation_repair_slip',
    'translation_verify_sources',
))


def _request_operation(req_path: Path) -> str:
    try:
        import json
        return str(json.loads(req_path.read_text(encoding='utf-8')).get('operation') or '')
    except Exception:
        return ''


def _run_guarded_worker(argv: list[str]) -> int:
    try:
        req_idx = argv.index("--request")
        res_idx = argv.index("--response")
        req_path = Path(argv[req_idx + 1])
        res_path = Path(argv[res_idx + 1])
    except (ValueError, IndexError):
        from manga_ai.cli import main
        return main(argv)

    if '--prefer-daemon' in argv:
        argv = [arg for arg in argv if arg != '--prefer-daemon']
        from manga_ai.daemon_client import offer_job
        try:
            if offer_job(Path(__file__), req_path, res_path):
                return 0
        except OSError:
            # If ownership cannot be established or job was already cleaned up,
            # do not risk duplicate work or resurrecting a removed job folder.
            if not req_path.is_file() or res_path.is_file() or req_path.parent.joinpath('worker.claim').exists():
                return 0
    if not req_path.is_file() or res_path.is_file():
        return 0
    from manga_ai.io import write_json
    env = os.environ.copy()
    env["MTA_WORKER_INNER"] = "1"
    cancel_path = req_path.parent / "cancel"
    if cancel_path.exists():
        if req_path.parent.is_dir():
            write_json(res_path, {"ok": False, "error": "Đã hủy", "type": "ValueError"})
        return 1
    max_runs = 1 if _request_operation(req_path) in _NON_RETRYABLE_OPS else 2
    last_rc = 1
    for _attempt in range(max_runs):
        if not req_path.is_file() or res_path.is_file():
            return 0
        proc = subprocess.run([sys.executable, __file__, *argv], env=env)
        last_rc = proc.returncode
        if res_path.exists() or cancel_path.exists() or not req_path.parent.is_dir():
            return last_rc
    if not res_path.exists() and req_path.parent.is_dir():
        write_json(res_path, {
            "ok": False,
            "error": f"Worker process terminated unexpectedly (exit code {last_rc})",
            "type": "RuntimeError",
        })
    return last_rc


if __name__ == "__main__":
    if (
        os.environ.get("MTA_WORKER_INNER") != "1"
        and "--request" in sys.argv[1:]
        and "--response" in sys.argv[1:]
    ):
        raise SystemExit(_run_guarded_worker(sys.argv[1:]))
    from manga_ai.cli import main
    raise SystemExit(main())
