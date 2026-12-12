from abc import ABC, abstractmethod

from ..codecs import MosaicEncoder
from ..models import ModeOption, MappingPlan, MappedMosaic


class ColorMapperStrategy(ABC):
    strategy_id: str
    supported_modes: tuple[ModeOption, ...]

    def modes_for_pair(self, pair) -> tuple[ModeOption, ...]:
        return self.supported_modes

    def supports_target(self, writer) -> bool:
        return True

    @abstractmethod
    def resolve_plan(self, exif, info, pair, writer, mode) -> MappingPlan: ...

    @abstractmethod
    def map_mosaic(self, mosaic, info, geometry, target, plan, *, region, work_dir, home) -> MappedMosaic: ...

    def map_and_encode_rw2(self, mosaic, info, geometry, target, plan, codec_params: MosaicEncoder, *, work_dir, home):
        mapped = self.map_mosaic(mosaic, info, geometry, target, plan, region='full_shell',
                                 work_dir=work_dir, home=home)
        stripes = codec_params.encode(mapped.mosaic, work_dir, home=home)
        return mapped, stripes
