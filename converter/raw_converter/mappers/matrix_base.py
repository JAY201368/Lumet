"""Execute a row-vector color matrix on native Bayer mosaics."""
import numpy as np

from lumix_raw_contract import SensorCrop
from platform_support import encoder_path
from .. import native_engine
from ..models import MappedMosaic
from ..sources.base import mapping_phases
from ..sources.bayer_fit import prepare_bayer
from .base import ColorMapperStrategy


def target_wb_levels(matrix, source_wb, unit):
    neutral = (1.0 / source_wb) @ matrix.astype(float)
    if not np.all(np.isfinite(neutral) & (neutral > 0)):
        raise ValueError('当前白平衡超出可计算范围')
    target = 1.0 / neutral
    target /= target[1]
    levels = np.rint(target * unit)
    if not np.all((levels >= 1) & (levels <= 65535)):
        raise ValueError('目标白平衡系数超出 RW2 范围')
    return levels.astype(int)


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


class MatrixColorMapper(ColorMapperStrategy):
    def _encoder_path(self, home):
        return encoder_path(home)

    @staticmethod
    def _signal(info, target):
        src, dst = mapping_phases(info.bayer_pattern, target.bayer_pattern)
        legacy_white = {1: 16383, 4: 4095}.get(info.bit_scale)
        return dict(src_bayer_xor=src, dst_bayer_xor=dst, dst_max=target.raw_max,
                    src_white=None if legacy_white == info.white_level else info.white_level,
                    target_ceiling=target.target_ceiling, pedestal=target.pedestal)

    def map_mosaic(self, mosaic, info, geometry, target, plan, *, region, work_dir, home):
        mosaic, geometry = prepare_bayer(mosaic, geometry, info.white_level)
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
        if self._encoder_path(home).is_file():
            output = native_engine.map_mosaic_native(*args, work_dir, home=home, **signal)
        else:
            output = _map_mosaic_numpy(*args, **signal)
        return MappedMosaic(output, crop)

    def map_and_encode_rw2(self, mosaic, info, geometry, target, plan, codec_params, *, work_dir, home):
        fused = getattr(codec_params, 'encode_matrix', None)
        if fused is None:
            return super().map_and_encode_rw2(mosaic, info, geometry, target, plan, codec_params,
                                               work_dir=work_dir, home=home)
        mosaic, geometry = prepare_bayer(mosaic, geometry, info.white_level)
        crop = geometry.output_crop
        output, stripes, low, high = fused(
            mosaic, geometry, info, plan.strategy_data['matrix'], target.coded_size,
            (crop.left, crop.top), work_dir, home=home, **self._signal(info, target))
        return MappedMosaic(output, crop, low, high), stripes
