"""Build a relocatable Windows x64 Studio from a Windows, macOS or Linux host."""
import argparse
import hashlib
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile

from kernels import generate

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / 'build/win'
DIST = ROOT / 'dist'
PYTHON = ('https://www.python.org/ftp/python/3.12.10/python-3.12.10-embed-amd64.zip',
          '4acbed6dd1c744b0376e3b1cf57ce906f9dc9e95e68824584c8099a63025a3c3')
EXIFTOOL = (ROOT / 'windows/vendor/exiftool-13.59_64.zip',
            '44b512b25af500724ba579d0a53c8fc5851628b692dd5e5d94ae4a15c2cba9ec')


def run(*args):
    subprocess.run(list(map(str, args)), cwd=ROOT, check=True)


def download(name, source):
    url, expected = source
    path = CACHE / name
    if not path.exists():
        with urllib.request.urlopen(url, timeout=120) as response, path.with_suffix('.part').open('wb') as target:
            shutil.copyfileobj(response, target)
        path.with_suffix('.part').replace(path)
    return verified_archive(path, expected)


def verified_archive(path, expected):
    if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
        raise ValueError(f'Unexpected SHA-256 for {path}. Check the cached archive and its origin.')
    return path


def dependencies(runtime):
    # pip evaluates platform markers on the build host. Resolve the Windows
    # dependencies explicitly, including pythonnet and its native cffi module.
    requirements = (ROOT / 'requirements.txt').read_text(encoding='utf-8').splitlines()
    packages = [entry for entry in requirements if not entry.startswith('pyinstaller==')]
    packages += ['pythonnet==3.0.5', 'clr_loader==0.2.7.post0', 'cffi==1.17.1',
                 'pycparser==2.22', 'bottle==0.13.5', 'typing_extensions==4.15.0']
    wheels = CACHE / 'wheels'
    wheels.mkdir(exist_ok=True)
    # proxy_tools is pure Python and distributed as an sdist.
    run(sys.executable, '-m', 'pip', 'wheel', '--no-deps', '--wheel-dir', wheels, 'proxy_tools==0.1.0')
    run(sys.executable, '-m', 'pip', 'install', '--target', runtime / 'packages',
        '--no-compile', '--no-deps', '--only-binary=:all:', '--platform', 'win_amd64',
        '--python-version', '3.12', '--implementation', 'cp', '--abi', 'cp312',
        '--find-links', wheels, *packages, 'proxy_tools==0.1.0')
    # Skip build-host entry-point scripts and import libraries.
    packages_dir = runtime / 'packages'
    for name in ('bin', 'Scripts'):
        if (packages_dir / name).is_dir():
            shutil.rmtree(packages_dir / name)
    for path in packages_dir.rglob('*.lib'):
        path.unlink()
    # NumPy distributes this Microsoft runtime under a wheel-specific name.
    # LibRaw and OpenCV also import it by the standard name.
    msvcp, = (runtime / 'packages/numpy.libs').glob('msvcp140-*.dll')
    shutil.copy2(msvcp, runtime / 'msvcp140.dll')
    with zipfile.ZipFile(download('pyembed.zip', PYTHON)) as package:
        package.extractall(runtime)
    (runtime / 'python312._pth').write_text('python312.zip\n.\npackages\n', encoding='ascii')
    with zipfile.ZipFile(verified_archive(*EXIFTOOL)) as package:
        package.extractall(runtime)
    vendor = runtime / 'vendor'
    (runtime / EXIFTOOL[0].stem).rename(vendor)
    (vendor / 'exiftool(-k).exe').rename(vendor / 'exiftool.exe')


def compile_native(app, runtime):
    compiler = CACHE / 'compiler'
    zig = compiler / 'ziglang' / ('zig.exe' if sys.platform == 'win32' else 'zig')
    if not zig.is_file():
        run(sys.executable, '-m', 'pip', 'install', '--target', compiler, 'ziglang==0.14.1')
    notices = runtime / 'licenses'
    for component in ('libcxx', 'libcxxabi', 'libunwind'):
        shutil.copy2(zig.parent / 'lib' / component / 'LICENSE.TXT', notices / f'{component}.txt')
    shutil.copy2(zig.parent / 'lib/libc/mingw/COPYING', notices / 'mingw.txt')
    shutil.copy2(zig.parent / 'LICENSE', notices / 'zig.txt')
    flags = [zig, 'c++', '-target', 'x86_64-windows-gnu', '-std=c++17', '-O3', '-s']
    generate(CACHE / 'kernels.cpp')
    run(*flags, '-fno-strict-aliasing', '-shared', CACHE / 'kernels.cpp',
        '-o', runtime / 'raw_developer/lumet_cpu.dll')
    (runtime / 'raw_developer/kernels.lib').unlink(missing_ok=True)
    run(*flags, '-municode', 'encode_pana8.cpp', '-o', runtime / 'encode_pana8.exe')
    run(zig, 'rc', '/:no-preprocess', '/:target', 'x64', '/fo', CACHE / 'icon.obj', 'windows/lumet.rc')
    run(*flags, '-municode', '-Wl,--subsystem,windows', 'windows/launcher.cpp', CACHE / 'icon.obj',
        '-o', app / 'Lumet.exe')


def copy_studio(app, runtime):
    for module in ('app', 'diagnostics', 'platform_support', 'lumix_raw_contract', 'jpeg_export',
                   'studio_app', 'studio_server', 'studio_store', 'workflow'):
        shutil.copy2(ROOT / f'{module}.py', runtime)
    shutil.copy2(ROOT / 'windows/startup.py', runtime)
    for folder in ('web', 'assets', 'raw_converter', 'raw_developer', 'licenses'):
        shutil.copytree(ROOT / folder, runtime / folder, ignore=shutil.ignore_patterns(
            '.DS_Store', '__pycache__', '*.swift', '*.metal', '*.icns', 'README.md', 'icon-design.md', 'generate_logo.py'))
    if len(list((runtime / 'raw_developer/photoStyleLUT/S5M2').glob('*.bin'))) != 48:
        raise RuntimeError('Missing S5M2 Photo Style tables')
    for path in (ROOT / 'WINDOWS.md', ROOT / 'THIRD_PARTY_NOTICES.md', ROOT.parent / 'LICENSE'):
        shutil.copy2(path, app)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--sample', type=Path, help='Optional full-frame Zf NEF for Windows verification')
    parser.add_argument('--rw2', type=Path, help='Optional native S5M2 RW2 for Windows verification')
    args = parser.parse_args()
    if (args.sample or args.rw2) and sys.platform != 'win32':
        parser.error('Sample verification runs on Windows')
    CACHE.mkdir(parents=True, exist_ok=True)
    DIST.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=CACHE) as tmp:
        app = Path(tmp) / 'Lumet'
        runtime = app / '_internal'
        runtime.mkdir(parents=True)
        copy_studio(app, runtime)
        dependencies(runtime)
        compile_native(app, runtime)
        if sys.platform == 'win32':
            run(sys.executable, 'windows/verify.py', '--app', app / 'Lumet.exe',
                *(['--sample', args.sample.resolve()] if args.sample else []),
                *(['--rw2', args.rw2.resolve()] if args.rw2 else []))
        archive = Path(shutil.make_archive(str(Path(tmp) / 'Lumet-Windows-x64'), 'zip', tmp, 'Lumet'))
        target = archive.replace(DIST / archive.name)
        print(f'Built {target}\nSHA256 {hashlib.sha256(target.read_bytes()).hexdigest()}')
        if sys.platform != 'win32':
            print('Cross-build only. Run windows/verify.py on Windows to verify the extracted app.')


if __name__ == '__main__':
    main()
