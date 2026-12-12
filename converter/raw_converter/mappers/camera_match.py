"""Optional as-shot WB and relative exposure calibration for a measured pair."""
from functools import lru_cache
import hashlib
import json

import numpy as np

from ..assets_loader import file_key, load_profile


def profile_digest(profile):
    data = json.dumps(profile, sort_keys=True, separators=(',', ':'), allow_nan=False)
    return hashlib.sha256(data.encode()).hexdigest()


def log_rb(wb):
    wb = np.asarray(wb[:3], dtype=float)
    if wb.shape != (3,) or not np.all(np.isfinite(wb) & (wb > 0)):
        raise ValueError('机身匹配需要有效的拍摄白平衡')
    return np.log2(wb[[0, 2]] / wb[1])


@lru_cache(maxsize=32)
def _load(match_key, profile_key, pair_id, source_id, target_id):
    path = match_key[0]
    digest = profile_digest(load_profile(profile_key[0]))
    data = json.loads(path.read_text(encoding='utf-8'))
    if (not isinstance(data, dict) or data.get('version') != 1 or data.get('pair_id') != pair_id or
            data.get('source_id') != source_id or data.get('target_model_id') != target_id or
            data.get('profile_sha256') != digest):
        raise ValueError(f'{path} 与当前机型对或直配标定不一致，请重新标定机身匹配。')
    groups = []
    for scene in ('daylight', 'lowlight'):
        try:
            entries = data['scenes'][scene]
            samples = np.array([[*log_rb(e['source_wb']), *e['wb_delta_ev'], e['iso'], e['exposure_ev']]
                                for e in entries], dtype=float)
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f'{path} 缺少有效的 {scene} 机身匹配样本') from exc
        if (not len(samples) or samples.shape[1] != 6 or not np.isfinite(samples).all()
                or np.any(abs(samples[:, [2, 3, 5]]) > 1) or samples[0, 4] <= 0
                or np.any(np.diff(samples[:, 4]) <= 0)):
            raise ValueError(f'{path} {scene} 机身匹配参数或 ISO 顺序无效')
        groups.append((samples[:, :4], np.log2(samples[:, 4]), samples[:, 5]))
    return groups


def match_calibration(pair):
    if pair.tier != 'direct_pair' or pair.match_path is None:
        raise ValueError('该机型对未标定机身匹配')
    return _load(file_key(pair.match_path), file_key(pair.profile_path), pair.pair_id,
                 pair.source_id, pair.target_model_id)


def apply_camera_match(pair, iso, source_wb, matrix, levels):
    groups = match_calibration(pair)
    samples = np.vstack([group[0] for group in groups])
    # Local residuals in log2(R/G), log2(B/G) preserve the normal ISO-dependent
    # matrix. Fade to the unmodified result for WB far from all measurements.
    squared = np.sum((samples[:, :2] - log_rb(source_wb))**2, axis=1)
    distance = np.sqrt(squared.min())
    fade = np.clip((distance - .08) / (.25 - .08), 0., 1.)
    strength = 1 - fade*fade*(3 - 2*fade)
    weights = np.exp(-(squared - squared.min()) / (2 * .055**2))
    r, b = strength * np.average(samples[:, 2:], axis=0, weights=weights)
    # Shrink each log-ISO curve toward the scene median so that small shutter
    # and lighting differences in one pair do not dominate the exposure.
    gains = []
    for rows, stops, values in groups:
        local = np.interp(np.log2(max(iso, 1)), stops, values)
        gains.extend([.5*(local + np.median(values))] * len(rows))
    ev = strength * np.average(gains, weights=weights)
    adjusted = np.rint(levels * np.exp2([r, 0, b]))
    if not np.all((adjusted >= 1) & (adjusted <= 65535)):
        raise ValueError('目标白平衡系数超出 RW2 范围')
    audit = dict(match_strength=float(strength), match_exposure_ev=float(ev),
                 match_wb_delta_ev=[float(r), 0., float(b)], unmatched_wb_levels=levels.tolist())
    return matrix * np.float32(np.exp2(ev)), adjusted.astype(int), audit
