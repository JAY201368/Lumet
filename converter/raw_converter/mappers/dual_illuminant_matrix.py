"""Interpolate measured ISO/illuminant anchors and transform native Bayer sites."""
import numpy as np

from platform_support import encoder_path
from ..assets_loader import load_profile
from ..models import MappingPlan, ModeOption
from .camera_match import apply_camera_match, match_calibration
from .matrix_base import MatrixColorMapper, apply_highlight_rolloff, _map_mosaic_numpy


def anchors(iso, profile):
    arr = np.array(profile['iso_anchors'], float)
    x = float(np.clip(iso, arr[0], arr[-1]))
    i = int(np.searchsorted(arr, x))
    if i == 0:
        return int(arr[0]), int(arr[0]), 0.
    lo, hi = arr[i-1], arr[i]
    return int(lo), int(hi), float(np.log2(x/lo)/np.log2(hi/lo))


def _interpolate_scene(scene, bracket, profile):
    lo, hi, t = bracket
    a, b = (profile['scenes'][scene][str(i)] for i in (lo, hi))
    result = {'matrix': (1-t)*np.array(a['matrix']) + t*np.array(b['matrix'])}
    for field in ('source_wb', 'target_wb'):
        x, y = np.array(a[field]), np.array(b[field])
        x, y = x/x[1], y/y[1]
        result[field] = np.exp((1-t)*np.log(x) + t*np.log(y))
    return result


def scene_profile(scene, iso, profile):
    bracket = anchors(iso, profile)
    lo, hi, t = bracket
    result = _interpolate_scene(scene, bracket, profile)
    result['template'] = profile['scenes'][scene][str(lo if t < .5 else hi)]['template']
    return result


def _choose_mapping(bracket, wb, mode, profile):
    wb = np.asarray(wb[:3], float)
    if wb.shape != (3,) or not np.isfinite(wb).all() or np.any(wb <= 0):
        raise ValueError('NEF 拍摄白平衡无效')
    wb = wb/wb[1]
    day, warm = (_interpolate_scene(scene, bracket, profile) for scene in ('daylight', 'lowlight'))
    a, b = (np.log(data['source_wb'][[0, 2]]) for data in (day, warm))
    denom = float(np.dot(b-a, b-a))
    projection = float(np.dot(np.log(wb[[0, 2]])-a, b-a)/denom) if denom > 1e-12 else 0.
    t = float(np.clip(projection, 0, 1)) if mode == 'auto' else {'daylight': 0., 'lowlight': 1.}[mode]
    if t < 1e-10:
        t = 0.
    if t > 1-1e-10:
        t = 1.
    matrix = ((1-t)*day['matrix'] + t*warm['matrix']).astype(np.float32)
    neutral = (1.0/wb) @ matrix.astype(float)
    if not np.all(np.isfinite(neutral) & (neutral > 0)):
        raise ValueError('当前白平衡超出可计算范围')
    target = 1.0/neutral
    target /= target[1]
    levels = np.rint(target*256).astype(int)
    if np.any(levels < 1) or np.any(levels > 65535):
        raise ValueError('目标白平衡系数超出 RW2 范围')
    return matrix, levels, t, projection


def choose_profile(iso, wb, mode, profile):
    bracket = anchors(iso, profile)
    matrix, levels, t, projection = _choose_mapping(bracket, wb, mode, profile)
    lo, hi, iso_weight = bracket
    scene = 'daylight' if t < .5 else 'lowlight'
    template = profile['scenes'][scene][str(lo if iso_weight < .5 else hi)]['template']
    return matrix, levels, template, t, projection


class DualIlluminantMatrixMapper(MatrixColorMapper):
    strategy_id = 'dual_illuminant_matrix'
    supported_modes = (ModeOption('auto', '自动'), ModeOption('daylight', '日光'), ModeOption('lowlight', '暖光'),
                       ModeOption('match', '机身匹配'))

    def modes_for_pair(self, pair):
        if pair.tier == 'direct_pair' and pair.match_path and pair.profile_path:
            try:
                match_calibration(pair)
            except (OSError, ValueError):
                pass
            else:
                return self.supported_modes
        return tuple(m for m in self.supported_modes if m.id != 'match')

    def resolve_plan(self, exif, info, pair, writer, mode):
        profile = load_profile(pair.profile_path)
        iso = exif['ISO']
        base_mode = 'auto' if mode == 'match' else mode
        matrix, wb, t, projection = _choose_mapping(anchors(iso, profile), info.camera_whitebalance, base_mode, profile)
        warnings = []
        extra = {}
        if mode == 'match':
            matrix, wb, extra = apply_camera_match(pair, iso, info.camera_whitebalance, matrix, wb)
            if not extra['match_strength']:
                warnings.append('拍摄白平衡超出机身匹配标定范围，使用自动映射。')
        lo, hi = profile['iso_anchors'][0], profile['iso_anchors'][-1]
        if not lo <= iso <= hi:
            warnings.append(f'ISO 超出 {lo}–{hi} 校准范围，使用最近边界的转换参数。')
        if iso < writer.spec.min_processing_iso:
            warnings.append(f'RAW 显影使用 ISO {writer.spec.min_processing_iso}，EXIF 保留拍摄 ISO。')
        audit = dict(calibration_tier=pair.tier, warm_light_weight=t, unclamped_wb_projection=projection,
                     profile_version=profile['version'], matrix_row_rgb=matrix.tolist(), **extra)
        return MappingPlan(wb, writer.estimate_ctemp_position(wb), tuple(warnings),
                           {'matrix': matrix}, audit, warm_light_weight=t)

    def _encoder_path(self, home):
        return encoder_path(home)
