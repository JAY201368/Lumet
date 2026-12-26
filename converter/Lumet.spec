"""macOS arm64 full Studio + Metal developer + multi-camera converter bundle."""
from pathlib import Path
import subprocess
import sys

from PyInstaller.utils.hooks import collect_submodules

p = Path(SPECPATH)
if str(p) not in sys.path:
    sys.path.insert(0, str(p))

raw_package = p / 'raw_developer'
raw_runner = p / 'build/raw-developer-runner'
raw_runner.parent.mkdir(parents=True, exist_ok=True)
subprocess.run(['xcrun', 'swiftc', str(raw_package / 'runner.swift'), '-O', '-o', str(raw_runner)], check=True)

raw_data = [(str(path), 'raw_developer') for pattern in ('*.metal', '*.json') for path in raw_package.glob(pattern)]
lut_root = raw_package / 'photoStyleLUT'
if lut_root.is_dir():
    for path in sorted(lut_root.rglob('*.bin')):
        rel_dir = Path('raw_developer/photoStyleLUT') / path.relative_to(lut_root).parent
        raw_data.append((str(path), str(rel_dir)))

hiddenimports = [
    'lumix_raw_contract',
    'workflow',
    'converter',
    'rw2',
    'platform_support',
    'diagnostics',
    'studio_app',
    'studio_server',
    'studio_store',
    'webview',
    'jpeg_export',
    'PIL.ImageCms',
    *collect_submodules('raw_converter'),
    *collect_submodules('raw_developer'),
]

a = Analysis(
    [str(p / 'app.py')],
    pathex=[str(p)],
    binaries=[(str(p / 'encode_pana8'), '.'), (str(raw_runner), 'raw_developer')],
    datas=[
        (str(p / 'web'), 'web'),
        (str(p / 'assets'), 'assets'),
        (str(p / 'vendor'), 'vendor'),
        (str(p / 'licenses'), 'licenses'),
        *([(str(p / '使用说明.html'), '.')] if (p / '使用说明.html').is_file() else []),
        (str(p.parent / 'LICENSE'), '.'),
        (str(p / 'THIRD_PARTY_NOTICES.md'), '.'),
    ] + raw_data,
    hiddenimports=hiddenimports,
    hookspath=[str(p)],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['matplotlib', 'scipy', 'skimage', 'pandas', 'IPython', 'pytest'],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='Lumet',
    argv_emulation=True,
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    target_arch='arm64',
    codesign_identity=None,
    entitlements_file=None,
)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name='Lumet')
app = BUNDLE(
    coll,
    name='Lumet.app',
    icon=str(p / 'assets/icon.icns'),
    bundle_identifier='local.jay.lumet',
    info_plist={
        'CFBundleShortVersionString': '2.2.0',
        'CFBundleVersion': '10',
        'NSHighResolutionCapable': True,
        'LSMinimumSystemVersion': '15.0',
        'ATSApplicationFontsPath': 'assets/fonts',
        'CFBundleDocumentTypes': [{
            'CFBundleTypeName': 'Lumet Studio files',
            'CFBundleTypeRole': 'Viewer',
            'LSHandlerRank': 'Alternate',
            'CFBundleTypeExtensions': ['nef', 'NEF', 'rw2', 'RW2', 'cube', 'CUBE'],
        }],
        'NSHumanReadableCopyright': 'Lumet — local RAW conversion and development studio',
    },
)
