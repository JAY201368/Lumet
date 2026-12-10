"""Independent source, target and mapping strategy registrations."""
import json
from pathlib import Path

from .assets_loader import HOME, load_profile
from .models import ConversionPairSpec
from .sources.base import SourceCameraAdapter
from .sources.nikon_zf import NikonZfAdapter
from .targets.base import TargetLumixWriter
from .targets.s5m2 import S5M2Rw2Writer
from .mappers.base import ColorMapperStrategy
from .mappers.dual_illuminant_matrix import DualIlluminantMatrixMapper


class ConverterRegistry:
    def __init__(self):
        self.sources: dict[str, SourceCameraAdapter] = {}
        self.targets: dict[str, TargetLumixWriter] = {}
        self.mappers: dict[str, ColorMapperStrategy] = {}
        self.pairs: dict[tuple[str, str], ConversionPairSpec] = {}

    def register_source(self, adapter):
        self.sources[adapter.source_id] = adapter

    def register_target(self, writer):
        self.targets[writer.spec.model_id] = writer

    def register_mapper(self, mapper):
        self.mappers[mapper.strategy_id] = mapper

    def register_pair(self, pair):
        self.pairs[pair.source_id, pair.target_model_id] = pair

    def supported_extensions(self):
        return tuple(sorted({ext.lower() for adapter in self.sources.values() for ext in adapter.extensions}))

    def sources_for_extension(self, ext):
        ext = '.' + ext.lower().lstrip('.')
        return [a for a in self.sources.values() if ext in map(str.lower, a.extensions)]

    def match_source(self, path, exif):
        for adapter in self.sources_for_extension(Path(path).suffix):
            if adapter.matches_metadata(exif):
                return adapter
        raise ValueError(f'Unsupported source camera {exif.get("Model")!r}')

    def get_target(self, model_id):
        try:
            return self.targets[model_id]
        except KeyError as exc:
            raise ValueError(f'Unknown target model {model_id!r}') from exc

    def get_pair(self, source_id, target_model_id):
        try:
            return self.pairs[source_id, target_model_id]
        except KeyError as exc:
            raise ValueError(f'No conversion pair for {source_id} → {target_model_id}') from exc

    def pairs_for_source(self, source_id):
        return [p for p in self.pairs.values() if p.source_id == source_id]

    def list_sources(self):
        return list(self.sources.values())

    def list_targets(self):
        return list(self.targets.values())

    def list_pairs(self):
        return list(self.pairs.values())

    def default_target_model(self):
        return 'DC-S5M2'


def default_registry(home=None):
    assets = Path(home or HOME)/'assets'
    profile = assets/'profiles.json'
    registry = ConverterRegistry()
    registry.register_source(NikonZfAdapter())
    registry.register_target(S5M2Rw2Writer(profile))
    registry.register_mapper(DualIlluminantMatrixMapper())
    registry.register_pair(ConversionPairSpec('nikon_zf_to_s5m2', 'nikon_zf', 'DC-S5M2',
                                             'dual_illuminant_matrix', profile, assets/'templates',
                                             load_profile(profile)['version']))
    for path in sorted(assets.glob('pairs/*/pair.json')):
        fields = json.loads(path.read_text(encoding='utf-8'))
        for key in ('profile_path', 'template_dir'):
            fields[key] = (path.parent/fields[key]).resolve()
        registry.register_pair(ConversionPairSpec(**fields))
    return registry
