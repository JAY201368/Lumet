"""Route photo inspection, preview and export between independent RAW layers."""
from copy import deepcopy
from dataclasses import replace
from functools import lru_cache
import os
from pathlib import Path
from threading import RLock

import raw_converter
from rawpy import LibRawError
from raw_converter import ConversionOptions
from raw_developer import Developer, PreviewEngine, RenderOptions, default_model_registry
from raw_developer.backend import _validate_options

JPEG_STAGES = {'读取 NEF 与拍摄信息': .05, '读取 RAW 与拍摄信息': .05, '映射颜色与生成目标 RAW': .18,
               '编码 RW2': .35, '验证 RAW 并更新照片预览': .50, '读取 RAW 与格调': .58, '解包 RAW': .65,
               '显影、格调与 LUT': .80, '保存 JPG': .94, '完成': .99}


def _file_key(path):
    path = Path(path).expanduser().resolve(strict=True)
    stat = path.stat()
    return path, stat.st_size, stat.st_mtime_ns


class PhotoWorkflow:
    def __init__(self, bundle=None, *, converter_registry=None, developer_registry=None, developer_factory=Developer,
                 preview_engine=None, home=None, max_full_cache=16, max_thumb_cache=256):
        self.home = Path(home or raw_converter.HOME)
        self.converter_registry = converter_registry or raw_converter.default_registry(self.home)
        self.developer_registry = developer_registry or (preview_engine.registry if preview_engine else default_model_registry())
        self.developer_factory = developer_factory
        self.preview = preview_engine or PreviewEngine(bundle, registry=self.developer_registry,
                                                       max_full_cache=max_full_cache, max_thumb_cache=max_thumb_cache)
        self._lock = RLock()
        self._probe = lru_cache(maxsize=1024)(self._inspect_source)
        self._full = lru_cache(maxsize=max_full_cache)(self._preview_source)
        self._thumb = lru_cache(maxsize=max_thumb_cache)(self._preview_source)

    def supported_extensions(self):
        return tuple(sorted({'.rw2', *self.converter_registry.supported_extensions()}))

    def classify_path(self, path):
        ext = Path(path).suffix.lower()
        if ext == '.rw2':
            return 'native_lumix'
        return 'convertible' if ext in self.converter_registry.supported_extensions() else 'unsupported'

    def requires_conversion(self, path):
        return self.classify_path(path) == 'convertible'

    def default_target_model(self):
        models = self.converter_registry.list_targets()
        preferred = self.converter_registry.default_target_model()
        if any(t.spec.model_id == preferred for t in models):
            return preferred
        return models[0].spec.model_id if models else self.developer_registry.default_model_id()

    def set_bundle(self, bundle):
        self.preview.set_bundle(bundle)

    def bundle_status(self, camera_model=None):
        return self.preview.bundle_status(camera_model)

    def capabilities(self):
        reg = self.converter_registry
        return dict(supported_extensions=list(self.supported_extensions()), default_target_model=self.default_target_model(),
                    source_cameras=[dict(source_id=s.source_id, brand=s.brand, display_name=s.display_name,
                                         extensions=list(s.extensions)) for s in reg.list_sources()],
                    target_models=[dict(model_id=t.spec.model_id, short_name=t.spec.short_name, display_name=t.spec.display_name,
                                        coded_size=list(t.spec.coded_size), active_max_size=list(t.spec.active_max_size))
                                   for t in reg.list_targets()],
                    conversion_pairs=[dict(pair_id=p.pair_id, source_id=p.source_id, target_model_id=p.target_model_id,
                                           strategy_id=p.strategy_id, tier=p.tier, modes=[dict(id=m.id, label=m.label)
                                           for m in reg.mappers[p.strategy_id].supported_modes]) for p in reg.list_pairs()],
                    developer_models={p.model_id: dict(self.bundle_status(p.model_id), wb_calibration=p.wb_calibration_data())
                                      for p in self.developer_registry.list_models()})

    def _inspect_source(self, key, source_camera=None):
        args = dict(registry=self.converter_registry, home=self.home)
        if source_camera is None:
            adapter, _, summary = raw_converter.probe_source(key[0], **args)
        else:
            adapter, _, summary = raw_converter.probe_source_as(key[0], source_camera, **args)
        return dict(summary.as_dict(), source_camera=adapter.source_id)

    def inspect_photo_meta(self, source, *, source_camera=None, target_model=None):
        kind = self.classify_path(source)
        if kind == 'native_lumix':
            try:
                meta = self.preview.inspect_rw2_meta(source)
            except (KeyError, TypeError, IndexError) as exc:
                raise ValueError('RW2 拍摄信息损坏或缺失') from exc
            if not self.developer_registry.has(meta['camera_model']):
                raise ValueError(f'不支持的松下机身：{meta["camera_model"]}')
            return dict(meta, source_camera=None, requires_conversion=False)
        if kind == 'unsupported':
            raise ValueError('Unsupported RAW extension')
        with self._lock:
            return dict(self._probe(_file_key(source), source_camera), requires_conversion=True,
                        camera_model=target_model or self.default_target_model())

    def _preview_source(self, key, source_camera, target, profile, size):
        options = ConversionOptions(source_camera=source_camera, target_model=target, mode=profile)
        try:
            frame = raw_converter.convert_to_frame(key[0], options, region='active_crop',
                                                   registry=self.converter_registry, home=self.home)
        except LibRawError as exc:
            raise ValueError(f'Cannot decode RAW file {key[0].name}: {exc}') from exc
        meta, data = self.preview.preview_from_frame(frame, size=size)
        audit = frame.provenance or {}
        return dict(meta, profile=profile, requires_conversion=True, target_model=target,
                    source_camera=audit.get('source_camera'), source_camera_overridden=audit.get('source_camera_overridden'),
                    pair_tier=audit.get('pair_tier'),
                    strategy=audit.get('strategy'), calibration_quality=audit.get('calibration_quality', audit.get('calibration_tier')),
                    source_pcs_origin=audit.get('source_pcs_origin'), target_pcs_origin=audit.get('target_pcs_origin')), data

    def preview_base(self, source, *, source_camera=None, target_model=None, profile='auto', size='full'):
        if size not in ('full', 'thumb'):
            raise ValueError('Unknown preview size')
        kind = self.classify_path(source)
        if kind == 'native_lumix':
            meta, data = self.preview.preview_rw2(source, size=size)
            return dict(meta, profile='auto', source_camera=None, requires_conversion=False), data
        if kind == 'unsupported':
            raise ValueError('Unsupported RAW extension')
        target = target_model or self.default_target_model()
        self._validate_conversion(source, target, profile, source_camera)
        with self._lock:
            cache = self._full if size == 'full' else self._thumb
            meta, data = cache(_file_key(source), source_camera, target, profile, size)
            return deepcopy(meta), data

    def style_pack(self, style_id, *, camera_model=None, iso=800, source_style=1):
        return self.preview.style_pack(style_id, camera_model=camera_model, iso=iso, source_style=source_style)

    def _validate_conversion(self, source, target, profile, source_camera=None):
        reg = self.converter_registry
        reg.get_target(target)
        if source_camera is not None:
            reg.get_source(source_camera)
            pairs = [reg.get_pair(source_camera, target)]
        else:
            sources = reg.sources_for_extension(Path(source).suffix)
            pairs = [p for s in sources for p in reg.pairs_for_source(s.source_id) if p.target_model_id == target]
        if not pairs:
            raise ValueError(f'No conversion pair for {Path(source).suffix} → {target}')
        if not any(m.id == profile for p in pairs for m in reg.mappers[p.strategy_id].supported_modes):
            raise ValueError(f'Unknown conversion profile: {profile}')

    def process_file(self, source, output_directory, options=None, *, source_camera=None, target_model=None, profile='auto',
                     progress=None, output_mode='rw2_and_jpg', collision='error'):
        source = Path(source).expanduser().resolve()
        directory = Path(output_directory).expanduser().absolute()
        if not directory.is_dir():
            raise ValueError('Choose an existing output directory')
        if output_mode not in ('jpg_only', 'rw2_and_jpg', 'rw2_only'):
            raise ValueError('Unknown output mode')
        if collision not in ('error', 'rename'):
            raise ValueError('Unknown collision policy')
        kind = self.classify_path(source)
        target = target_model or self.default_target_model()
        if kind == 'unsupported':
            raise ValueError('Unsupported RAW extension')
        if kind == 'convertible':
            self._validate_conversion(source, target, profile, source_camera)
        else:
            if target_model:
                self.developer_registry.get(target_model)
            if profile != 'auto' and not any(m.id == profile for mapper in self.converter_registry.mappers.values()
                                             for m in mapper.supported_modes):
                raise ValueError(f'Unknown conversion profile: {profile}')
        options = options or RenderOptions()
        destination = directory / (source.stem + '.jpg')
        if output_mode != 'rw2_only':
            camera = self.developer_registry.get(target) if kind == 'convertible' else None
            _validate_options(options, profile=camera, registry=self.developer_registry)
            if collision == 'error' and os.path.lexists(destination):
                raise FileExistsError(destination)
            developer = self.developer_factory(bundle=self.preview.bundle, registry=self.developer_registry)
        if not source.is_file():
            raise FileNotFoundError(source)
        notify = progress or (lambda _: None)
        if kind == 'native_lumix':
            if output_mode == 'rw2_only':
                return dict(source=str(source), output=str(source), rw2_output=str(source), jpg_output=None,
                            output_mode=output_mode, skipped=True, warnings=['输入已是 RW2 文件，无需重复转换。'])
            result = developer.develop_rw2(source, destination, options, collision=collision, progress=notify)
            return dict(result, output_mode=output_mode, jpg_output=result['output'],
                        rw2_output=str(source) if output_mode == 'rw2_and_jpg' else None)

        conv_opts = ConversionOptions(source_camera=source_camera, target_model=target, mode=profile)
        def convert_notify(stage):
            if stage != '完成' or output_mode == 'rw2_only':
                notify(stage)
        args = dict(registry=self.converter_registry, status=convert_notify, home=self.home)
        audit = dict(output_mode=output_mode, target_model=target)
        if source.suffix.lower() == '.nef':
            audit['nef_source'] = str(source)
        if output_mode == 'jpg_only':
            frame = raw_converter.convert_to_frame(source, conv_opts, region='full_shell', **args)
            result = developer.develop_frame(frame, destination, options, collision=collision, progress=notify)
            return dict(result, **audit, jpg_output=result['output'], rw2_output=None,
                        warnings=list(frame.warnings), conversion=frame.provenance)

        rw2, conversion = raw_converter.convert_to_rw2(source, directory, conv_opts, **args)
        audit.update(rw2_output=str(rw2), conversion=conversion, warnings=list(conversion.get('warnings', [])))
        if output_mode == 'rw2_only':
            return dict(audit, source=str(source), output=str(rw2), jpg_output=None)
        result = developer.develop_rw2(rw2, destination, replace(options, lens_correction=False),
                                       collision=collision, progress=notify)
        return dict(result, **audit, jpg_output=result['output'])


def main(argv=None):
    import argparse
    import json
    import sys
    from raw_developer.__main__ import add_render_arguments, render_options

    parser = argparse.ArgumentParser(description='RAW → Lumix RW2 / JPG')
    add_render_arguments(parser)
    parser.add_argument('--target')
    parser.add_argument('--profile', default='auto')
    parser.add_argument('--output-mode', choices=('jpg_only', 'rw2_and_jpg', 'rw2_only'), default='rw2_and_jpg')
    args = parser.parse_args(argv)
    try:
        result = PhotoWorkflow(args.bundle).process_file(
            args.source, args.output, render_options(parser, args), target_model=args.target, profile=args.profile,
            output_mode=args.output_mode, collision=args.collision, progress=lambda msg: print(msg, file=sys.stderr))
    except (ValueError, OSError, RuntimeError, LibRawError) as exc:
        parser.exit(1, f'{exc}\n')
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
