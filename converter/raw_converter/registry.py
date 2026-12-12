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
        if type(pair.family_priority) is not int:
            raise ValueError('family_priority must be an integer')
        if pair.family_targets is not None and (not isinstance(pair.family_targets, tuple) or
                not all(isinstance(name, str) and name for name in pair.family_targets)):
            raise ValueError('family_targets must contain target model IDs')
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

    def _family_pair(self, source_id, spec, strategy):
        # Matrix profiles can cross image dimensions, but their signal units
        # and sensor response must agree. Never pick a donor by insertion order.
        fields = ('sensor_family', 'bit_depth', 'pedestal', 'raw_max', 'target_ceiling', 'bayer_pattern')
        candidates = []
        for pair in self.pairs.values():
            if (pair.source_id != source_id or pair.tier != 'direct_pair' or
                    pair.strategy_id not in self.mappers or strategy not in (None, pair.strategy_id) or
                    (pair.family_targets is not None and spec.model_id not in pair.family_targets)):
                continue
            peer = self.targets.get(pair.target_model_id)
            if peer and all(getattr(peer.spec, key) == getattr(spec, key) for key in fields):
                candidates.append(pair)
        candidates.sort(key=lambda p: p.family_priority, reverse=True)
        if not candidates or (len(candidates) > 1 and candidates[0].family_priority == candidates[1].family_priority):
            return None
        pair = candidates[0]
        return ConversionPairSpec(f'{source_id}_to_{spec.model_id}_via_{pair.pair_id}', source_id,
                                  spec.model_id, pair.strategy_id, pair.profile_path, pair.version,
                                  tier='sensor_family_pair')

    def resolve_pair(self, source_id: str, target_model_id: str, *,
                     strategy_id: str | None = None) -> ConversionPairSpec:
        if strategy_id is not None and strategy_id not in self.mappers:
            raise ValueError(f'Unknown mapping strategy {strategy_id!r}')

        direct = self.pairs.get((source_id, target_model_id))
        if direct is not None and strategy_id in (None, direct.strategy_id):
            return direct

        writer = self.targets.get(target_model_id)
        if writer is not None and writer.spec.sensor_family:
            inherited = self._family_pair(source_id, writer.spec, strategy_id)
            if inherited:
                return inherited

        source = self.sources.get(source_id)
        pcs = self.pcs_strategy_id
        if (source is not None and writer is not None and source.supports_pcs and
                pcs and pcs in self.mappers and strategy_id in (None, pcs) and self.mappers[pcs].supports_target(writer)):
            return ConversionPairSpec(f'{source_id}_to_{target_model_id}_pcs', source_id, target_model_id,
                                      pcs, version=PCS_VERSION, tier='pcs')

        if strategy_id:
            raise ValueError(f'No {strategy_id!r} conversion pair for {source_id} → {target_model_id}')
        raise ValueError(f'No conversion pair for {source_id} → {target_model_id}')

    def pairs_for_source(self, source_id):
        pairs = [p for p in self.pairs.values() if p.source_id == source_id]
        if source_id in self.sources:
            pairs.extend(self._implicit_pairs(source_id))
        return pairs

    def _implicit_pairs(self, source_id):
        for target in self.targets:
            if (source_id, target) not in self.pairs:
                try:
                    yield self.resolve_pair(source_id, target)
                except ValueError:
                    continue

    def list_sources(self):
        return list(self.sources.values())

    def list_targets(self):
        return list(self.targets.values())

    def list_explicit_pairs(self) -> list[ConversionPairSpec]:
        return list(self.pairs.values())

    def list_pairs(self) -> list[ConversionPairSpec]:
        pairs = self.list_explicit_pairs()
        for source_id in self.sources:
            pairs.extend(self._implicit_pairs(source_id))
        return pairs

    def default_target_model(self):
        if not self.targets:
            raise ValueError('No target cameras registered')
        return next(iter(self.targets))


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
        if fields.get('family_targets') is not None:
            if not isinstance(fields['family_targets'], list):
                raise ValueError(f'{path}: family_targets must be a list')
            fields['family_targets'] = tuple(fields['family_targets'])
        fields.pop('template_dir', None)
        registry.register_pair(ConversionPairSpec(**fields))
    return registry
