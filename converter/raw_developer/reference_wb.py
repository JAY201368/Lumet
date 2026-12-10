"""Lumix white-balance calibration and the recovered LUMIX Lab slider mapping."""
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


def parse_wb_info(value, *, default_anchors=DEFAULT_S5M2_ANCHORS):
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
            return default_anchors.copy()
        anchors = {}
        for key, (r, b) in zip(_ANCHOR_IDS, pairs):
            if not (_positive_real(r) and _positive_real(b)):
                raise ValueError('Invalid WBInfo ratios')
            anchors[key] = (float(r), float(b))
        return anchors
    except (KeyError, TypeError, ValueError, struct.error):
        return default_anchors.copy()


def pack_anchors(anchors):
    return tuple(float(value) for key in _ANCHOR_IDS for value in anchors[key])


def _crossings(u, v, slopes):
    normals = []
    for slope in slopes:
        inv = 1.0 / slope
        length = math.hypot(inv, 1.0)
        sign = -1.0 if inv < 0 else 1.0
        normals.append((sign / length, sign * inv / length))
    result = []
    for i, ((nx, ny), (next_x, next_y)) in enumerate(zip(normals, normals[1:])):
        det = ny * next_x - nx * next_y
        t = (-next_y * (u[i] - u[i+1]) + next_x * (v[i] - v[i+1])) / det
        result.append((u[i] - nx * t, v[i] - ny * t))
    return tuple(result)


def polyline_eval(points, x):
    if x <= points[0][0]:
        i = 0
    elif x >= points[-1][0]:
        i = len(points) - 2
    else:
        i = bisect_right(points, (x, math.inf)) - 1
    (x0, y0), (x1, y1) = points[i:i+2]
    return y0 if x1 == x0 else y0 + (x - x0) * (y1 - y0) / (x1 - x0)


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


class _Calibration:
    def __init__(self, data):
        def field(name, legacy):
            return data[name] if name in data else data[legacy]

        self.mired, self.u, self.v, slopes = zip(*data['blackbody_table'])
        self.u_poly = tuple(zip(self.mired, self.u))
        self.v_poly = tuple(zip(self.mired, self.v))
        self.mired_step = data['mired_step']
        self.cross = _crossings(self.u, self.v, slopes)
        levels = field('default_anchors', 's5m2_default_anchors')
        self.anchors = {int(k): (r/g, b/g) for k, (r, g, b) in levels.items()}
        self.targets = {int(k): v for k, v in field('anchor_targets', 's5m2_anchor_targets').items()}
        srgb = _RGBSpace(data['srgb_primaries'], data['srgb_white_point'])
        primaries = [srgb.rgb_to_xy(row) for row in field('camera_matrix', 's5m2_matrix')]
        self.space = _RGBSpace(primaries, self.kelvin_to_xy(*self.targets[9]))

    def mired_to_uv(self, mired, dbb):
        if not 0.0 <= mired <= 640.0:
            raise ValueError('Mired is outside the blackbody calibration')
        u, v = polyline_eval(self.u_poly, mired), polyline_eval(self.v_poly, mired)
        i = min(len(self.cross) - 1, math.floor(mired / self.mired_step + 1e-10))
        cx, cy = self.cross[i]
        du, dv = u - cx, v - cy
        length = math.hypot(du, dv)
        return (u, v) if length == 0 else (u + dbb * du / length, v + dbb * dv / length)

    def uv_to_mired(self, u, v):
        for i, (cx, cy) in enumerate(self.cross):
            u1, v1 = self.u[i+1], self.v[i+1]
            du, dv = u - cx, v - cy
            length = math.hypot(du, dv)
            ru, rv = (0.0, 0.0) if length == 0 else (du / length, dv / length)
            su, sv = self.u[i] - u1, self.v[i] - v1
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
                mired = (self.mired[i+1] * (sl - t) + self.mired[i] * t) / sl
                dbb = (sn * invd) * pv - (tn * invd) * pu
                return mired, dbb
        raise ValueError('WB chromaticity is outside the blackbody calibration')

    def kelvin_to_xy(self, kelvin, dbb):
        if not kelvin > 0:
            raise ValueError('Expected positive Kelvin')
        return uv_to_xy(*self.mired_to_uv(1e6 / kelvin, dbb))

    def xy_to_kelvin(self, x, y):
        mired, dbb = self.uv_to_mired(*xy_to_uv(x, y))
        if mired <= 0:
            raise ValueError('Expected positive mired')
        return 1e6 / mired, dbb


class _Identity:
    """Hold the calibration alive while its precomputed tables are cached."""
    def __init__(self, data):
        self.data = data

    def __hash__(self):
        return id(self.data)

    def __eq__(self, other):
        return self.data is other.data


@lru_cache(maxsize=32)
def _prepared(key):
    return _Calibration(key.data)


class LumixWBCalc:
    def __init__(self, calibration, anchors=None):
        self.cal = _prepared(_Identity(calibration))
        anchors = parse_wb_info(anchors, default_anchors=self.cal.anchors)
        self.ref_r, self.ref_b = anchors[9]
        cam_to_int = [(0.0, 0.0), (640.0, 640.0)]
        dbb_offset = [(0.0, 0.0), (640.0, 0.0)]
        for key in _ANCHOR_IDS:
            k_cam, dbb_cam = self.cal.targets[key]
            k_int, dbb_int = self._wb_to_internal(*anchors[key])
            m_cam = 1e6 / k_cam
            cam_to_int.append((m_cam, 1e6 / k_int))
            dbb_offset.append((m_cam, dbb_int - dbb_cam))
        self.cam_to_int = sorted(cam_to_int)
        self.int_to_cam = sorted((y, x) for x, y in cam_to_int)
        self.dbb_offset = sorted(dbb_offset)

    def _wb_to_internal(self, wb_r, wb_b):
        rgb = self.ref_r / wb_r, 1.0, self.ref_b / wb_b
        return self.cal.xy_to_kelvin(*self.cal.space.rgb_to_xy(rgb))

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
        r, g, b = self.cal.space.xy_to_rgb(self.cal.kelvin_to_xy(1e6 / m_int, dbb_int))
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


class S5M2WBCalc(LumixWBCalc):
    def __init__(self, anchors=None):
        super().__init__(_CAL, anchors)


@lru_cache(maxsize=64)
def _cached_calc(key, packed):
    return S5M2WBCalc(packed) if key.data is _CAL else LumixWBCalc(key.data, packed)


def wb_calc_for_calibration(calibration, wb_info=None):
    key = _Identity(calibration)
    anchors = parse_wb_info(wb_info, default_anchors=_prepared(key).anchors)
    return _cached_calc(key, pack_anchors(anchors))


def s5m2_wb_calc(wb_info=None):
    return wb_calc_for_calibration(_CAL, wb_info)
