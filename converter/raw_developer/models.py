"""Camera-specific policies used by Lumix frame consumers."""
from abc import ABC, abstractmethod
from pathlib import Path
import hashlib

from lumix_raw_contract import valid_sampling_maxima
from .reference_frontend import LogEncoding
from .rw2_layout import Rw2Layout
from .reference_wb import LumixWBCalc, parse_wb_info, wb_calc_for_calibration


def file_sha256(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


class LumixCameraProfile(ABC):
    model_id: str
    display_name: str
    bayer_pattern: str
    pixel_max: int
    styles: dict[str, tuple[int, str]]
    style_groups: dict[str, tuple[str, ...]]
    lens_correction_supported: bool = False
    rw2_layout: Rw2Layout | None = None
    default_source_style: int = 1
    wb_unit: int = 256

    @property
    @abstractmethod
    def log_encoding(self) -> LogEncoding: ...

    @property
    def default_photo_style(self):
        return 'standard' if 'standard' in self.styles else next(iter(self.styles))

    def native_exif_fields(self):
        return (self.rw2_layout.style_field,) if self.rw2_layout else ()

    def read_sensor_tags(self, tags, fields):
        return self.rw2_layout.decode(tags, fields)

    def signal_scale(self, maxima) -> tuple[int, LogEncoding]:
        return self.pixel_max, self.log_encoding

    def validate_signal(self, maxima, black, pattern):
        maximum, _ = self.signal_scale(maxima)
        if pattern != self.bayer_pattern or not valid_sampling_maxima(maxima, maximum):
            raise ValueError(f'Invalid sampling maximum or Bayer pattern for {self.model_id}')
        levels = (black,)*3 if isinstance(black, int) else black
        if (not isinstance(levels, tuple) or len(levels) != 3 or
                any(type(b) is not int or not 0 <= b < m for b, m in zip(levels, maxima))):
            raise ValueError(f'Invalid RAW black level for {self.model_id}')

    @abstractmethod
    def style_weight(self, *, ctemp_tag, fallback_kelvin) -> tuple[int, float]: ...

    def lens_tables(self, meta):
        """Return optional distortion rates and (red, blue) CA rates for the common lens kernels."""
        return None, None

    def lens_corrections(self, meta):
        if not self.lens_correction_supported or not meta.lens.correction_allowed:
            return None, None
        distortion, ca = self.lens_tables(meta)
        # The common Metal kernels use fixed indices into these radial tables.
        if distortion is not None and len(distortion) != 101:
            raise ValueError(f'Invalid distortion table for {self.model_id}')
        if ca is not None and (len(ca) != 2 or any(len(table) != 1024 for table in ca)):
            raise ValueError(f'Invalid chromatic aberration tables for {self.model_id}')
        return distortion, ca

    @abstractmethod
    def style_paths(self, bundle: Path, style_id: str) -> list[Path]: ...

    @abstractmethod
    def wb_calibration_data(self) -> dict: ...

    def default_wb_anchors(self) -> dict[int, tuple[float, float]]:
        levels = self.wb_calibration_data()['default_anchors']
        return {int(k): (r/g, b/g) for k, (r, g, b) in levels.items()}

    def default_as_shot_wb(self) -> tuple[float, float]:
        return self.default_wb_anchors()[9]

    def parse_wb_info(self, value):
        return parse_wb_info(value, default_anchors=self.default_wb_anchors())

    def wb_calc(self, wb_info=None) -> LumixWBCalc:
        return wb_calc_for_calibration(self.wb_calibration_data(), wb_info)

    @abstractmethod
    def style_policy(self, iso: int, source_style: int, target_style_id: int) -> dict: ...

    @abstractmethod
    def wb_outputs(self, iso: int, source_style: int, rgb_levels, digital_gains=None) -> tuple[float, float, float, float]: ...

    @abstractmethod
    def cnv2_brightness(self, user_brightness: float, green_gain: float) -> float: ...

    @abstractmethod
    def low_iso_tone(self, bundle, iso_name, target_style_id, *, hash_fn=file_sha256): ...

    @abstractmethod
    def low_iso_tone_source(self, bundle: Path) -> Path: ...

    @abstractmethod
    def bundle_tone_valid(self, bundle: Path, *, hash_fn=file_sha256) -> bool: ...

    @abstractmethod
    def nr_buffers(self, iso: int, ui_value: float, *, pixel_max: int = 4095) -> tuple[dict[str, bytes], dict]: ...
