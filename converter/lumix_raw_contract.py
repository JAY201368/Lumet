"""Data shared by RAW producers and consumers. Importable with the standard library."""
from dataclasses import asdict, dataclass
import json
import math
import operator
from pathlib import Path
from typing import Any

CONVERSION_SIDECAR_SCHEMA = 'lumix-raw-conversion/v1'
BAYER_PHASE_XOR = {'RGGB': 0, 'GRBG': 1, 'GBRG': 2, 'BGGR': 3}


@dataclass(frozen=True)
class SensorCrop:
    left: int
    top: int
    width: int
    height: int

    def as_dict(self) -> dict[str, int]:
        return asdict(self)

    def as_libraw_dict(self) -> dict[str, int]:
        return dict(crop_left_margin=self.left, crop_top_margin=self.top,
                    crop_width=self.width, crop_height=self.height)


@dataclass(frozen=True)
class LensCalibrationData:
    distortion_blob: bytes | None = None
    aberration_blob: bytes | None = None
    correction_allowed: bool = True
    policy_reason: str | None = None


@dataclass(frozen=True)
class PhotoExifSummary:
    camera: str
    lens: str | None
    iso: int
    shutter: str | None
    aperture: str | None
    focal_length: str | None
    focal_length_35mm: str | None
    taken_at: str | None
    orientation: int
    source_kind: str

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class LumixRawMetadata:
    camera_model: str
    width: int
    height: int
    bayer_pattern: str
    black_level: int | tuple[int, int, int]  # common level or RGB levels before WB
    maxima: tuple[int, int, int]
    crop: SensorCrop
    iso: int
    source_style: int
    wb_levels: tuple[int, int, int]
    digital_gains: tuple[int, int, int] | None
    wb_info: bytes | None
    ctemp_tag: int | None
    orientation: int
    lens: LensCalibrationData
    exif: PhotoExifSummary
    source_path: Path | None = None
    source_sha256: str | None = None


@dataclass
class LumixRawFrame:
    metadata: LumixRawMetadata
    mosaic: Any
    warnings: tuple[str, ...] = ()
    provenance: dict[str, Any] | None = None


def valid_sampling_maxima(maxima, pixel_max: int) -> bool:
    """Channel clipping levels can differ. The largest defines the shared linear range."""
    return (len(maxima) == 3 and all(type(v) is int and 0 < v <= 65535 for v in maxima)
            and max(maxima) == pixel_max)


def bayer_phase_xor(pattern: str) -> int:
    try:
        return BAYER_PHASE_XOR[pattern.upper()]
    except (AttributeError, KeyError) as exc:
        raise ValueError(f'Invalid Bayer pattern {pattern!r}') from exc


def normalize_bayer_pattern(raw_pattern, color_desc) -> str:
    try:
        desc = color_desc.decode('ascii') if isinstance(color_desc, bytes) else color_desc
        if len(raw_pattern) != 2 or any(len(row) != 2 for row in raw_pattern):
            raise ValueError('Expected a 2×2 Bayer array')
        indices = [operator.index(i) for row in raw_pattern for i in row]
        if min(indices) < 0:
            raise ValueError('Negative Bayer channel index')
        pattern = ''.join(desc[i] for i in indices).upper()
        bayer_phase_xor(pattern)
        return pattern
    except (TypeError, IndexError) as exc:
        raise ValueError('Invalid Bayer channel descriptor or array') from exc


def kelvin_position(kelvin: float) -> int:
    if not math.isfinite(kelvin) or kelvin <= 0:
        raise ValueError('Expected positive finite Kelvin')
    points = ((3000,256),(5000,512),(6500,618),(7500,725))
    index = 0 if kelvin < 5000 else 1 if kelvin < 6500 else 2
    (x0,y0),(x1,y1) = points[index:index+2]
    return int(max(0,min(65535,y0+(kelvin-x0)*(y1-y0)/(x1-x0))))


def verify_neutral_conversion_sidecar(rw2_path: Path, rw2_sha256: str) -> bool:
    try:
        report = json.loads(Path(rw2_path).with_suffix('.json').read_text(encoding='utf-8'))
    except (OSError, ValueError, RecursionError):
        return False
    return (isinstance(report, dict) and report.get('output_sha256') == rw2_sha256
            and report.get('lens_policy') == 'neutral'
            and (report.get('converter') in ('Lumet', 'Zf2Lumix', 'raw_converter')
                 or report.get('schema') == CONVERSION_SIDECAR_SCHEMA))
