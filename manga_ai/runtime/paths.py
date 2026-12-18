"""Centralized runtime path resolution for MMT (repo, work, models, app data).

Defaults stay 100% backward-compatible with ``<repo>/work`` and ``<repo>/models``
so ``Photoshop_Typeset.jsx`` and existing tests behave identically when no
environment variables are set. ``MMT Desktop`` sets ``MMT_APP_DATA_DIR``,
``MMT_WORK_DIR``, ``MMT_DAEMON_STATE`` and optionally ``MMT_MODELS_DIR`` so
packaged ``.app`` bundles remain completely read-only and isolated from the
Photoshop panel's warm daemon.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

_DEFAULT_REPO_ROOT = Path(__file__).resolve().parents[2]


def _env_path(name: str) -> Path | None:
    raw = os.environ.get(name)
    if not raw or not raw.strip():
        return None
    return Path(raw.strip()).expanduser()


def repo_root(default: Path | str | None = None) -> Path:
    env = _env_path('MMT_ROOT')
    if env is not None:
        return env
    if default is not None:
        return Path(default)
    return _DEFAULT_REPO_ROOT


def app_data_dir(default_root: Path | str | None = None) -> Path:
    env = _env_path('MMT_APP_DATA_DIR')
    if env is not None:
        return env
    work = _env_path('MMT_WORK_DIR')
    if work is not None:
        return work
    return repo_root(default_root) / 'work'


def work_dir(default_root: Path | str | None = None) -> Path:
    env = _env_path('MMT_WORK_DIR')
    if env is not None:
        return env
    data = _env_path('MMT_APP_DATA_DIR')
    if data is not None:
        return data
    return repo_root(default_root) / 'work'


def pages_dir(default_root: Path | str | None = None) -> Path:
    return work_dir(default_root) / 'pages'


def jobs_dir(default_root: Path | str | None = None) -> Path:
    return work_dir(default_root) / 'jobs'


def thumbs_dir(default_root: Path | str | None = None) -> Path:
    return work_dir(default_root) / 'thumbs'


def daemon_state_path(default_root: Path | str | None = None) -> Path:
    env = _env_path('MMT_DAEMON_STATE')
    if env is not None:
        return env
    return work_dir(default_root) / 'daemon.json'


def models_dir(default_root: Path | str | None = None) -> Path:
    env = _env_path('MMT_MODELS_DIR')
    if env is not None:
        return env
    return repo_root(default_root) / 'models'


def model_manifest_path(default_root: Path | str | None = None) -> Path:
    candidate = models_dir(default_root) / 'manifest.json'
    if candidate.is_file():
        return candidate
    return repo_root(default_root) / 'models' / 'manifest.json'


def model_path(*parts: str, default_root: Path | str | None = None) -> Path:
    return models_dir(default_root).joinpath(*parts)


def resolve_asset(rel_path: str | Path, default_root: Path | str | None = None) -> Path:
    text = Path(rel_path).as_posix()
    if text == 'models':
        return models_dir(default_root)
    if text.startswith('models/'):
        return models_dir(default_root) / text[len('models/'):]
    return repo_root(default_root) / rel_path


def resolve_override(current, default_at_import: Path, resolver):
    """Honor unittest monkeypatches (including Mock objects) while staying env-dynamic."""
    if current is not default_at_import:
        if not isinstance(current, (str, os.PathLike)) or Path(current) != Path(default_at_import):
            return current
    return Path(resolver())


def keys_dir() -> Path:
    env = _env_path('MMT_KEYS_DIR')
    if env is not None:
        return env
    return Path.home() / '.manga_typesetter'


def photoshop_lock_path() -> Path:
    env = _env_path('MMT_PHOTOSHOP_LOCK')
    if env is not None:
        return env
    return Path.home() / '.manga_typesetter' / 'photoshop_supervisor.lock'


def _os_library_dir() -> Path:
    if sys.platform == 'darwin':
        return Path.home() / 'Library' / 'Application Support' / 'MangaTypesetterLite'
    if os.name == 'nt':
        base = os.environ.get('APPDATA') or str(Path.home() / 'AppData' / 'Roaming')
        return Path(base) / 'MangaTypesetterLite'
    base = os.environ.get('XDG_CONFIG_HOME') or str(Path.home() / '.config')
    return Path(base) / 'MangaTypesetterLite'


def shared_library_dir() -> Path | None:
    """Shared Photoshop library dir (override or disable via ``MMT_SHARED_LIBRARY_DIR``)."""
    if 'MMT_SHARED_LIBRARY_DIR' in os.environ:
        raw = os.environ.get('MMT_SHARED_LIBRARY_DIR', '').strip()
        if not raw or raw.lower() in ('0', 'none', 'off', 'false'):
            return None
        return Path(raw).expanduser()
    return _os_library_dir()


def user_library_dir() -> Path:
    env = _env_path('MMT_APP_DATA_DIR')
    if env is not None:
        return env / 'library'
    return _os_library_dir()


def easy_settings_path() -> Path:
    return keys_dir() / 'easy_settings.json'


def summary() -> dict[str, str]:
    shared = shared_library_dir()
    return {
        'repo_root': str(repo_root()),
        'app_data_dir': str(app_data_dir()),
        'work_dir': str(work_dir()),
        'models_dir': str(models_dir()),
        'daemon_state': str(daemon_state_path()),
        'library_dir': str(user_library_dir()),
        'shared_library_dir': str(shared) if shared is not None else '',
        'easy_settings': str(easy_settings_path()),
    }
