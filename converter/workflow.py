"""Route photo inspection, preview and export between independent RAW layers."""
from dataclasses import replace
import json
import os
from pathlib import Path
from subprocess import TimeoutExpired

from platform_support import run_tool
from raw_developer import rw2_reader
from raw_developer.working_set import WorkingSet
from lumix_raw_contract import LumixRawFrame, LumixRawMetadata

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
    return path, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns, stat.st_ino


class PhotoWorkflow:
    def __init__(self, bundle=None, *, converter_registry=None, developer_registry=None, developer_factory=Developer,
                 preview_engine=None, home=None, max_full_cache=16, max_thumb_cache=256):
        self.home = Path(home or raw_converter.HOME)
        self.converter_registry = converter_registry or raw_converter.default_registry(self.home)
        self.developer_registry = developer_registry or (preview_engine.registry if preview_engine else default_model_registry())
        self.developer_factory = developer_factory
        self.preview = preview_engine or PreviewEngine(bundle, registry=self.developer_registry,
                                                       max_full_cache=max_full_cache, max_thumb_cache=max_thumb_cache)
        self._probes = WorkingSet(2048)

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
        return self.converter_registry.default_target_model() if models else self.developer_registry.default_model_id()

    def set_bundle(self, bundle):
        self.preview.set_bundle(bundle)

    def bundle_status(self, camera_model=None):
        if camera_model is None:
            camera_model = self.default_target_model()
            if not self.developer_registry.has(camera_model):
                spec = self.converter_registry.get_target(camera_model).spec
                return dict(model_id=camera_model, display_name=spec.display_name, available=False, styles=[],
                            style_groups={}, framework_valid=False, missing_reason=f'{camera_model} 尚未注册显影配置')
        return self.preview.bundle_status(camera_model)

    def _target_support(self, target):
        """Check the producer/consumer contract without opening the user's RAW."""
        spec = self.converter_registry.get_target(target).spec
        reason = None
        modes = ['rw2_only']
        if not self.developer_registry.has(target):
            reason = f'{target} 尚未注册显影配置'
        else:
            camera = self.developer_registry.get(target)
            if spec.raw_max != camera.pixel_max or spec.bayer_pattern != camera.bayer_pattern:
                reason = f'{target} 的写入器与显影配置的 RAW 采样上限或 Bayer 排列不一致'
            elif spec.wb_unit != camera.wb_unit:
                reason = f'{target} 的写入器与显影配置的白平衡单位不一致'
            else:
                modes.append('jpg_only')
                if camera.rw2_layout is not None:
                    modes.append('rw2_and_jpg')
                else:
                    reason = f'{target} 缺少原生 RW2 回读布局'
        return dict(can_preview='jpg_only' in modes, output_modes=modes, limitation=reason)

    def require_target(self, target, output_mode):
        support = self._target_support(target)
        if output_mode not in support['output_modes']:
            raise ValueError(support['limitation'])

    def capabilities(self):
        reg = self.converter_registry
        return dict(supported_extensions=list(self.supported_extensions()), default_target_model=self.default_target_model(),
                    source_cameras=[dict(source_id=s.source_id, brand=s.brand, display_name=s.display_name,
                                         extensions=list(s.extensions)) for s in reg.list_sources()],
                    target_models=[dict(model_id=t.spec.model_id, short_name=t.spec.short_name, display_name=t.spec.display_name,
                                        coded_size=list(t.spec.coded_size), active_max_size=list(t.spec.active_max_size),
                                        **self._target_support(t.spec.model_id))
                                   for t in reg.list_targets()],
                    conversion_pairs=[dict(pair_id=p.pair_id, source_id=p.source_id, target_model_id=p.target_model_id,
                                           strategy_id=p.strategy_id, tier=p.tier, modes=[dict(id=m.id, label=m.label)
                                           for m in reg.modes_for_pair(p)]) for p in reg.list_pairs()],
                    developer_models={p.model_id: dict(self.bundle_status(p.model_id), wb_calibration=p.wb_calibration_data())
                                      for p in self.developer_registry.list_models()})

    def _probe(self, key, camera):
        def read():
            args = dict(registry=self.converter_registry, home=self.home)
            if camera is None:
                return raw_converter.probe_source(key[0], **args)
            return raw_converter.probe_source_as(key[0], camera, **args)
        result = self._probes.load((key, camera), read)
        if camera is None:
            self._probes.put((key, result[0].source_id), result)
        return result

    def prime_metadata(self, paths):
        """One ExifTool invocation per reader. Fall back per file on partial/invalid output."""
        groups = {}
        for path in paths:
            try:
                if self.classify_path(path) == 'native_lumix':
                    key = self.preview._rw2_key(path)
                    if self.preview.metadata.get(key) is not None:
                        continue
                    reader = rw2_reader
                else:
                    adapters = self.converter_registry.sources_for_extension(path.suffix)
                    if len(adapters) != 1 or not hasattr(adapters[0], 'metadata_command'):
                        continue
                    reader = adapters[0]
                    key = _file_key(path)
                    if self._probes.get((key, None)) is not None:
                        continue
                groups.setdefault(reader, {})[str(path)] = key
            except OSError:
                continue
        for reader, keys in groups.items():
            if len(keys) < 2:
                continue
            try:
                command = (rw2_reader.metadata_command(self.home, registry=self.developer_registry)
                           if reader is rw2_reader else reader.metadata_command(self.home))
                run = run_tool([*command, *keys], capture_output=True, timeout=45)
                rows = json.loads(run.stdout)
            except (OSError, ValueError, TimeoutExpired):
                continue
            if not isinstance(rows, list):
                continue
            for fields in rows:
                if not isinstance(fields, dict) or not isinstance(fields.get('SourceFile'), str):
                    continue
                key = keys.get(os.path.normpath(fields['SourceFile']))
                if key is None or 'Error' in fields:
                    continue
                try:
                    if reader is rw2_reader:
                        info = rw2_reader.read_rw2_metadata(key[0], registry=self.developer_registry, fields=fields)
                        self.preview.metadata.put(key, info)
                    else:
                        exif = reader.normalize_metadata(fields)
                        adapter = self.converter_registry.match_source(key[0], exif)
                        summary = adapter.format_exif_summary(exif, key[0])
                        self._probes.put((key, None), (adapter, exif, summary))
                except (ValueError, KeyError, TypeError, IndexError, OSError):
                    continue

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
        adapter, _, summary = self._probe(_file_key(source), source_camera)
        return dict(summary.as_dict(), source_camera=adapter.source_id, requires_conversion=True,
                    camera_model=target_model or self.default_target_model())

    def _route(self, source, source_camera, target_model, profile):
        kind = self.classify_path(source)
        if kind == 'native_lumix':
            return self.preview._rw2_key(source), None, None, 'auto'
        if kind == 'unsupported':
            raise ValueError('Unsupported RAW extension')
        target = target_model or self.default_target_model()
        self._validate_conversion(source, target, profile, source_camera)
        return _file_key(source), source_camera, target, profile

    def _frame(self, route, status=lambda stage: None):
        key, camera, target, profile = route
        def read():
            if target is None:
                status('解包 RAW')
                frame = self.preview.read_native(key)
            else:
                self.require_target(target, 'jpg_only')
                options = ConversionOptions(source_camera=camera, target_model=target, mode=profile)
                frame = raw_converter.convert_to_frame(key[0], options, region='full_shell',
                    registry=self.converter_registry, home=self.home, status=status, probe=self._probes.get((key, camera)))
            if route != self._route(key[0], camera, target, profile):
                raise RuntimeError('读取过程中原片或转换记录发生变化，请重试')
            return frame
        try:
            return self.preview.active_frame.get(route) or self.preview.frames.load(route, read)
        except LibRawError as exc:
            raise ValueError(f'Cannot decode RAW file {key[0].name}: {exc}') from exc

    def preview_base(self, source, *, source_camera=None, target_model=None, profile='auto', size='full',
                     background=False):
        route = self._route(source, source_camera, target_model, profile)
        meta, data = self.preview.fast_preview(route, size, lambda: self._frame(route), background=background)
        if size == 'full' and not background:
            frame = self.preview.frames.get(route)
            if frame is not None:
                self.preview.active_frame.put(route, frame)
        meta.update(profile=route[3], requires_conversion=route[2] is not None, target_model=route[2] or meta['camera_model'])
        return meta, data

    def refine_preview(self, source, recipe, options, rect, edge, finished, cancelled):
        route = self._route(source, recipe['source_camera'], recipe['target_model'], recipe['profile'])
        def load():
            return self.preview.active_frame.put(route, self._frame(route))
        return self.preview.refine(route, load, options, rect, edge, finished=finished, cancelled=cancelled)

    def prepare_export(self, source, directory, camera, target, profile, mode):
        """Read at most one job ahead. No encoding, publishing or progress notifications here."""
        if mode == 'rw2_only' and not self.requires_conversion(source):
            return
        route = self._route(source, camera, target, profile)
        if route[2] is not None:
            self.require_target(route[2], mode)
        if mode == 'jpg_only' or route[2] is None:
            self._frame(route)
        else:
            options = ConversionOptions(source_camera=camera, target_model=target, mode=profile)
            return raw_converter.prepare_rw2(source, directory, options, registry=self.converter_registry,
                                             home=self.home, probe=self._probes.get((route[0], camera)))

    def style_pack(self, style_id, *, camera_model=None, iso=800, source_style=None):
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
        if not any(m.id == profile for p in pairs for m in reg.modes_for_pair(p)):
            raise ValueError(f'Unknown conversion profile: {profile}')

    def process_file(self, source, output_directory, options=None, *, source_camera=None, target_model=None, profile='auto',
                     progress=None, output_mode='rw2_and_jpg', collision='error', prepared=None):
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
            self.require_target(target, output_mode)
        else:
            if target_model:
                self.developer_registry.get(target_model)
            if profile != 'auto' and not any(m.id == profile for mapper in self.converter_registry.mappers.values()
                                             for m in mapper.supported_modes):
                raise ValueError(f'Unknown conversion profile: {profile}')
        destination = directory / (source.stem + '.jpg')
        if output_mode != 'rw2_only':
            camera = self.developer_registry.get(target) if kind == 'convertible' else None
            if camera is not None:
                options = (options or RenderOptions()).for_camera(camera)
            if options is not None:
                _validate_options(options, profile=camera, registry=self.developer_registry)
            if collision == 'error' and os.path.lexists(destination):
                raise FileExistsError(destination)
            developer = self.developer_factory(bundle=self.preview.bundle, registry=self.developer_registry)
        if not source.is_file():
            raise FileNotFoundError(source)
        notify = progress or (lambda _: None)
        def develop(route, frame):
            settings = (options or RenderOptions()).for_camera(self.developer_registry.get(frame.metadata.camera_model))
            cached = self.preview.reusable_pixels(route, frame, settings) if type(developer) is Developer else {}
            return developer.develop_frame(frame, destination, settings, collision=collision, progress=notify, **cached)

        if kind == 'native_lumix':
            if output_mode == 'rw2_only':
                return dict(source=str(source), output=str(source), rw2_output=str(source), jpg_output=None,
                            output_mode=output_mode, skipped=True, warnings=['输入已是 RW2 文件，无需重复转换。'])
            route = self._route(source, None, None, 'auto')
            frame = self.preview.active_frame.get(route) or self.preview.frames.get(route)
            if frame is None:
                result = developer.develop_rw2(source, destination, options, collision=collision, progress=notify)
            else:
                result = develop(route, frame)
            return dict(result, output_mode=output_mode, jpg_output=result['output'],
                        rw2_output=str(source) if output_mode == 'rw2_and_jpg' else None)

        conv_opts = ConversionOptions(source_camera=source_camera, target_model=target_model, mode=profile)
        def convert_notify(stage):
            if stage != '完成' or output_mode == 'rw2_only':
                notify(stage)
        args = dict(registry=self.converter_registry, status=convert_notify, home=self.home)
        audit = dict(output_mode=output_mode, target_model=target)
        if source.suffix.lower() == '.nef':
            audit['nef_source'] = str(source)
        if output_mode == 'jpg_only':
            route = self._route(source, source_camera, target, profile)
            frame = self._frame(route, convert_notify)
            result = develop(route, frame)
            return dict(result, **audit, jpg_output=result['output'], rw2_output=None,
                        warnings=list(frame.warnings), conversion=frame.provenance)

        route = self._route(source, source_camera, target, profile)
        verified = []
        rw2, conversion = raw_converter.convert_to_rw2(source, directory, conv_opts, **args,
            probe=self._probes.get((route[0], source_camera)), prepared=prepared,
            on_verified=lambda *parts: verified.append(parts))
        audit.update(rw2_output=str(rw2), conversion=conversion, warnings=list(conversion.get('warnings', [])))
        if output_mode == 'rw2_only':
            return dict(audit, source=str(source), output=str(rw2), jpg_output=None)
        options = replace(options, lens_correction=False)
        if verified:
            # LibRaw just compared every sample and checked the crop. Bind that buffer to
            # the metadata and hash of the published file, including its sidecar policy.
            notify('读取 RAW 与格调')
            info = rw2_reader.read_rw2_metadata(rw2, registry=self.developer_registry)
            if info['camera_model'] != target:
                raise ValueError(f'RW2 回读机型与选定目标 {target} 不一致')
            if info['source_sha256'] != conversion['output_sha256']:
                raise RuntimeError('已导出的 RW2 发生变化，已停止保存 JPG')
            mosaic, crop, pattern = verified[0]
            meta = LumixRawMetadata(**info, width=mosaic.shape[1], height=mosaic.shape[0],
                                    crop=crop, bayer_pattern=pattern)
            result = developer.develop_frame(LumixRawFrame(meta, mosaic), destination, options,
                                             collision=collision, progress=notify)
        else:
            result = developer.develop_rw2(rw2, destination, options, collision=collision, progress=notify)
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
