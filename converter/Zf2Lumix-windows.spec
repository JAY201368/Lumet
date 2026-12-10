from pathlib import Path
import sys

from PyInstaller.utils.hooks import collect_submodules

if sys.platform != 'win32':
    raise RuntimeError('Windows packaging must run on Windows with x64 Python 3.12.')
p = Path(SPECPATH)
if str(p) not in sys.path:
    sys.path.insert(0, str(p))
for required in ['encode_pana8.exe', 'vendor/exiftool.exe', 'vendor/exiftool_files']:
    if not (p / required).exists():
        raise FileNotFoundError(f'Missing {required}; run build-windows.cmd first.')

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
    binaries=[(str(p / 'encode_pana8.exe'), '.')],
    datas=[
        (str(p / 'web'), 'web'),
        (str(p / 'assets'), 'assets'),
        (str(p / 'vendor/exiftool.exe'), 'vendor'),
        (str(p / 'vendor/exiftool_files'), 'vendor/exiftool_files'),
        (str(p / 'licenses'), 'licenses'),
        *([(str(p / '使用说明.html'), '.')] if (p / '使用说明.html').is_file() else []),
        (str(p / 'THIRD_PARTY_NOTICES.md'), '.'),
    ],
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
    name='Zf2Lumix',
    debug=False,
    strip=False,
    upx=False,
    console=False,
    icon=str(p / 'assets/icon.ico'),
)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name='Zf2Lumix')
