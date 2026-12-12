"""Fit the optional camera matching mode from paired as-shot RAW exposures."""
import argparse
import json
from pathlib import Path

import numpy as np
import rawpy

from raw_converter import default_registry, probe_source, sha
from raw_converter.assets_loader import load_profile
from raw_converter.mappers.camera_match import log_rb, profile_digest
from raw_converter.mappers.dual_illuminant_matrix import choose_profile


def camera_wb(path):
    with rawpy.imread(str(path)) as raw:
        return list(raw.camera_whitebalance[:3])


def calibrate(pair, scenes, registry):
    if pair.tier != 'direct_pair' or pair.strategy_id != 'dual_illuminant_matrix':
        raise ValueError('需要双光源直配配置')
    profile = load_profile(pair.profile_path)
    result = dict(version=1, pair_id=pair.pair_id, source_id=pair.source_id, target_model_id=pair.target_model_id,
                  profile_sha256=profile_digest(profile), scenes={})
    for scene in ('daylight', 'lowlight'):
        entries = result['scenes'][scene] = []
        for source, target in scenes[scene]:
            adapter, exif, _ = probe_source(source, registry=registry)
            iso = exif['ISO']
            anchor = profile['scenes'][scene].get(str(iso))
            if (adapter.source_id != pair.source_id or not anchor or
                    sha(target) != anchor['template_source_sha256']):
                raise ValueError(f'{source} 和 {target} 与 {pair.pair_id} {scene} ISO {iso} 标定不符')
            if any(row['iso'] == iso for row in entries):
                raise ValueError(f'重复的 {scene} ISO {iso}')
            wb, target_wb = camera_wb(source), camera_wb(target)
            _, predicted, *_ = choose_profile(iso, wb, 'auto', profile,
                                             wb_unit=registry.get_target(pair.target_model_id).spec.wb_unit)
            delta = log_rb(target_wb) - log_rb(predicted)
            gain = float(anchor['measured_green_gain'])
            if not .5 <= gain <= 2 or np.any(abs(delta) > 1.):
                raise ValueError(f'{source} 与 {target} 的曝光或白平衡偏差过大')
            entries.append(dict(iso=iso, source_sha256=sha(source), source_wb=wb,
                                target_wb=target_wb, wb_delta_ev=delta.tolist(),
                                exposure_ev=float(np.log2(gain))))
        entries.sort(key=lambda entry: entry['iso'])
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', default='nikon_zf')
    parser.add_argument('--target')
    for name in ('daylight', 'lowlight'):
        parser.add_argument('--'+name, type=Path, nargs=2, action='append', required=True,
                            metavar=('SOURCE_RAW', 'TARGET_RW2'))
    parser.add_argument('-o', '--output', type=Path, required=True)
    args = parser.parse_args()
    registry = default_registry()
    pair = registry.resolve_pair(args.source, args.target or registry.default_target_model())
    data = calibrate(pair, vars(args), registry)
    args.output.write_text(json.dumps(data, indent=2, allow_nan=False) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
