from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any

import numpy as np

from ..models import TemplateRenderTags
from ..codecs import MosaicEncoder
from .templates import Rw2TemplateProvider, Rw2TemplateShell, TemplateContext


@dataclass(frozen=True)
class TargetLumixSpec:
    model_id: str
    short_name: str
    display_name: str
    coded_size: tuple[int, int]
    active_max_size: tuple[int, int]
    active_inset: tuple[int, int]
    bayer_pattern: str
    bit_depth: int
    pedestal: int
    raw_max: int
    target_ceiling: int
    xyz_to_cam: np.ndarray
    min_processing_iso: int = 100
    default_source_style: int = 1
    sensor_family: str | None = None
    wb_unit: int = 256


class TargetLumixWriter(ABC):
    spec: TargetLumixSpec
    template_provider: Rw2TemplateProvider
    pcs_calibration: Any = None

    def select_template(self, ctx: TemplateContext) -> str:
        return self.template_provider.select_template_id(ctx)

    def load_template(self, template_id: str) -> Rw2TemplateShell:
        return self.template_provider.load_shell(template_id)

    def read_render_tags(self, template_id: str) -> TemplateRenderTags:
        return self.template_provider.read_render_tags(template_id)

    @abstractmethod
    def prepare_metadata(self, prefix, app, exif, wb, lens_policy, crop, ctemp_position,
                         *, default_lens_name): ...

    @abstractmethod
    def codec_parameters(self, prefix) -> MosaicEncoder: ...

    @abstractmethod
    def browsing_preview(self, mosaic, crop, wb): ...

    @abstractmethod
    def estimate_ctemp_position(self, wb_levels): ...

    @abstractmethod
    def assemble_rw2(self, prefix, app, image, stripes): ...

    @abstractmethod
    def verify_rw2(self, path, mosaic, crop, wb): ...
