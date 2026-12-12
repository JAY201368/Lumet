"""Select and load target-owned RW2 compatibility shells."""
from abc import ABC, abstractmethod
from bisect import bisect_left
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
import zlib

import numpy as np

from ..assets_loader import HOME
from ..models import TemplateRenderTags
from . import rw2_container

S5M2_ASSETS = Path('assets/targets/DC-S5M2')
DEFAULT_ISO_ANCHORS = (100, 200, 400, 800, 1600, 3200, 6400, 12800)


@dataclass(frozen=True)
class TemplateContext:
    iso: int
    ctemp_position: int
    warm_light_weight: float | None = None  # 0.0 daylight, 1.0 lowlight
    preferred_template_id: str | None = None


@dataclass(frozen=True)
class Rw2TemplateShell:
    template_id: str
    prefix: bytearray
    exif_app: bytearray


class Rw2TemplateProvider(ABC):
    @abstractmethod
    def available_template_ids(self) -> tuple[str, ...]: ...

    @abstractmethod
    def select_template_id(self, ctx: TemplateContext) -> str: ...

    @abstractmethod
    def load_shell(self, template_id: str) -> Rw2TemplateShell:
        """Return a fresh shell whose buffers the writer may mutate."""
        ...

    @abstractmethod
    def read_render_tags(self, template_id: str) -> TemplateRenderTags: ...


@dataclass(frozen=True)
class TemplateTagLayout:
    """IFD fields copied from a shell when bypassing RW2 encoding."""
    maxima: tuple[int, int, int]
    digital_gains: tuple[int, int, int] | None = None
    wb_info: int | None = None


PANA8_TAGS = TemplateTagLayout((14, 15, 16), (24, 25, 26), 0x27)


@lru_cache(maxsize=32)
def _read_render_tags(template_dir: Path, template_id: str, layout: TemplateTagLayout) -> TemplateRenderTags:
    prefix = zlib.decompress((template_dir/f'{template_id}.prefix.z').read_bytes())
    tags = rw2_container.root(prefix)
    gains = tuple(tags.get(i) for i in layout.digital_gains) if layout.digital_gains else None
    return TemplateRenderTags(gains, tuple(tags.get(i) for i in layout.maxima),
                              tags.get(layout.wb_info) if layout.wb_info in tags.tags else None)


class DirectoryRw2TemplateProvider(Rw2TemplateProvider):
    def __init__(self, template_dir: Path, *, layout: TemplateTagLayout = PANA8_TAGS):
        self.layout = layout
        self.template_dir = Path(template_dir).resolve()

    def available_template_ids(self) -> tuple[str, ...]:
        return tuple(sorted(prefix.name.removesuffix('.prefix.z')
                            for prefix in self.template_dir.glob('*.prefix.z')
                            if prefix.is_file() and prefix.with_name(
                                prefix.name.removesuffix('.prefix.z') + '.exif.z').is_file()))

    def load_shell(self, template_id: str) -> Rw2TemplateShell:
        prefix = zlib.decompress((self.template_dir/f'{template_id}.prefix.z').read_bytes())
        exif_app = zlib.decompress((self.template_dir/f'{template_id}.exif.z').read_bytes())
        return Rw2TemplateShell(template_id, bytearray(prefix), bytearray(exif_app))

    def read_render_tags(self, template_id: str) -> TemplateRenderTags:
        return _read_render_tags(self.template_dir, template_id, self.layout)

    def _require_shell(self, template_id: str) -> str:
        for part in ('prefix', 'exif'):
            path = self.template_dir/f'{template_id}.{part}.z'
            if not path.is_file():
                raise FileNotFoundError(f'RW2 template {template_id!r} is missing {path}')
        return template_id


class SingleShellTemplateProvider(DirectoryRw2TemplateProvider):
    def __init__(self, template_dir: Path, template_id: str | None = None, *, layout: TemplateTagLayout = PANA8_TAGS):
        super().__init__(template_dir, layout=layout)
        if template_id is None:
            available = self.available_template_ids()
            if not available:
                raise FileNotFoundError(f'No RW2 template pairs in {self.template_dir}')
            if 'default' in available:
                template_id = 'default'
            elif len(available) == 1:
                template_id = available[0]
            else:
                raise ValueError(f'Choose a template ID for {self.template_dir}')
        self.template_id = template_id

    def select_template_id(self, ctx: TemplateContext) -> str:
        if ctx.preferred_template_id is not None and ctx.preferred_template_id in self.available_template_ids():
            return ctx.preferred_template_id
        return self._require_shell(self.template_id)


class DualIlluminantIsoTemplateProvider(DirectoryRw2TemplateProvider):
    def __init__(self, template_dir: Path, iso_anchors: tuple[int, ...] = DEFAULT_ISO_ANCHORS,
                 cool_scene: str = 'daylight', warm_scene: str = 'lowlight', ctemp_midpoint: int = 455,
                 *, layout: TemplateTagLayout = PANA8_TAGS):
        super().__init__(template_dir, layout=layout)
        self.iso_anchors = tuple(iso_anchors)
        if not self.iso_anchors or self.iso_anchors[0] <= 0 or any(
                lo >= hi for lo, hi in zip(self.iso_anchors, self.iso_anchors[1:])):
            raise ValueError('ISO anchors must be positive and strictly increasing')
        self.cool_scene = cool_scene
        self.warm_scene = warm_scene
        self.ctemp_midpoint = ctemp_midpoint

    def select_template_id(self, ctx: TemplateContext) -> str:
        if ctx.preferred_template_id is not None and ctx.preferred_template_id in self.available_template_ids():
            return ctx.preferred_template_id

        anchors = self.iso_anchors
        iso = min(max(ctx.iso, anchors[0]), anchors[-1])
        index = bisect_left(anchors, iso)
        picked = anchors[index]
        if index:
            lo, hi = anchors[index - 1], picked
            weight = np.log2(iso/lo) / np.log2(hi/lo)
            picked = lo if weight < 0.5 else hi

        if ctx.warm_light_weight is None:
            cool = ctx.ctemp_position >= self.ctemp_midpoint
        else:
            cool = ctx.warm_light_weight < 0.5
        scene = self.cool_scene if cool else self.warm_scene
        return self._require_shell(f'{scene}_{picked}')


class S5M2TemplateProvider(DualIlluminantIsoTemplateProvider):
    def __init__(self, template_dir: Path | None = None, *, home: Path | None = None,
                 iso_anchors: tuple[int, ...] = DEFAULT_ISO_ANCHORS):
        super().__init__(template_dir or Path(home or HOME)/S5M2_ASSETS/'templates', iso_anchors)
