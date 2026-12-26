"""Frozen-app smoke test with an explicit JSON result (no console required)."""
import json
from pathlib import Path
import sys
import tempfile
import traceback
from urllib.request import Request, urlopen

from platform_support import encoder_path, exiftool_command, run_tool


def _check_render(directory, home):
    import numpy as np
    from PIL import Image
    from lumix_raw_contract import (LensCalibrationData, LumixRawFrame, LumixRawMetadata,
                                    PhotoExifSummary, SensorCrop)
    from raw_developer import Developer, RenderOptions
    developer = Developer()
    if len(developer.styles('DC-S5M2')) != 16:
        raise RuntimeError('Incomplete S5M2 Photo Style resources')
    if len(developer.styles('DC-S9')) != 16:
        raise RuntimeError('Incomplete S9 Photo Style resources')
    metadata = LumixRawMetadata(
        camera_model='DC-S5M2', width=64, height=48, bayer_pattern='RGGB',
        black_level=512, maxima=(16383,) * 3, crop=SensorCrop(2, 2, 60, 44),
        iso=50, source_style=1, wb_levels=(512, 320, 448), digital_gains=None,
        wb_info=None, ctemp_tag=360, orientation=1, lens=LensCalibrationData(),
        exif=PhotoExifSummary('DC-S5M2', None, 50, None, None, None, None, None, 1, 'rw2'))
    frame = LumixRawFrame(metadata, np.arange(64*48, dtype=np.uint16).reshape(48, 64) * 4 + 512)
    options = RenderOptions(photo_style='natural')
    linear = developer.preview_pixels(frame, options)
    rgb = developer.preview_pixels(frame, options, linear=linear)
    if rgb.shape != (48, 64, 3) or np.ptp(rgb) < 50:
        raise RuntimeError('Unexpected full-resolution preview')
    destination = directory / '测试 显影.jpg'
    result = developer.develop_frame(frame, destination, options)
    with Image.open(destination) as image:
        if image.size != (60, 44) or not image.info.get('icc_profile'):
            raise RuntimeError('JPEG crop or sRGB profile missing')
        if np.abs(np.asarray(image, dtype=float) - rgb[2:-2, 2:-2]).mean() > 3:
            raise RuntimeError('Preview and JPEG disagree')
    read = run_tool(exiftool_command(home) + [
        '-config', '', '-charset', 'filename=UTF8', '-j', '-n', '-ImageWidth', str(destination)],
        capture_output=True, timeout=45)
    if read.returncode or json.loads(read.stdout)[0].get('ImageWidth') != 60:
        raise RuntimeError('ExifTool Unicode path: ' + read.stderr)
    return result['gpu']


def self_test(report_path=None):
    from raw_converter import HOME, VERSION
    result = {'version': VERSION, 'checks': {}, 'ok': False}
    try:
        from studio_server import StudioServer, StudioSession
        from studio_store import StudioStore
        store = tempfile.TemporaryDirectory()
        server = StudioServer(StudioSession(StudioStore(store.name)))
        try:
            url = server.start()
            req = Request(f'{url}api/bootstrap', headers={'X-Studio-Token': server.token})
            with urlopen(req, timeout=10) as resp:
                if resp.status != 200:
                    raise RuntimeError(f'Studio bootstrap HTTP {resp.status}')
                payload = json.loads(resp.read().decode('utf-8'))
            if not (isinstance(payload, dict) and {'version', 'bundle', 'settings', 'capabilities'} <= payload.keys()):
                raise RuntimeError('Studio bootstrap payload missing expected keys')
            result['checks']['studio_server'] = True
        finally:
            server.stop()
            store.cleanup()
        for asset in ['assets/profiles.json', 'assets/targets/DC-S5M2/spec.json',
                      'assets/targets/DC-S5M2/templates/daylight_800.prefix.z', 'web/index.html']:
            if not (HOME / asset).is_file():
                raise FileNotFoundError(asset)
        result['checks']['assets'] = True
        proc = run_tool(exiftool_command(HOME) + ['-config', '', '-ver'], capture_output=True, timeout=45)
        if proc.returncode or not proc.stdout.strip():
            raise RuntimeError('ExifTool: ' + proc.stderr)
        result['checks']['exiftool_version'] = proc.stdout.strip()
        with tempfile.TemporaryDirectory(prefix='Lumet 中文 ') as td:
            td = Path(td)
            if sys.platform == 'win32':
                result['checks']['cpu_render'] = _check_render(td, HOME)
            (td / '测试.u16').write_bytes(b'\x00\x02' * 4)
            (td / '表.txt').write_text(''.join(f'5 {i}\n' for i in range(17)))
            proc = run_tool([str(encoder_path(HOME)), str(td / '测试.u16'), '2', '2', '0', '2',
                str(td / '表.txt'), str(td / '结果.bin'), str(td / '结果.bits')], capture_output=True, timeout=30)
            if proc.returncode:
                raise RuntimeError('Encoder: ' + proc.stderr)
            # Four 512 samples: each has category 10, 5 Huffman bits + 10 data bits.
            if (td / '结果.bits').read_text().strip() != '60' or len((td / '结果.bin').read_bytes()) != 16:
                raise RuntimeError('Encoder smoke-test payload mismatch')
        result['checks']['unicode_encoder'] = True
        result['ok'] = True
    except Exception:
        result['error'] = traceback.format_exc()
    report = json.dumps(result, ensure_ascii=False, indent=2)
    if report_path is None:
        print(report)
    else:
        Path(report_path).write_text(report, encoding='utf-8')
    return 0 if result['ok'] else 1
