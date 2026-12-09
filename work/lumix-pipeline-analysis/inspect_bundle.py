"""Read-only inventory of the installed Lab bundle; not a RAW backend.

Run with --probe-load to test native loading in a separate process.
No app binaries or photo-style payloads are copied or modified.
"""
import argparse
import hashlib
import json
from pathlib import Path
import plistlib
import re
import subprocess
import sys


def command(*args):
    result = subprocess.run(args, capture_output=True, text=True, timeout=60)
    if result.returncode:
        raise RuntimeError(f'{args[0]} failed: {result.stderr.strip()}')
    return result.stdout


def binary_info(path):
    data = path.read_bytes()
    loads = command('otool', '-l', str(path))
    platform = re.search(r'cmd LC_BUILD_VERSION\s+cmdsize \d+\s+platform (\d+)', loads)
    encryption = re.search(r'cmd LC_ENCRYPTION_INFO_64\s+cmdsize \d+\s+cryptoff \d+\s+cryptsize \d+\s+cryptid (\d+)', loads)
    return {
        'sha256': hashlib.sha256(data).hexdigest(),
        'bytes': len(data),
        'build_platform_id': int(platform[1]) if platform else None,
        'cryptid': int(encryption[1]) if encryption else None,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--app', type=Path, default=Path('/Applications/LUMIX Lab.app'))
    parser.add_argument('--probe-load', action='store_true')
    args = parser.parse_args()
    root = args.app.resolve()
    wrapped = root / 'WrappedBundle'
    if wrapped.exists():
        root = wrapped.resolve()
    with (root / 'Info.plist').open('rb') as stream:
        info = plistlib.load(stream)
    framework = root / 'Frameworks/TECHOR_FilterKit.framework'
    binary = framework / 'TECHOR_FilterKit'
    symbols = command('nm', '-gU', str(binary))
    demangled = subprocess.run(['xcrun', 'swift-demangle'], input=symbols,
                               capture_output=True, text=True, check=True, timeout=60).stdout
    names = ('readExifAndUnpack', 'getPhotoStyleLUT', 'getPhotStyleCorrectLUT',
             'cnv2Metal16', 'freeAllImageData', 'setValidRect')
    signatures = [line.split(' T ', 1)[1] for line in demangled.splitlines()
                  if ' T ' in line and 'TECHOR_FilterMgr.' in line
                  and any(f'.{name}(' in line for name in names)]
    styles = []
    for path in sorted((root / 'photoStyleLUT/S5M2').glob('*.bin')):
        data = path.read_bytes()
        styles.append({'name': path.name, 'bytes': len(data),
                       'magic': data[:4].decode('ascii', errors='replace'),
                       'sha256': hashlib.sha256(data).hexdigest()})
    report = {
        'bundle': str(root),
        'version': info.get('CFBundleShortVersionString'),
        'build': info.get('CFBundleVersion'),
        'supported_platforms': info.get('CFBundleSupportedPlatforms'),
        'application_binary': binary_info(root / info['CFBundleExecutable']),
        'filter_binary': binary_info(binary),
        'framework_developer_interfaces': [str(p.relative_to(framework))
            for p in framework.rglob('*')
            if p.suffix in ('.h', '.swiftinterface', '.swiftmodule', '.modulemap')],
        'selected_exported_signatures': signatures,
        's5m2_style_resources': styles,
        'native_load_probe': {'status': 'not_run'},
        'render_validation': 'not_run; inventory is not an operational backend',
    }
    if args.probe_load:
        child = subprocess.run([sys.executable, '-c',
            'import ctypes,sys; ctypes.CDLL(sys.argv[1]); print("LOAD_OK")', str(binary)],
            capture_output=True, text=True, timeout=30)
        report['native_load_probe'] = {
            'status': 'loaded' if child.returncode == 0 else 'failed',
            'returncode': child.returncode,
            'stdout': child.stdout.strip(), 'stderr': child.stderr.strip(),
        }
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
