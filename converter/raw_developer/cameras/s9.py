"""Development calibration for the Panasonic DC-S9."""
from ..reference_frontend import LogEncoding
from ..reference_raw_state import s5m2_style_policy, s5m2_wb_outputs
from ..reference_wb import _CAL
from .s5m2 import S5M2CameraProfile

# Measured from native DC-S9 RW2 0x0027 WB anchor tables (Daylight, Cloudy, Shade, Incandescent).
S9_DEFAULT_ANCHORS = {
    '9': [529, 256, 428],
    '10': [562, 256, 402],
    '11': [593, 256, 383],
    '3': [363, 256, 657],
}

_CALIBRATION = dict(_CAL, camera_matrix=_CAL['s5m2_matrix'], anchor_targets=_CAL['s5m2_anchor_targets'],
                    default_anchors=S9_DEFAULT_ANCHORS)
_LOG_12BIT = LogEncoding(epsilon=204.75, linear_span=4095.)
_LOG_14BIT = LogEncoding(epsilon=819., linear_span=16380.)


def _normalize_source_style(source_style):
    if type(source_style) is int and source_style > 27:
        return 1
    return source_style


class S9CameraProfile(S5M2CameraProfile):
    model_id = 'DC-S9'
    display_name = 'S9'
    # DC-S9 uses electronic shutter with 12-bit RW2 readout (black=128, max=4095).
    pixel_max = 4095
    log_encoding = _LOG_12BIT

    def signal_scale(self, maxima):
        if (isinstance(maxima, (tuple, list)) and len(maxima) == 3
                and all(type(v) is int for v in maxima) and max(maxima) == 16383):
            return 16383, _LOG_14BIT
        return self.pixel_max, self.log_encoding

    def style_policy(self, iso, source_style, target_style_id):
        return s5m2_style_policy(iso, _normalize_source_style(source_style), target_style_id)

    def wb_outputs(self, iso, source_style, rgb_levels, digital_gains=None):
        return s5m2_wb_outputs(iso, _normalize_source_style(source_style), rgb_levels, digital_gains)

    def wb_calibration_data(self):
        return _CALIBRATION
