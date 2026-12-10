"""Regenerate color profiles from measured chart patches and inventory."""
import argparse
import hashlib
import json
import struct
import zlib
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
MAPPING = HERE.parent / 'work/mapping'


def gray_wb(chart):
    gray = chart[18:22]
    return np.median(gray[:, 1:2] / gray, axis=0)


def build_profiles():
    inventory = {r['key']: r for r in json.loads((MAPPING / 'inventory.json').read_text())}
    samples = json.loads((MAPPING / 'patch_samples.json').read_text())
    profiles = {
        'version': '2.0.0', 'iso_anchors': [100, 200, 400, 800, 1600, 3200, 6400, 12800],
        'matrix_convention': 'row RGB @ matrix; black-subtracted 14-bit linear signal',
        's5m2_xyz_to_cam': inventory['rw2_daylight_100']['rgb_xyz_matrix'][:3],
        'scenes': {},
    }
    for scene in ('daylight', 'lowlight'):
        entries = profiles['scenes'][scene] = {}
        for iso in profiles['iso_anchors']:
            key = f'{scene}_{iso}'
            x, y = (np.array([p['mean'] for p in samples[f'{camera}_{key}']['chart']])
                    for camera in ('nef', 'rw2'))
            if x.shape != (24, 3) or y.shape != (24, 3):
                raise ValueError(f'Incomplete chart for {key}')
            weight = 1 / np.maximum(np.linalg.norm(y, axis=1), .025)
            matrix, _, rank, _ = np.linalg.lstsq(x * weight[:, None], y * weight[:, None], rcond=None)
            if rank != 3 or matrix[1, 1] <= 0:
                raise ValueError(f'Invalid calibration for {key}')
            entries[str(iso)] = {
                'matrix': (matrix / matrix[1, 1]).tolist(), 'measured_green_gain': float(matrix[1, 1]),
                'source_wb': gray_wb(x).tolist(), 'target_wb': np.round(256 * gray_wb(y), 3).tolist(),
                'template': key, 'template_source_sha256': inventory['rw2_' + key]['sha256'],
            }
    return profiles


def generate_templates(directory):
    """Explicit donor extraction, independent of profile fitting."""
    from rw2 import root
    from template_assets import sanitize_templates

    directory.mkdir(parents=True, exist_ok=True)
    for record in json.loads((MAPPING / 'inventory.json').read_text()):
        if record['camera'] != 'rw2':
            continue
        path = Path(record['path'])
        if not path.is_file():
            path = HERE.parent / 'Samples/rw2' / record['scene'] / path.name
        donor = path.read_bytes()
        if hashlib.sha256(donor).hexdigest() != record['sha256']:
            raise ValueError(f"Donor digest mismatch for {record['key']}")
        tags = root(donor)
        cut = min(tags.tags[t][3] for t in (0x2e, 0x127))
        jpeg = tags.get(0x2e)
        if jpeg[:4] != bytes.fromhex('ff d8 ff e1'):
            raise ValueError('Expected a leading JPEG EXIF segment')
        length = struct.unpack_from('>H', jpeg, 4)[0]
        prefix, exif = sanitize_templates(donor[:cut], jpeg[6:4+length])
        key = record['key'].removeprefix('rw2_')
        for suffix, data in [('prefix', prefix), ('exif', exif)]:
            (directory / f'{key}.{suffix}.z').write_bytes(zlib.compress(data, 9))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--templates', type=Path, metavar='DIRECTORY',
                        help='also extract sanitized templates into DIRECTORY, e.g. assets/targets/DC-S5M2/templates')
    args = parser.parse_args()
    (HERE / 'assets/profiles.json').write_text(json.dumps(build_profiles(), indent=2) + '\n', encoding='utf-8')
    if args.templates is not None:
        generate_templates(args.templates)
