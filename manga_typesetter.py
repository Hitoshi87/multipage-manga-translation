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

from manga_ai.cli import main
from manga_ai.io import write_json


def _run_guarded_worker(argv: list[str]) -> int:
    try:
        req_idx = argv.index("--request")
        res_idx = argv.index("--response")
        req_path = Path(argv[req_idx + 1])
        res_path = Path(argv[res_idx + 1])
    except (ValueError, IndexError):
        return main(argv)

    if '--prefer-daemon' in argv:
        argv = [arg for arg in argv if arg != '--prefer-daemon']
        from manga_ai.daemon_client import offer_job
        try:
            if offer_job(Path(__file__), req_path, res_path):
                return 0
        except OSError:
            # If ownership cannot be established, do not risk duplicate work.
            if req_path.parent.joinpath('worker.claim').exists():
                return 0
    env = os.environ.copy()
    env["MTA_WORKER_INNER"] = "1"
    cancel_path = req_path.parent / "cancel"
    if cancel_path.exists():
        write_json(res_path, {"ok": False, "error": "Đã hủy", "type": "ValueError"})
        return 1
    last_rc = 1
    for attempt in range(2):
        proc = subprocess.run([sys.executable, __file__, *argv], env=env)
        last_rc = proc.returncode
        if res_path.exists() or cancel_path.exists():
            return last_rc
    if not res_path.exists():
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
    raise SystemExit(main())
