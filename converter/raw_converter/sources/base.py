from abc import ABC, abstractmethod
from pathlib import Path

import numpy as np

from lumix_raw_contract import PhotoExifSummary, bayer_phase_xor
from ..models import CropGeometry, SourceRawInfo
from ..targets.base import TargetLumixSpec


def mapping_phases(source_pattern, target_pattern):
    """Even crop origins preserve each grid's phase. Interpolate across grids in the mapper."""
    return bayer_phase_xor(source_pattern), bayer_phase_xor(target_pattern)


def extract_libraw_xyz_to_cam(raw) -> np.ndarray | None:
    matrix = getattr(raw, 'rgb_xyz_matrix', None)
    if matrix is None:
        return None
    try:
        matrix = np.asarray(matrix, dtype=float)
    except (TypeError, ValueError, OverflowError):
        return None
    if matrix.ndim != 2 or min(matrix.shape) < 3:
        return None
    matrix = matrix[:3, :3]
    if not np.isfinite(matrix).all():
        return None
    determinant = np.linalg.det(matrix)
    if not np.isfinite(determinant) or abs(determinant) < 1e-8:
        return None
    return matrix.copy()


class SourceCameraAdapter(ABC):
    source_id: str
    brand: str
    display_name: str
    extensions: tuple[str, ...]
    default_lens_name: str
    supports_pcs: bool = True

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
