"""Exercise the portable app after relocation to a Windows Unicode path."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tempfile


def verify_photo(app, original, root):
    sample = root / ('测试 照片' + original.suffix)
    shutil.copy2(original, sample)
    output = root / '中文 输出'
    output.mkdir()
    native = sample.suffix.lower() == '.rw2'
    mode = 'jpg_only' if native else 'rw2_and_jpg'
    subprocess.run([app, '--develop', sample, '-o', output, '--output-mode', mode,
                    '--style', 'natural'], check=True, timeout=900)
    jpg, = output.glob('*.jpg')
    with jpg.open('rb') as stream:
        if stream.read(2) != b'\xff\xd8':
            raise RuntimeError('Expected a published JPEG')
    if not native:
        # A second run must publish a new RW2 and audit without overwriting.
        subprocess.run([app, '--cli', sample, '-o', output], check=True, timeout=900)
        reports = sorted(output.glob('*.json'))
        if len(reports) != 2 or len(list(output.glob('*.RW2'))) != 2:
            raise RuntimeError('Expected two independent RW2 files with audits')
        for path in reports:
            result = json.loads(path.read_text(encoding='utf-8'))
            if result['raw_roundtrip_mismatch_count'] != 0 or result['decoded_samples'] != 24080064:
                raise RuntimeError('RAW verification failed')
    if hashlib.sha256(sample.read_bytes()).digest() != hashlib.sha256(original.read_bytes()).digest():
        raise RuntimeError('Input modified')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--app', type=Path, required=True)
    parser.add_argument('--sample', type=Path)
    parser.add_argument('--rw2', type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix='Lumet Windows 中文 ') as directory:
        root = Path(directory)
        folder = root / '移动后的应用'
        shutil.copytree(args.app.resolve().parent, folder)
        app = folder / args.app.name
        report = root / 'smoke.json'
        subprocess.run([app, '--self-test', report], check=True, timeout=120)
        smoke = json.loads(report.read_text(encoding='utf-8'))
        if not smoke['ok'] or 'cpu_render' not in smoke['checks']:
            raise RuntimeError(smoke)
        subprocess.run([app, '--window-test', root / 'window.json'], check=True, timeout=90)
        window = json.loads((root / 'window.json').read_text(encoding='utf-8'))
        if not window.get('ready'):
            raise RuntimeError(window)
        for kind, sample in [('nef', args.sample), ('rw2', args.rw2)]:
            if sample:
                (root / kind).mkdir()
                verify_photo(app, sample, root / kind)
        record = dict(smoke=smoke, window=window, full_nef_conversion=bool(args.sample),
                      native_rw2_development=bool(args.rw2), relocated_unicode_path=True)
        (args.app.resolve().parent / 'windows-validation.json').write_text(
            json.dumps(record, ensure_ascii=False, indent=2), encoding='utf-8')
        print(json.dumps(record, indent=2))


if __name__ == '__main__':
    main()
