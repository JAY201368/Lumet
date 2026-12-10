"""Interpolate measured ISO/illuminant anchors and transform native Bayer sites."""
import numpy as np

from lumix_raw_contract import SensorCrop
from platform_support import encoder_path
from .. import native_engine
from ..assets_loader import load_profile
from ..models import MappedMosaic, MappingPlan, ModeOption
from ..sources.base import mapping_phases
from .base import ColorMapperStrategy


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
    projection = float(np.dot(np.log(wb[[0, 2]])-a, b-a)/np.dot(b-a, b-a))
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


def apply_highlight_rolloff(rgb, matrix, src_ceiling=15375.0, dst_ceiling=15871.0):
    src_ceiling, dst_ceiling = np.float32(src_ceiling), np.float32(dst_ceiling)
    rgb, matrix = np.asarray(rgb, dtype=np.float32), np.asarray(matrix, dtype=np.float32)
    mapped = rgb[..., 0:1]*matrix[0] + rgb[..., 1:2]*matrix[1] + rgb[..., 2:3]*matrix[2]
    peak = rgb.max(axis=-1)/src_ceiling
    bright = peak > .94
    if np.any(bright):
        def smooth(t):
            t = np.clip(t, 0, 1)
            return t*t*(3-2*t)
        values = mapped[bright]
        values *= 1 + smooth((peak[bright]-.94)/.06)[..., None]*(dst_ceiling/src_ceiling-1)
        values += smooth((rgb[bright]/src_ceiling-.985)/.015)*np.maximum(dst_ceiling-values, 0)
        mapped[bright] = values
    return mapped


def _map_mosaic_numpy(mosaic, geometry, black, scale, ceiling, matrix, dst_size, inset, *,
                      src_bayer_xor, dst_bayer_xor, target_ceiling, pedestal, dst_max, src_white=None):
    """Reconstruct two-pixel MHC halos in bounded row tiles, including padded shell sites."""
    crop, optical = geometry.source_effective_crop, geometry.source_optical_bounds
    w, h = dst_size
    ceiling = np.float32(ceiling)

    def indices(origin, length, lo, hi):
        idx = np.arange(origin - 2, origin + length + 2)
        return np.where(idx < lo, lo + (idx & 1), np.where(idx > hi, hi - 1 + (idx & 1), idx))

    xs = indices(crop.left-inset[0], w, optical['x0'], optical['x1'])
    ys = indices(crop.top-inset[1], h, optical['y0'], optical['y1'])
    output = np.empty((h, w), np.uint16)
    for start in range(0, h, 128):
        end = min(start + 128, h)
        tile = mosaic[np.ix_(ys[start:end+4], xs)].astype(np.float32)
        for site, level in enumerate(black):
            tile[site//2::2, site%2::2] -= np.float32(level)
        tile *= np.float32(scale)
        for site in range(4):
            phase = site ^ src_bayer_xor
            col = (0, 1, 1, 2)[site ^ dst_bayer_xor]
            y, x = 2 + site//2, 2 + site%2
            def tap(dy, dx):
                return tile[y+dy:y+dy+end-start:2, x+dx:x+dx+w:2]
            center = tap(0, 0)
            v2, h2 = tap(-2, 0) + tap(2, 0), tap(0, -2) + tap(0, 2)
            v1, h1 = tap(-1, 0) + tap(1, 0), tap(0, -1) + tap(0, 1)
            diag = tap(-1, -1) + tap(-1, 1) + tap(1, -1) + tap(1, 1)
            def missing(total):
                return np.clip(total * .125, 0, ceiling)
            if phase in (1, 2):
                horizontal = missing(5*center + .5*v2 - (h2+diag) + 4*h1)
                vertical = missing(5*center + .5*h2 - (v2+diag) + 4*v1)
                channels = (horizontal, center, vertical) if phase == 1 else (vertical, center, horizontal)
            else:
                green = missing(4*center - (v2+h2) + 2*(v1+h1))
                opposite = missing(6*center - 1.5*(v2+h2) + 2*diag)
                channels = (center, green, opposite) if phase == 0 else (opposite, green, center)
            rgb = np.stack(channels, axis=-1)
            mapped = apply_highlight_rolloff(rgb, matrix, ceiling, target_ceiling)[..., col]
            output[start+site//2:end:2, site%2::2] = np.clip(np.rint(mapped+pedestal), 0, dst_max)
    return output


class DualIlluminantMatrixMapper(ColorMapperStrategy):
    strategy_id = 'dual_illuminant_matrix'
    supported_modes = (ModeOption('auto', '自动'), ModeOption('daylight', '日光'), ModeOption('lowlight', '暖光'))

    def resolve_plan(self, exif, info, pair, writer, mode):
        profile = load_profile(pair.profile_path)
        iso = exif['ISO']
        matrix, wb, t, projection = _choose_mapping(anchors(iso, profile), info.camera_whitebalance, mode, profile)
        warnings = []
        lo, hi = profile['iso_anchors'][0], profile['iso_anchors'][-1]
        if not lo <= iso <= hi:
            warnings.append(f'ISO 超出 {lo}–{hi} 校准范围，使用最近边界的转换参数。')
        if iso < writer.spec.min_processing_iso:
            warnings.append(f'RAW 显影使用 ISO {writer.spec.min_processing_iso}，EXIF 保留拍摄 ISO。')
        audit = dict(warm_light_weight=t, unclamped_wb_projection=projection,
                     profile_version=profile['version'], matrix_row_rgb=matrix.tolist())
        return MappingPlan(wb, writer.estimate_ctemp_position(wb), tuple(warnings),
                           {'matrix': matrix}, audit, warm_light_weight=t)

    @staticmethod
    def _signal(info, target):
        src, dst = mapping_phases(info.bayer_pattern, target.bayer_pattern)
        legacy_white = {1: 16383, 4: 4095}.get(info.bit_scale)
        return dict(src_bayer_xor=src, dst_bayer_xor=dst, dst_max=target.raw_max,
                    src_white=None if legacy_white == info.white_level else info.white_level,
                    target_ceiling=target.target_ceiling, pedestal=target.pedestal)

    def map_mosaic(self, mosaic, info, geometry, target, plan, *, region, work_dir, home):
        crop = geometry.output_crop
        if region == 'full_shell':
            size = target.coded_size
        elif region == 'active_crop':
            size = crop.width, crop.height
            crop = SensorCrop(0, 0, *size)
        else:
            raise ValueError(f'Unknown mapping region {region!r}')
        args = (mosaic, geometry, info.black_by_site, info.bit_scale, info.src_ceiling,
                plan.strategy_data['matrix'], size, (crop.left, crop.top))
        signal = self._signal(info, target)
        if encoder_path(home).is_file():
            output = native_engine.map_mosaic_native(*args, work_dir, home=home, **signal)
        else:
            output = _map_mosaic_numpy(*args, **signal)
        return MappedMosaic(output, crop)

    def map_and_encode_rw2(self, mosaic, info, geometry, target, plan, codec_params, *, work_dir, home):
        crop = geometry.output_crop
        output, stripes, low, high = native_engine.convert_and_encode_native(
            mosaic, geometry, info.black_by_site, info.bit_scale, info.src_ceiling, plan.strategy_data['matrix'],
            target.coded_size, (crop.left, crop.top), codec_params, work_dir, home=home, **self._signal(info, target))
        return MappedMosaic(output, crop, low, high), stripes
