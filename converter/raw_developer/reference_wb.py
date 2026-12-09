"""Recovered IslZWBCalc calibration and LUMIX Lab 3.1.0 WB controls for S5M2."""
from bisect import bisect_right
from collections.abc import Mapping
from functools import lru_cache
import json
import math
from numbers import Real
from pathlib import Path
import struct

import numpy as np

from .reference_frontend import f32


_CAL = json.loads(Path(__file__).with_name('wb-calibration.json').read_text(encoding='utf-8'))
_ANCHOR_IDS = (9, 10, 11, 3)
_TARGETS = {int(key): tuple(value) for key, value in _CAL['s5m2_anchor_targets'].items()}
DEFAULT_S5M2_ANCHORS = {
    key: (r / g, b / g)
    for key in _ANCHOR_IDS
    for r, g, b in [_CAL['s5m2_default_anchors'][str(key)]]
}
DEFAULT_S5M2_AS_SHOT_WB = DEFAULT_S5M2_ANCHORS[9]


def _positive_real(value):
    return isinstance(value, Real) and not isinstance(value, bool) and 0 < value < math.inf


def _bounded_number(name, value, lo, hi):
    if isinstance(value, bool) or not isinstance(value, Real) or not lo <= value <= hi:
        raise ValueError(f'{name} must be a finite number within [{lo}, {hi}]')
    return float(value)


def validate_wb_controls(wb_temp, wb_tint, wb_kelvin, wb_dbb):
    return (
        _bounded_number('wb_temp', wb_temp, -100, 100),
        _bounded_number('wb_tint', wb_tint, -100, 100),
        None if wb_kelvin is None else _bounded_number('wb_kelvin', wb_kelvin, 2000, 90000),
        None if wb_dbb is None else _bounded_number('wb_dbb', wb_dbb, -0.05, 0.05),
    )


def parse_wb_info(value):
    """Read IFD0 0x0027 or its normalized representation, with all-or-default anchors."""
    try:
        if isinstance(value, Mapping) and 'hex' in value:
            value = bytes.fromhex(value['hex'])
        if isinstance(value, bytes):
            count, = struct.unpack_from('<H', value)
            if len(value) != 2 + count * 8:
                raise ValueError('Invalid WBInfo length')
            entries = {}
            for key, r, g, b in struct.iter_unpack('<4H', value[2:]):
                if key in _ANCHOR_IDS:
                    if not g or key in entries:
                        raise ValueError('Invalid WBInfo anchor')
                    entries[key] = (r / g, b / g)
            value = entries
        if isinstance(value, Mapping):
            pairs = [value[key] if key in value else value[str(key)] for key in _ANCHOR_IDS]
        elif isinstance(value, (tuple, list)) and len(value) == 8:
            pairs = zip(value[::2], value[1::2])
        else:
            return DEFAULT_S5M2_ANCHORS.copy()
        anchors = {}
        for key, (r, b) in zip(_ANCHOR_IDS, pairs):
            if not (_positive_real(r) and _positive_real(b)):
                raise ValueError('Invalid WBInfo ratios')
            anchors[key] = (float(r), float(b))
        return anchors
    except (KeyError, TypeError, ValueError, struct.error):
        return DEFAULT_S5M2_ANCHORS.copy()


def pack_anchors(anchors):
    return tuple(float(value) for key in _ANCHOR_IDS for value in anchors[key])


_MIRED, _U, _V, _SLOPE = zip(*_CAL['blackbody_table'])
_U_POLY, _V_POLY = tuple(zip(_MIRED, _U)), tuple(zip(_MIRED, _V))
_MIRED_STEP = _CAL['mired_step']


def _crossings():
    normals = []
    for slope in _SLOPE:
        inv = 1.0 / slope
        length = math.hypot(inv, 1.0)
        sign = -1.0 if inv < 0 else 1.0
        normals.append((sign / length, sign * inv / length))
    result = []
    for i, ((nx, ny), (next_x, next_y)) in enumerate(zip(normals, normals[1:])):
        det = ny * next_x - nx * next_y
        t = (-next_y * (_U[i] - _U[i+1]) + next_x * (_V[i] - _V[i+1])) / det
        result.append((_U[i] - nx * t, _V[i] - ny * t))
    return tuple(result)


_CROSS = _crossings()


def polyline_eval(points, x):
    if x <= points[0][0]:
        i = 0
    elif x >= points[-1][0]:
        i = len(points) - 2
    else:
        i = bisect_right(points, (x, math.inf)) - 1
    (x0, y0), (x1, y1) = points[i:i+2]
    return y0 if x1 == x0 else y0 + (x - x0) * (y1 - y0) / (x1 - x0)


def mired_to_uv(mired, dbb):
    if not 0.0 <= mired <= 640.0:
        raise ValueError('Mired is outside the blackbody calibration')
    u, v = polyline_eval(_U_POLY, mired), polyline_eval(_V_POLY, mired)
    i = min(len(_CROSS) - 1, math.floor(mired / _MIRED_STEP + 1e-10))
    cx, cy = _CROSS[i]
    du, dv = u - cx, v - cy
    length = math.hypot(du, dv)
    return (u, v) if length == 0 else (u + dbb * du / length, v + dbb * dv / length)


def uv_to_xy(u, v):
    d = u - 4 * v + 2
    if abs(d) <= 1e-10:
        raise ValueError('Singular uv chromaticity')
    return 1.5 * u / d, v / d


def xy_to_uv(x, y):
    d = -2 * x + 12 * y + 3
    if abs(d) <= 1e-10:
        raise ValueError('Singular xy chromaticity')
    return 4 * x / d, 6 * y / d


def uv_to_mired(u, v):
    for i, (cx, cy) in enumerate(_CROSS):
        u1, v1 = _U[i+1], _V[i+1]
        du, dv = u - cx, v - cy
        length = math.hypot(du, dv)
        ru, rv = (0.0, 0.0) if length == 0 else (du / length, dv / length)
        su, sv = _U[i] - u1, _V[i] - v1
        sl = math.hypot(su, sv)
        sn, tn = su / sl, sv / sl
        tu, tv = (-rv, ru) if tn * ru - sn * rv < 0 else (rv, -ru)
        denom = sn * tu + tn * tv
        if denom == 0:
            continue
        invd = 1 / denom
        pu, pv = u - u1, v - v1
        t = (tu * invd) * pu + (tv * invd) * pv
        if -1e-10 <= t <= sl + sl * 1e-10:
            mired = (_MIRED[i+1] * (sl - t) + _MIRED[i] * t) / sl
            dbb = (sn * invd) * pv - (tn * invd) * pu
            return mired, dbb
    raise ValueError('WB chromaticity is outside the blackbody calibration')


def kelvin_to_xy(kelvin, dbb):
    if not kelvin > 0:
        raise ValueError('Expected positive Kelvin')
    return uv_to_xy(*mired_to_uv(1e6 / kelvin, dbb))


def xy_to_kelvin(x, y):
    mired, dbb = uv_to_mired(*xy_to_uv(x, y))
    if mired <= 0:
        raise ValueError('Expected positive mired')
    return 1e6 / mired, dbb


def _xyz(xy):
    x, y = xy
    return x, y, 1 - x - y


class _RGBSpace:
    def __init__(self, primaries, white_point):
        matrix = np.array([_xyz(xy) for xy in primaries]).T
        inverse = np.linalg.inv(matrix)
        white = inverse @ _xyz(white_point)
        self.matrix = matrix
        self.white = white
        self.inverse = inverse
        self.white_scale = 3 * white

    def rgb_to_xy(self, rgb):
        xyz = self.matrix @ (self.white * rgb)
        total = sum(xyz)
        if not math.isfinite(total) or total == 0:
            raise ValueError('Invalid XYZ luminance')
        return float(xyz[0] / total), float(xyz[1] / total)

    def xy_to_rgb(self, xy):
        return tuple(map(float, (self.inverse @ _xyz(xy)) / self.white_scale))


_SRGB = _RGBSpace(_CAL['srgb_primaries'], _CAL['srgb_white_point'])
_CAMERA_PRIMARIES = [_SRGB.rgb_to_xy(row) for row in _CAL['s5m2_matrix']]
_CAMERA_SPACE = _RGBSpace(_CAMERA_PRIMARIES, kelvin_to_xy(*_TARGETS[9]))


class S5M2WBCalc:
    def __init__(self, anchors=None):
        anchors = parse_wb_info(anchors)
        self.ref_r, self.ref_b = anchors[9]
        cam_to_int = [(0.0, 0.0), (640.0, 640.0)]
        dbb_offset = [(0.0, 0.0), (640.0, 0.0)]
        for key in _ANCHOR_IDS:
            k_cam, dbb_cam = _TARGETS[key]
            k_int, dbb_int = self._wb_to_internal(*anchors[key])
            m_cam = 1e6 / k_cam
            cam_to_int.append((m_cam, 1e6 / k_int))
            dbb_offset.append((m_cam, dbb_int - dbb_cam))
        self.cam_to_int = sorted(cam_to_int)
        self.int_to_cam = sorted((y, x) for x, y in cam_to_int)
        self.dbb_offset = sorted(dbb_offset)

    def _wb_to_internal(self, wb_r, wb_b):
        rgb = self.ref_r / wb_r, 1.0, self.ref_b / wb_b
        return xy_to_kelvin(*_CAMERA_SPACE.rgb_to_xy(rgb))

    def wb_to_kelvin(self, wb_r, wb_b):
        if not (_positive_real(wb_r) and _positive_real(wb_b)):
            raise ValueError('Expected finite positive as-shot WB ratios')
        k_int, dbb_int = self._wb_to_internal(float(wb_r), float(wb_b))
        m_cam = polyline_eval(self.int_to_cam, 1e6 / k_int)
        return 1e6 / m_cam, dbb_int - polyline_eval(self.dbb_offset, m_cam)

    def kelvin_to_wb(self, kelvin, dbb):
        if not kelvin > 0:
            raise ValueError('Expected positive Kelvin')
        m_cam = 1e6 / kelvin
        m_int = polyline_eval(self.cam_to_int, m_cam)
        if m_int <= 0:
            raise ValueError('Expected positive internal mired')
        dbb_int = dbb + polyline_eval(self.dbb_offset, m_cam)
        r, g, b = _CAMERA_SPACE.xy_to_rgb(kelvin_to_xy(1e6 / m_int, dbb_int))
        if abs(r) <= 1e-10 or abs(b) <= 1e-10:
            raise ValueError('Singular target WB')
        wb_r, wb_b = self.ref_r * g / r, self.ref_b * g / b
        if not (0.0 <= wb_r <= 99.0 and 0.0 <= wb_b <= 99.0):
            raise ValueError('Target WB is outside [0, 99]')
        return wb_r, wb_b

    def dbb_min_max(self, kelvin, tol=0.0001):
        if not _positive_real(tol):
            raise ValueError('Expected positive DBB tolerance')
        lo, hi = -0.05, 0.05
        step = (hi - lo) / 10.0

        def valid(dbb):
            try:
                self.kelvin_to_wb(kelvin, dbb)
            except ValueError:
                return False
            return True

        def bound(start, step):
            good = start
            while lo <= good <= hi and not valid(good):
                good += step
            if not lo <= good <= hi:
                raise ValueError('No valid DBB for requested Kelvin')
            if abs(good - start) > abs(start) * 1e-10:
                bad = good - step
                while abs(bad - good) > tol:
                    mid = (bad + good) / 2
                    if mid in (bad, good):
                        break
                    if valid(mid):
                        good = mid
                    else:
                        bad = mid
            return max(lo, min(hi, good))

        return bound(lo, step), bound(hi, -step)

    def evaluate(self, as_shot_wb, *, wb_temp=0.0, wb_tint=0.0, wb_kelvin=None, wb_dbb=None):
        wb_temp, wb_tint, wb_kelvin, wb_dbb = validate_wb_controls(wb_temp, wb_tint, wb_kelvin, wb_dbb)
        as_shot_kelvin, as_shot_dbb = self.wb_to_kelvin(*as_shot_wb)
        k0, d0 = f32(as_shot_kelvin), f32(as_shot_dbb)
        if wb_temp == wb_tint == 0 and wb_kelvin is None and wb_dbb is None:
            k, d = k0, d0
            dbb_min, dbb_max = self.dbb_min_max(k)
            wb_r = wb_b = 1.0
        else:
            k = _slider(k0, wb_temp, 2000.0, 9000.0)
            d = _slider(d0, wb_tint, -0.05, 0.05)
            k = max(2000.0, min(90000.0, k)) if wb_kelvin is None else wb_kelvin
            d = d if wb_dbb is None else wb_dbb
            dbb_min, dbb_max = self.dbb_min_max(k)
            d = max(dbb_min, min(dbb_max, d))
            r, b = self.kelvin_to_wb(k, d)
            wb_r, wb_b = f32(r / as_shot_wb[0]), f32(b / as_shot_wb[1])
        return dict(wb_r=wb_r, wb_b=wb_b, as_shot_kelvin=as_shot_kelvin, as_shot_dbb=as_shot_dbb,
                    target_kelvin=k, target_dbb=d, dbb_min=dbb_min, dbb_max=dbb_max)


def _slider(base, value, lo, hi):
    if value == 0:
        return base
    span = max(base, hi) - base if value > 0 else base - min(base, lo)
    target = base + span * value / 100.0
    return math.copysign(math.floor(abs(target * 10000.0) + 0.5), target) / 10000.0


@lru_cache(maxsize=32)
def _cached_calc(packed):
    return S5M2WBCalc(packed)


def s5m2_wb_calc(wb_info=None):
    return _cached_calc(pack_anchors(parse_wb_info(wb_info)))
