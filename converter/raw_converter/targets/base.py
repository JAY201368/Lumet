from abc import ABC, abstractmethod
from dataclasses import dataclass
import numpy as np

from ..models import TemplateRenderTags, CodecParameters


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


class TargetLumixWriter(ABC):
    spec: TargetLumixSpec

    @abstractmethod
    def load_template(self, template_id, template_dir): ...

    @abstractmethod
    def read_render_tags(self, template_id, template_dir) -> TemplateRenderTags: ...

    @abstractmethod
    def prepare_metadata(self, prefix, app, exif, wb, lens_policy, crop, ctemp_position,
                         *, default_lens_name): ...

    @abstractmethod
    def codec_parameters(self, prefix) -> CodecParameters: ...

    @abstractmethod
    def browsing_preview(self, mosaic, crop, wb): ...

    @abstractmethod
    def estimate_ctemp_position(self, wb_levels): ...

    @abstractmethod
    def assemble_rw2(self, prefix, app, image, stripes): ...

    @abstractmethod
    def verify_rw2(self, path, mosaic, crop, wb): ...
