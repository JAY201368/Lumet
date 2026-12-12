"""Development calibration for the Panasonic DC-S5M2."""
import json
from pathlib import Path
import struct

from ..rw2_layout import Rw2Layout
from ..reference_frontend import LogEncoding
from ..reference_lens import aberration_rates, distortion_rate
from ..models import LumixCameraProfile, file_sha256
from ..reference_raw_state import PRELUT_ADDRESSES, s5m2_cnv2_brightness, s5m2_style_policy, s5m2_wb_outputs, style_weight
from ..reference_nr_parameters import normal_raw_nr_buffers
from ..reference_tone import tone_curve
from ..reference_wb import _CAL

PRELUT_FILE = 'low-iso-prelut.json'
_BINARY = 'Frameworks/TECHOR_FilterKit.framework/TECHOR_FilterKit'
_CALIBRATION_SOURCE_CHANGED = 'Low-ISO calibration source changed; re-audit its layout before rendering'
STYLES = {
    'standard': (1, '标准'), 'vivid': (2, '鲜艳'), 'natural': (3, '自然'),
    'monochrome': (4, '单色'), 'landscape': (5, '风景'), 'portrait': (6, '人像'),
    'l_monochrome': (8, 'L.单色'), '709like': (11, 'Like709'),
    'l_monochrome_d': (13, 'L.单色D'), 'flat': (14, '平坦'), 'vlog': (15, 'V-Log'),
    'cinelike_d2': (16, '电影风格D2'), 'cinelike_v2': (17, '电影风格V2'),
    'l_monochrome_s': (18, 'L.单色S'), 'l_classicneo': (19, 'L.经典Neo'),
    'leica_monochrome': (20, 'LEICA单色'),
}
FRAMEWORK_SHA = '73eacb857a1c722226a1e1ff8c7c6af5b6535e4e64d0e363a1a6236a081fadc6'


STYLE_GROUPS = {
    'standard': ('standard', 'natural', 'vivid', 'landscape', 'portrait', 'flat'),
    'cinema': ('vlog', '709like', 'cinelike_d2', 'cinelike_v2', 'l_classicneo'),
    'monochrome': ('monochrome', 'l_monochrome', 'l_monochrome_d', 'l_monochrome_s', 'leica_monochrome'),
}


def _style_paths(bundle, style_id):
    directory = bundle / 'photoStyleLUT/S5M2'
    return [directory / f'lut_{style_id}{suffix}.bin' for suffix in ('', '_low', '_high')]


def _calibrated_tone(binary, digest, iso_name, target_id):
    if digest != FRAMEWORK_SHA:
        raise ValueError('Low-ISO calibration source changed; re-audit its layout before rendering')
    with binary.open('rb') as stream:
        stream.seek(PRELUT_ADDRESSES[iso_name] + 196 * target_id)
        values = struct.unpack('<98H', stream.read(196))
    return tone_curve(values[:49], values[49:])


def _read_prelut_json(path):
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except ValueError as error:
        raise ValueError(_CALIBRATION_SOURCE_CHANGED) from error
    if (not isinstance(data, dict) or data.get('source_sha256') != FRAMEWORK_SHA
            or not isinstance(data.get('isos'), dict)):
        raise ValueError(_CALIBRATION_SOURCE_CHANGED)
    return data


def _prelut_entry(data, iso_name, target_id):
    try:
        entry = data['isos'][str(iso_name)][str(target_id)]
        x, y = entry['x'], entry['y']
    except (KeyError, TypeError) as error:
        raise ValueError(_CALIBRATION_SOURCE_CHANGED) from error
    if not all(isinstance(axis, list) and len(axis) == 49
               and all(type(value) is int and 0 <= value <= 65535 for value in axis)
               for axis in (x, y)):
        raise ValueError(_CALIBRATION_SOURCE_CHANGED)
    return x, y


def _calibrated_tone_from_bundle(bundle, iso_name, target_style_id, *, hash_fn=file_sha256):
    prelut = Path(bundle) / PRELUT_FILE
    if prelut.is_file():
        x, y = _prelut_entry(_read_prelut_json(prelut), iso_name, target_style_id)
        return tone_curve(x, y)
    binary = Path(bundle) / _BINARY
    return _calibrated_tone(binary, hash_fn(binary), iso_name, target_style_id)


def _bundle_tone_valid(bundle, *, hash_fn=file_sha256) -> bool:
    prelut = Path(bundle) / PRELUT_FILE
    try:
        if prelut.is_file():
            data = _read_prelut_json(prelut)
            for iso_name in PRELUT_ADDRESSES:
                for target_id, _ in STYLES.values():
                    _prelut_entry(data, iso_name, target_id)
            return True
        binary = Path(bundle) / _BINARY
        return binary.is_file() and hash_fn(binary) == FRAMEWORK_SHA
    except (OSError, ValueError, KeyError, TypeError):
        return False


_CALIBRATION = dict(_CAL, camera_matrix=_CAL['s5m2_matrix'], anchor_targets=_CAL['s5m2_anchor_targets'],
                    default_anchors=_CAL['s5m2_default_anchors'])


class S5M2CameraProfile(LumixCameraProfile):
    model_id = 'DC-S5M2'
    display_name = 'S5M2'
    bayer_pattern = 'RGGB'
    pixel_max = 16383
    wb_unit = 256
    log_encoding = LogEncoding(epsilon=819., linear_span=16380.)
    # The traced decoder uses the green black tag for every Bayer position.
    rw2_layout = Rw2Layout(iso=0x37, maxima=(14, 15, 16), black=29, wb_levels=(36, 37, 38),
                           digital_gains=(24, 25, 26), wb_info=0x27, ctemp=0x11c,
                           distortion=0x119, aberration=0x11b)
    lens_correction_supported = True
    style_weight = staticmethod(style_weight)
    styles = STYLES
    style_groups = STYLE_GROUPS
    style_paths = staticmethod(_style_paths)
    wb_outputs = staticmethod(s5m2_wb_outputs)
    cnv2_brightness = staticmethod(s5m2_cnv2_brightness)
    low_iso_tone = staticmethod(_calibrated_tone_from_bundle)
    bundle_tone_valid = staticmethod(_bundle_tone_valid)
    nr_buffers = staticmethod(normal_raw_nr_buffers)

    def lens_tables(self, meta):
        distortion, ca = meta.lens.distortion_blob, meta.lens.aberration_blob
        rates = channels = None
        if distortion and len(distortion) == 32 and distortion[14] == 1:
            values = struct.unpack('<16h', distortion)
            rates = distortion_rate([values[i] for i in (5, 8, 4, 11)])
        if ca and len(ca) == 64 and ca[29] == 1:
            channels = aberration_rates(ca, meta.width, meta.height)
        return rates, channels

    def style_policy(self, iso, source_style, target_style_id):
        return s5m2_style_policy(iso, source_style, target_style_id)

    def wb_calibration_data(self):
        return _CALIBRATION

    def low_iso_tone_source(self, bundle):
        prelut = bundle / PRELUT_FILE
        return prelut if prelut.is_file() else bundle / _BINARY
