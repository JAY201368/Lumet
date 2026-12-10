from abc import ABC, abstractmethod
from pathlib import Path

from lumix_raw_contract import PhotoExifSummary, bayer_phase_xor
from ..models import CropGeometry, SourceRawInfo
from ..targets.base import TargetLumixSpec


def mapping_phases(source_pattern, target_pattern):
    """Even crop origins preserve each grid's phase. Interpolate across grids in the mapper."""
    return bayer_phase_xor(source_pattern), bayer_phase_xor(target_pattern)


class SourceCameraAdapter(ABC):
    source_id: str
    brand: str
    display_name: str
    extensions: tuple[str, ...]
    default_lens_name: str

    @abstractmethod
    def matches_metadata(self, exif: dict) -> bool: ...

    @abstractmethod
    def read_metadata(self, path: Path, *, home: Path) -> dict: ...

    @abstractmethod
    def read_raw_info(self, raw) -> SourceRawInfo: ...

    @abstractmethod
    def compute_crop_geometry(self, sizes, visible_shape, target: TargetLumixSpec) -> CropGeometry: ...

    @abstractmethod
    def format_exif_summary(self, exif: dict, path: Path) -> PhotoExifSummary: ...
