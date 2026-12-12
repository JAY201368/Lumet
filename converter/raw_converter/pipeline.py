"""Orchestrate camera adapters, calibrated pairs and target writers."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
import hashlib
import json
import os
from pathlib import Path
import shutil
import tempfile
import time

import numpy as np
from PIL import Image
import rawpy

from lumix_raw_contract import (CONVERSION_SIDECAR_SCHEMA, LensCalibrationData, LumixRawFrame,
                                LumixRawMetadata, PhotoExifSummary, SensorCrop, valid_sampling_maxima)
from .assets_loader import HOME
from .models import (CONVERTER_NAME, VERSION, ConversionOptions, ConversionPairSpec, CropGeometry,
                     MappingPlan, SourceRawInfo)
from .registry import default_registry
from .sources.base import SourceCameraAdapter
from .targets.base import TargetLumixWriter
from .targets.templates import TemplateContext
from .mappers.base import ColorMapperStrategy


def sha(path) -> str:
    with Path(path).open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def _source_path(source, registry):
    source = Path(source).expanduser().resolve()
    if not source.is_file() or not registry.sources_for_extension(source.suffix):
        extensions = ', '.join(ext.upper() for ext in registry.supported_extensions())
        raise ValueError(f'请选择存在的 {extensions} 文件')
    return source


def probe_source(source, *, registry=None, home=None) -> tuple[SourceCameraAdapter, dict, PhotoExifSummary]:
    home = Path(home or HOME)
    registry = registry or default_registry(home)
    source = _source_path(source, registry)
    # Cameras sharing an extension may use different metadata readers.
    model_error = read_error = None
    for reader in registry.sources_for_extension(source.suffix):
        try:
            exif = reader.read_metadata(source, home=home)
        except ValueError as exc:
            read_error = exc
            continue
        try:
            adapter = registry.match_source(source, exif)
        except ValueError as exc:
            if exif.get('Model') or model_error is None:
                model_error = exc
            continue
        if adapter is not reader:
            exif = adapter.read_metadata(source, home=home)
            adapter = registry.match_source(source, exif)
        return adapter, exif, adapter.format_exif_summary(exif, source)
    raise model_error or read_error


def probe_source_as(source, source_id, *, registry=None, home=None) -> tuple[SourceCameraAdapter, dict, PhotoExifSummary]:
    home = Path(home or HOME)
    registry = registry or default_registry(home)
    source = _source_path(source, registry)
    adapter = registry.get_source(source_id)
    exif = adapter.read_metadata(source, home=home)
    return adapter, exif, adapter.format_exif_summary(exif, source)


@dataclass
class _Conversion:
    source: Path
    source_hash: str
    adapter: SourceCameraAdapter
    exif: dict
    summary: PhotoExifSummary
    writer: TargetLumixWriter
    pair: ConversionPairSpec
    mapper: ColorMapperStrategy
    mosaic: np.ndarray
    info: SourceRawInfo
    geometry: CropGeometry
    plan: MappingPlan
    template_id: str
    options: ConversionOptions

    def audit(self, options, mapped):
        crop = self.geometry.output_crop
        return dict(self.plan.audit_fields, schema=CONVERSION_SIDECAR_SCHEMA, converter=CONVERTER_NAME,
                    version=VERSION, source=str(self.source), source_sha256=self.source_hash,
                    source_camera=self.adapter.source_id, target_model=self.writer.spec.model_id,
                    source_camera_overridden=options.source_camera is not None and not self.adapter.matches_metadata(self.exif),
                    pair_id=self.pair.pair_id, pair_tier=self.pair.tier, strategy=self.pair.strategy_id,
                    source_metadata=self.exif,
                    profile_mode=options.mode, ctemp_position=self.plan.ctemp_position,
                    template_id=self.template_id, lens_policy=options.lens_policy,
                    source_wb=self.info.camera_whitebalance, target_wb_levels=self.plan.target_wb_levels.tolist(),
                    **self.geometry.to_report_dict(), output_image_size=[crop.width, crop.height],
                    raw_shape=list(mapped.mosaic.shape), warnings=list(self.plan.warnings),
                    negative_signal_fraction=mapped.negative_fraction, over_range_signal_fraction=mapped.over_range_fraction)

    def check_source(self):
        if sha(self.source) != self.source_hash:
            raise RuntimeError('转换过程中源文件发生变化，已停止保存')


def _select_mapping(registry, adapter, options):
    pair = registry.resolve_pair(adapter.source_id, options.target_model, strategy_id=options.strategy)
    mapper = registry.mappers[pair.strategy_id]
    if options.mode not in [m.id for m in registry.modes_for_pair(pair)]:
        raise ValueError('无效的转换选项')
    return pair, mapper


def _prepare(source, options, registry, home, status, output_dir=None, probe=None):
    registry = registry or default_registry(home)
    source = _source_path(source, registry)
    if options.target_model is None:
        options = replace(options, target_model=registry.default_target_model())
    writer = registry.get_target(options.target_model)
    if options.lens_policy not in ('neutral', 'template'):
        raise ValueError('无效的转换选项')
    candidates = registry.sources_for_extension(source.suffix)
    if options.source_camera is not None:
        candidates = [registry.get_source(options.source_camera)]
    selection = _select_mapping(registry, candidates[0], options) if len(candidates) == 1 else None
    status('读取 NEF 与拍摄信息' if source.suffix.lower() == '.nef' else '读取 RAW 与拍摄信息')
    source_hash = sha(source)
    if output_dir is not None:
        _check_directory(output_dir)
    with ThreadPoolExecutor(max_workers=1) as pool:
        if probe is not None:
            job = None
        elif options.source_camera is None:
            job = pool.submit(probe_source, source, registry=registry, home=home)
        else:
            job = pool.submit(probe_source_as, source, options.source_camera, registry=registry, home=home)
        with rawpy.imread(str(source)) as raw:
            # Materialize while the metadata reader is running and LibRaw owns the buffer.
            mosaic = raw.raw_image_visible.copy()
            adapter, exif, summary = probe if job is None else job.result()
            info = adapter.read_raw_info(raw)
            geometry = adapter.compute_crop_geometry(raw.sizes, mosaic.shape, writer.spec)
    pair, mapper = selection or _select_mapping(registry, adapter, options)
    status('映射颜色与生成目标 RAW')
    plan = mapper.resolve_plan(exif, info, pair, writer, options.mode)
    template_id = writer.select_template(TemplateContext(
        iso=exif['ISO'], ctemp_position=plan.ctemp_position, warm_light_weight=plan.warm_light_weight,
        preferred_template_id=plan.preferred_template_id))
    return _Conversion(source, source_hash, adapter, exif, summary, writer, pair, mapper, mosaic, info, geometry, plan,
                       template_id, options)


def _check_mapping(mapped, geometry, target, region):
    crop = geometry.output_crop
    size = target.coded_size
    if region == 'active_crop':
        size = crop.width, crop.height
        crop = SensorCrop(0, 0, *size)
    if mapped.mosaic.dtype != np.uint16 or mapped.mosaic.shape != size[::-1] or mapped.crop != crop:
        raise ValueError('Mapper returned incompatible mosaic dimensions, crop or sample type')


def convert_to_frame(source, options=None, *, region='full_shell', registry=None, status=lambda s: None,
                     home=None, probe=None) -> LumixRawFrame:
    if region not in ('full_shell', 'active_crop'):
        raise ValueError(f'Unknown mapping region {region!r}')
    options, home = options or ConversionOptions(), Path(home or HOME)
    c = _prepare(source, options, registry, home, status, probe=probe)
    target, plan = c.writer.spec, c.plan
    tags = c.writer.read_render_tags(c.template_id)
    if not valid_sampling_maxima(tags.maxima, target.raw_max):
        raise ValueError(f'{target.model_id} 模板与写入器的 RAW 采样上限不一致')
    with tempfile.TemporaryDirectory() as directory:
        mapped = c.mapper.map_mosaic(c.mosaic, c.info, c.geometry, target, plan, region=region,
                                     work_dir=Path(directory), home=home)
    _check_mapping(mapped, c.geometry, target, region)
    neutral = options.lens_policy == 'neutral'
    height, width = mapped.mosaic.shape
    metadata = LumixRawMetadata(camera_model=target.model_id, width=width, height=height,
                                bayer_pattern=target.bayer_pattern, black_level=target.pedestal,
                                maxima=tags.maxima, crop=mapped.crop, iso=max(target.min_processing_iso, c.exif['ISO']),
                                source_style=target.default_source_style, wb_levels=tuple(map(int, plan.target_wb_levels)),
                                digital_gains=tags.digital_gains, wb_info=tags.wb_info, ctemp_tag=plan.ctemp_position,
                                orientation=c.exif['Orientation'], lens=LensCalibrationData(
                                    correction_allowed=not neutral, policy_reason='converted-'+options.lens_policy),
                                exif=c.summary, source_path=c.source, source_sha256=c.source_hash)
    c.check_source()
    audit = dict(c.audit(options, mapped), direct_bypass=True)
    status('完成')
    return LumixRawFrame(metadata, mapped.mosaic, plan.warnings, audit)


def publish(tmp, output_dir, stem, report, short_name):
    output_hash = sha(tmp)
    for i in range(1, 100000):
        suffix = '' if i == 1 else f'_{i}'
        out = output_dir/f'{stem}_{short_name}{suffix}.RW2'
        sidecar = out.with_suffix('.json')
        if os.path.lexists(sidecar):
            continue
        try:
            os.link(tmp, out)
        except FileExistsError:
            continue
        except OSError as exc:
            raise ValueError('无法安全保存输出，请选择支持硬链接的本地磁盘文件夹（Windows 建议使用 NTFS）。') from exc
        try:
            report.update(output=str(out), output_sha256=output_hash)
            with tempfile.TemporaryDirectory(dir=output_dir, prefix='.lumet-audit-') as directory:
                draft = Path(directory)/'audit.json'
                draft.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
                os.link(draft, sidecar)
        except FileExistsError:
            out.unlink()
            continue
        except BaseException:
            out.unlink()
            raise
        return out
    raise ValueError('同名文件过多，请选择新的输出文件夹')


def _check_directory(output_dir):
    output_dir.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(output_dir).free < 400*1024**2:
        raise ValueError('输出磁盘剩余空间不足 400 MB')


def prepare_rw2(source, output_dir, options, *, registry, home, probe=None):
    return _prepare(source, options, registry, home, lambda stage: None, Path(output_dir), probe)


def convert_to_rw2(source, output_dir, options=None, *, registry=None, status=lambda s: None,
                   home=None, probe=None, on_verified=None, prepared=None) -> tuple[Path, dict]:
    start = time.monotonic()
    options, home = options or ConversionOptions(), Path(home or HOME)
    outdir = Path(output_dir).expanduser().resolve()
    if prepared is None:
        c = _prepare(source, options, registry, home, status, output_dir=outdir, probe=probe)
    else:
        c = prepared
        if options.target_model is None:
            options = replace(options, target_model=(registry or default_registry(home)).default_target_model())
        _check_directory(outdir)
        if c.source != Path(source).resolve() or c.options != options:
            raise ValueError('Prepared conversion does not match the source or target')
        c.check_source()
        status('映射颜色与生成目标 RAW')
    writer, plan, crop = c.writer, c.plan, c.geometry.output_crop
    wb = plan.target_wb_levels
    with tempfile.TemporaryDirectory(prefix='.lumet-', dir=outdir) as directory:
        work_dir = Path(directory)
        shell = writer.load_template(c.template_id)
        prefix, app = shell.prefix, shell.exif_app
        writer.prepare_metadata(prefix, app, c.exif, wb, options.lens_policy, crop, plan.ctemp_position,
                                default_lens_name=c.adapter.default_lens_name)
        status('编码 RW2')
        mapped, stripes = c.mapper.map_and_encode_rw2(c.mosaic, c.info, c.geometry, writer.spec, plan,
                                                      writer.codec_parameters(prefix), work_dir=work_dir, home=home)
        _check_mapping(mapped, c.geometry, writer.spec, 'full_shell')
        status('验证 RAW 并更新照片预览')
        image = writer.browsing_preview(mapped.mosaic, crop, wb) if options.include_previews else Image.new('RGB', (16, 16))
        tmp = work_dir/'converted.RW2'
        tmp.write_bytes(writer.assemble_rw2(prefix, app, image, stripes))
        pattern = writer.verify_rw2(tmp, mapped.mosaic, crop, wb)
        c.check_source()
        report = c.audit(options, mapped)
        report.update(decoded_samples=int(mapped.mosaic.size), raw_roundtrip_mismatch_count=0, crop_roundtrip_verified=True,
                      preview='White-balanced sRGB from active converted mosaic' if options.include_previews
                      else '16x16 placeholder for intermediate RW2',
                      rendering_metadata=f'Built-in {writer.spec.display_name} compatibility shell; source exposure/date/orientation and inferred WB. Panasonic model identity required for decoder compatibility.',
                      elapsed_seconds=round(time.monotonic()-start, 2))
        out = publish(tmp, outdir, c.source.stem, report, writer.spec.short_name)
    if on_verified and pattern == writer.spec.bayer_pattern:
        on_verified(mapped.mosaic, crop, pattern)
    status('完成')
    return out, report


def collect_sources(paths, *, registry=None) -> list[Path]:
    extensions = (registry or default_registry()).supported_extensions()
    items = {}
    for value in paths:
        p = Path(value).expanduser().resolve()
        for f in sorted(p.rglob('*')) if p.is_dir() else [p]:
            if f.is_file() and f.suffix.lower() in extensions:
                items[f.resolve()] = None
    return list(items)
