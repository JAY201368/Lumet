"""Frozen-app smoke test with an explicit JSON result (no console required)."""
import json
from pathlib import Path
import tempfile
import traceback
from urllib.request import Request, urlopen

from platform_support import encoder_path, exiftool_command, run_tool


def self_test(report_path=None):
    from raw_converter import HOME, VERSION
    result = {'version': VERSION, 'checks': {}, 'ok': False}
    try:
        from studio_server import StudioServer
        server = StudioServer()
        try:
            url = server.start()
            req = Request(f'{url}/api/bootstrap', headers={'X-Studio-Token': server.token})
            with urlopen(req, timeout=10) as resp:
                if resp.status != 200:
                    raise RuntimeError(f'Studio bootstrap HTTP {resp.status}')
                payload = json.loads(resp.read().decode('utf-8'))
            if not (isinstance(payload, dict) and {'version', 'bundle', 'settings', 'capabilities'} <= payload.keys()):
                raise RuntimeError('Studio bootstrap payload missing expected keys')
            result['checks']['studio_server'] = True
        finally:
            server.stop()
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
