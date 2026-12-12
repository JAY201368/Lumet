"""Conversion options, calibration plans and native pixel geometry."""
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import numpy as np
from lumix_raw_contract import SensorCrop

VERSION = '2.0.1'
CONVERTER_NAME = 'Lumet'
STAGE_FRACTIONS = {'读取 NEF 与拍摄信息': .02, '读取 RAW 与拍摄信息': .02, '映射颜色与生成目标 RAW': .18,
                   '编码 RW2': .43, '验证 RAW 并更新照片预览': .72, '完成': .98}


@dataclass(frozen=True)
class ModeOption:
    id: str
    label: str


@dataclass(frozen=True)
class ConversionOptions:
    target_model: str = 'DC-S5M2'
    mode: str = 'auto'
    lens_policy: str = 'neutral'
    include_previews: bool = True
    strategy: str | None = None
    source_camera: str | None = None


@dataclass
class SourceRawInfo:
    black_by_site: np.ndarray
    white_level: int
    bit_scale: float
    src_ceiling: float
    bayer_pattern: str
    visible_shape: tuple[int, int]
    camera_whitebalance: list[float]
    xyz_to_cam: np.ndarray | None = None
    pcs_calibration: Any = None


@dataclass(frozen=True)
class CropGeometry:
    source_visible_shape: tuple[int, int]
    source_crop: SensorCrop
    source_visible_crop: SensorCrop
    source_effective_crop: SensorCrop
    source_optical_bounds: dict[str, int]
    output_crop: SensorCrop
    resampling: str = '1:1_native_bayer_malvar_he_cutler'

    def to_report_dict(self):
        return dict(asdict(self), source_visible_shape=list(self.source_visible_shape))


@dataclass(frozen=True)
class TemplateRenderTags:
    digital_gains: tuple[int, int, int]
    maxima: tuple[int, int, int]
    wb_info: bytes | None


@dataclass
class CodecParameters:
    stripe_widths: list[int]
    stripe_lefts: list[int]
    huffman_table: list[int]


@dataclass(frozen=True)
class ConversionPairSpec:
    pair_id: str
    source_id: str
    target_model_id: str
    strategy_id: str
    profile_path: Path | None = None
    version: str = '1.0.0'
    tier: str = 'direct_pair'
    match_path: Path | None = None
    family_targets: tuple[str, ...] | None = None
    family_priority: int = 0


@dataclass
class MappingPlan:
    target_wb_levels: np.ndarray
    ctemp_position: int
    warnings: tuple[str, ...]
    strategy_data: dict[str, Any]
    audit_fields: dict[str, Any]
    warm_light_weight: float | None = None
    preferred_template_id: str | None = None


@dataclass
class MappedMosaic:
    mosaic: np.ndarray
    crop: SensorCrop
    negative_fraction: float | None = None
    over_range_fraction: float | None = None
