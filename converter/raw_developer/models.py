"""Camera-specific policies used by Lumix frame consumers."""
from abc import ABC, abstractmethod
from pathlib import Path
import hashlib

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
    lens_correction_supported: bool = True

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
