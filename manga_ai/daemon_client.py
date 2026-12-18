"""Lightweight handoff from the Photoshop launcher to a warm local worker."""
import http.client
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

from .io import read_json
from .project_lock import project_lock


def claim_job(request_path):
    if not request_path.is_file():
        return False
    try:
        fd = os.open(request_path.with_name('worker.claim'), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except (FileExistsError, FileNotFoundError):
        return False
    os.close(fd)
    return True


def _enqueue(state_path, request_path, response_path):
    try:
        saved = read_json(state_path)
        if (saved.get('schema') != 2 or saved.get('host') != '127.0.0.1' or
                saved.get('python') != str(Path(sys.executable).resolve()) or
                type(saved.get('port')) is not int or not 1 <= saved['port'] <= 65535 or
                not re.fullmatch(r'[0-9a-f]{48}', saved.get('token', ''))):
            return False
        connection = http.client.HTTPConnection('127.0.0.1', saved['port'], timeout=1.5)
        try:
            connection.request('POST', '/enqueue',
                               json.dumps({'request': str(request_path), 'response': str(response_path)}),
                               {'Authorization': 'Bearer ' + saved['token'], 'Content-Type': 'application/json'})
            return connection.getresponse().status == 202
        finally:
            connection.close()
    except (OSError, ValueError, TypeError, AttributeError, http.client.HTTPException):
        return False


def offer_job(script, request_path, response_path):
    """True if the daemon owns the job. False reserves a safe spawn fallback."""
    request_path, response_path = request_path.resolve(), response_path.resolve()
    job = request_path.parent
    if (request_path.name != 'request.json' or response_path != job / 'response.json' or
            job.parent.name != 'jobs' or job.parent.parent != script.resolve().parent / 'work'):
        return False
    state_path = job.parent.parent / 'daemon.json'
    claimed = job / 'worker.claim'
    if not request_path.is_file() or response_path.is_file():
        return True
    if _enqueue(state_path, request_path, response_path) or claimed.exists() or not request_path.is_file() or response_path.is_file():
        return True
    try:
        with project_lock(state_path, job / 'cancel', poll=.05, timeout=3):
            if not request_path.is_file() or response_path.is_file():
                return True
            if _enqueue(state_path, request_path, response_path) or claimed.exists() or not request_path.is_file():
                return True
            flags = {'creationflags': subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS} if os.name == 'nt' else {'start_new_session': True}
            child = subprocess.Popen([sys.executable, str(script), 'daemon', '--state', str(state_path)],
                                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                     **flags)
            deadline = time.monotonic() + 4.5
            while child.poll() is None and time.monotonic() < deadline and not (job / 'cancel').exists():
                if not request_path.is_file() or response_path.is_file():
                    return True
                if _enqueue(state_path, request_path, response_path) or claimed.exists():
                    return True
                time.sleep(.06)
    except (OSError, RuntimeError):
        pass
    # The HTTP response can time out after acceptance, and the caller may have
    # already consumed and removed the job directory.
    if not request_path.is_file() or response_path.is_file():
        return True
    return not claim_job(request_path)
