"""Build and verify the explicitly listed MMT source release, including from a source ZIP."""
import argparse
import hashlib
import json
import re
from pathlib import Path, PurePosixPath, PureWindowsPath
import shutil
import sys
from tempfile import TemporaryDirectory
import zipfile

ROOT = Path(__file__).resolve().parents[1]
if __package__ in (None, ''):
    sys.path.insert(0, str(ROOT))
from manga_ai.held_out import SPLIT_SHA256

MANIFEST = 'scripts/source_bundle_files.txt'
# Scan text members as a second check even when the filename has been approved.
PRIVATE_CONTENT = re.compile(
    rb'-----BEGIN (?:[A-Z]+ )?PRIVATE KEY-----|'
    rb'(?:sk-|ghp_|hf_)[A-Za-z0-9_-]{20,}|AIza[A-Za-z0-9_-]{35}|'
    rb'(?i:Bearer [A-Za-z0-9._-]{20,}|(?:api[_-]?key|access[_-]?token)\s*[:=]\s*["\'][A-Za-z0-9._-]{16,})'
)


PRIVATE_PATH = re.compile(
    rb'/(?:Users|home|Volumes)/[A-Za-z0-9_.-]+/|[A-Za-z]:[\\/]+Users[\\/]+[A-Za-z0-9_.-]+[\\/]+',
    re.IGNORECASE,
)


def member(root, name):
    posix = PurePosixPath(name)
    if (not name or name != posix.as_posix() or posix.is_absolute() or
            '..' in posix.parts or '\\' in name or PureWindowsPath(name).drive or ':' in name):
        raise ValueError(f'Invalid source bundle member: {name}')
    path = root / posix
    if any(p.is_symlink() for p in [path, *path.parents] if p.is_relative_to(root)):
        raise ValueError(f'Symlink in source bundle member: {name}')
    if not path.resolve().is_relative_to(root):
        raise ValueError(f'Source path escapes project: {name}')
    if not path.is_file():
        raise FileNotFoundError(f'Missing release member: {name}')
    return path


def source_files(root):
    root = Path(root).resolve()
    names = member(root, MANIFEST).read_text(encoding='utf-8').splitlines()
    if not {MANIFEST, 'tools/eval_pages.json'}.issubset(names) or len(names) != len(set(n.casefold() for n in names)):
        raise ValueError('Invalid release manifest: missing required member or duplicate member')
    return [member(root, name) for name in sorted(names)]


def audit(root):
    root = Path(root).resolve()
    files = source_files(root)
    rows = []
    for path in files:
        name = path.relative_to(root).as_posix()
        if path.stat().st_size > 5 * 1024 * 1024:
            raise ValueError(f'Unexpected large source file: {name}')
        data = path.read_bytes()
        if path.suffix.lower() not in ('.png', '.ttf'):
            if PRIVATE_CONTENT.search(data):
                raise ValueError(f'Potential credential in release member: {name}')
            if PRIVATE_PATH.search(data):
                raise ValueError(f'Personal absolute path in release member: {name}')
        if name == 'tools/eval_pages.json' and hashlib.sha256(data.replace(b'\r\n', b'\n')).hexdigest() != SPLIT_SHA256:
            raise ValueError('Frozen held-out manifest checksum mismatch')
        rows.append({'path': name, 'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest()})
    return files, {'files': rows, 'count': len(rows), 'bytes': sum(row['bytes'] for row in rows)}


def build(root, out):
    root = Path(root).resolve()
    _, report = audit(root)
    inventory = out.with_suffix('.manifest.json')
    archive = out.with_suffix('.zip')
    outputs = (out, inventory, archive)
    if len(set(outputs)) != 3 or any(p.exists() or p.is_symlink() for p in outputs):
        raise FileExistsError('Choose new output directory, ZIP and manifest paths')
    out.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=out.parent) as temp:
        staging = Path(temp) / 'source'
        with zipfile.ZipFile(Path(temp) / 'bundle.zip', 'x', zipfile.ZIP_DEFLATED) as z:
            for row in report['files']:
                name = row['path']
                target = staging / name
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(member(root, name), target)
                if hashlib.sha256(target.read_bytes()).hexdigest() != row['sha256']:
                    raise ValueError(f'Source changed during export: {name}')
                z.write(target, name)
        (Path(temp) / 'inventory.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
        staging.rename(out)
        (Path(temp) / 'inventory.json').rename(inventory)
        (Path(temp) / 'bundle.zip').rename(archive)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path)
    parser.add_argument('--check', action='store_true', help='Audit without writing an export')
    args = parser.parse_args()
    report = build(ROOT, args.out) if args.out else audit(ROOT)[1]
    print(json.dumps({k: v for k, v in report.items() if k != 'files'}))


if __name__ == '__main__':
    main()
