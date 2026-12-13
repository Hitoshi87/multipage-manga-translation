"""Optional isolated detector for MMT. Inference never invokes this installer."""
import argparse
from pathlib import Path
import subprocess
import sys
from tempfile import NamedTemporaryFile
import urllib.request
import venv

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from manga_ai.koharu_highres import HOME, PYTHON, REVISION, SHA256, WEIGHTS
from manga_ai.runtime.resources import sha256_file

URL = f'https://huggingface.co/mayocream/koharu-layout-highres/resolve/{REVISION}/model.safetensors'


def install_weights():
    HOME.mkdir(parents=True, exist_ok=True)
    if WEIGHTS.is_file() and sha256_file(WEIGHTS) == SHA256:
        return
    with NamedTemporaryFile(dir=HOME, suffix='.part', delete=False) as tmp:
        path = Path(tmp.name)
    try:
        with urllib.request.urlopen(URL, timeout=90) as response, path.open('wb') as dest:
            for chunk in iter(lambda: response.read(1024 * 1024), b''):
                dest.write(chunk)
                if dest.tell() > 186458372:
                    raise ValueError('Tệp HighRes lớn hơn bản đã kiểm tra')
        if sha256_file(path) != SHA256:
            raise ValueError('Sai SHA-256 HighRes')
        path.replace(WEIGHTS)
    finally:
        path.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true', help='Kiểm tra ngoại tuyến, không tải gì')
    args = parser.parse_args()
    if not args.check:
        install_weights()
        if not PYTHON.is_file():
            venv.create(HOME / 'runtime', with_pip=True)
        subprocess.run([PYTHON, '-m', 'pip', 'install', '--only-binary=:all:',
                        'rfdetr==1.7.0', 'transformers==5.1.0', 'safetensors'], check=True)
    if not PYTHON.is_file() or not WEIGHTS.is_file() or sha256_file(WEIGHTS) != SHA256:
        raise SystemExit('Thiếu runtime hoặc sai model HighRes')
    subprocess.run([PYTHON, '-I', '-c',
                    'from importlib.metadata import version; '
                    'assert version("rfdetr")=="1.7.0" and version("transformers")=="5.1.0"; '
                    'import torch, cv2, safetensors.torch'], check=True)
    print('Koharu HighRes 1920 OK', REVISION, SHA256)


if __name__ == '__main__':
    main()
