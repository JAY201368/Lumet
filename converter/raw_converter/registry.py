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
from .mappers.pcs_matrix import PCS_VERSION, PcsMatrixMapper


class ConverterRegistry:
    def __init__(self, *, pcs_strategy_id: str | None = 'pcs_matrix'):
        self.sources: dict[str, SourceCameraAdapter] = {}
        self.targets: dict[str, TargetLumixWriter] = {}
        self.mappers: dict[str, ColorMapperStrategy] = {}
        self.pairs: dict[tuple[str, str], ConversionPairSpec] = {}
        self.pcs_strategy_id = pcs_strategy_id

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
        model = exif.get('Model')
        if isinstance(model, str) and model.strip():
            raise ValueError(f'不支持的源相机机型：{model.strip()}（当前未注册该机型的转换配置）')
        raise ValueError('无法从 EXIF 识别源相机机型，当前不支持此 RAW 文件')

    def get_source(self, source_id: str) -> SourceCameraAdapter:
        try:
            return self.sources[source_id]
        except KeyError as exc:
            raise ValueError(f'Unknown source camera {source_id!r}') from exc

    def get_target(self, model_id):
        try:
            return self.targets[model_id]
        except KeyError as exc:
            raise ValueError(f'Unknown target model {model_id!r}') from exc

    def modes_for_pair(self, pair):
        return self.mappers[pair.strategy_id].modes_for_pair(pair)

    def get_pair(self, source_id, target_model_id):
        return self.resolve_pair(source_id, target_model_id)

    def resolve_pair(self, source_id: str, target_model_id: str, *,
                     strategy_id: str | None = None) -> ConversionPairSpec:
        if strategy_id is not None and strategy_id not in self.mappers:
            raise ValueError(f'Unknown mapping strategy {strategy_id!r}')

        direct = self.pairs.get((source_id, target_model_id))
        if direct is not None and strategy_id in (None, direct.strategy_id):
            return direct

        writer = self.targets.get(target_model_id)
        if writer is not None and writer.spec.sensor_family:
            for pair in self.pairs.values():
                peer = self.targets.get(pair.target_model_id)
                if (pair.source_id == source_id and strategy_id in (None, pair.strategy_id) and
                        peer is not None and peer.spec.sensor_family == writer.spec.sensor_family):
                    return ConversionPairSpec(f'{source_id}_to_{target_model_id}_via_{pair.pair_id}',
                                              source_id, target_model_id, pair.strategy_id, pair.profile_path,
                                              pair.version, tier='sensor_family_pair')

        source = self.sources.get(source_id)
        pcs = self.pcs_strategy_id
        if (source is not None and writer is not None and source.supports_pcs and
                pcs and pcs in self.mappers and strategy_id in (None, pcs)):
            return ConversionPairSpec(f'{source_id}_to_{target_model_id}_pcs', source_id, target_model_id,
                                      pcs, version=PCS_VERSION, tier='pcs')

        if strategy_id:
            raise ValueError(f'No {strategy_id!r} conversion pair for {source_id} → {target_model_id}')
        raise ValueError(f'No conversion pair for {source_id} → {target_model_id}')

    def pairs_for_source(self, source_id):
        return [p for p in self.list_pairs() if p.source_id == source_id]

    def list_sources(self):
        return list(self.sources.values())

    def list_targets(self):
        return list(self.targets.values())

    def list_explicit_pairs(self) -> list[ConversionPairSpec]:
        return list(self.pairs.values())

    def list_pairs(self) -> list[ConversionPairSpec]:
        pairs = self.list_explicit_pairs()
        for source_id in self.sources:
            for target_model_id in self.targets:
                if (source_id, target_model_id) in self.pairs:
                    continue
                try:
                    pair = self.resolve_pair(source_id, target_model_id)
                except ValueError:
                    continue
                pairs.append(pair)
        return pairs

    def default_target_model(self):
        return 'DC-S5M2'


def default_registry(home=None):
    assets = Path(home or HOME)/'assets'
    profile = assets/'profiles.json'
    registry = ConverterRegistry()
    registry.register_source(NikonZfAdapter())
    registry.register_target(S5M2Rw2Writer(home=home))
    registry.register_mapper(DualIlluminantMatrixMapper())
    registry.register_mapper(PcsMatrixMapper(home=home))
    registry.register_pair(ConversionPairSpec('nikon_zf_to_s5m2', 'nikon_zf', 'DC-S5M2',
                                             'dual_illuminant_matrix', profile, load_profile(profile)['version'],
                                             tier='direct_pair', match_path=assets/'nikon_zf_to_s5m2.match.json'))
    for path in sorted(assets.glob('pairs/*/pair.json')):
        fields = json.loads(path.read_text(encoding='utf-8'))
        for name in ('profile_path', 'match_path'):
            if fields.get(name) is not None:
                fields[name] = (path.parent/fields[name]).resolve()
        fields.pop('template_dir', None)
        registry.register_pair(ConversionPairSpec(**fields))
    return registry
