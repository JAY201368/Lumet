"""Local independent RAW pipeline; manufacturer data are read, never executed.

S5M2 photo styles and low-ISO calibration are bundled with the developer.
Phone-image equivalence is not established for all styles/scenes; see README.
"""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from functools import lru_cache
from pathlib import Path
import hashlib
import json
import math
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import zlib

import numpy as np
import rawpy

from jpeg_export import export_jpeg
from platform_support import encoder_path, exiftool_command, run_tool
from rw2 import root as rw2_root
from .cube_lut import read_cube, metal_buffers
from .inspect_raw_metadata import inspect
from .reference_frontend import f32, front_end_params, pack_params
from .reference_raw_state import s5m2_style_policy, s5m2_wb_outputs, style_weight, PRELUT_ADDRESSES, s5m2_cnv2_brightness
from .reference_style import read_psl1
from .reference_tone import tone_curve
from .reference_cnv2 import pack_neutral_params
from .reference_detail import sharpness_factor
from .reference_nr_parameters import normal_raw_nr_buffers
from .reference_chroma import normal_raw_chroma_params
from .reference_lens import distortion_rate, aberration_rates, pack_lens
from .reference_wb import (DEFAULT_S5M2_AS_SHOT_WB, _bounded_number, s5m2_wb_calc,
                           validate_wb_controls)

HERE = Path(__file__).resolve().parent
DEFAULT_BUNDLE = HERE
PRELUT_FILE = 'low-iso-prelut.json'
_BINARY = 'Frameworks/TECHOR_FilterKit.framework/TECHOR_FilterKit'
_CALIBRATION_SOURCE_CHANGED = 'Low-ISO calibration source changed; re-audit its layout before rendering'
STYLES = {
    'standard': (1, '标准'), 'vivid': (2, '鲜艳'), 'natural': (3, '自然'),
    'monochrome': (4, '单色'), 'landscape': (5, '风景'), 'portrait': (6, '人像'),
    'l_monochrome': (8, 'L.单色'), '709like': (11, 'Like709'),
    'l_monochrome_d': (13, 'L.单色D'), 'flat': (14, '平坦'), 'vlog': (15, 'V-Log'),
    'cinelike_d2': (16, '电影风格D2'), 'cinelike_v2': (17, '电影风格V2'),
    'l_monochrome_s': (18, 'L.单色S'), 'l_classicneo': (19, 'L.经典Neo'),
    'leica_monochrome': (20, 'LEICA单色'),
}
FRAMEWORK_SHA = '73eacb857a1c722226a1e1ff8c7c6af5b6535e4e64d0e363a1a6236a081fadc6'


@dataclass(frozen=True)
class LUTLayer:
    path: Path
    strength: float = 1.0


@dataclass(frozen=True)
class RenderOptions:
    photo_style: str = 'standard'
    luts: tuple[LUTLayer, ...] = field(default_factory=tuple)
    sharpness: float = 50.0
    noise_reduction: float = 50.0
    lens_correction: bool = True
    jpeg_quality: int = 95
    exposure_ev: float = 0.0
    wb_temp: float = 0.0
    wb_tint: float = 0.0
    wb_kelvin: float | None = None
    wb_dbb: float | None = None


def adjustment_gains(exposure_ev: float = 0.0, wb_temp: float = 0.0,
                     wb_tint: float = 0.0, *, as_shot_wb=None, wb_info=None,
                     wb_kelvin=None, wb_dbb=None) -> tuple[float, float, float]:
    brightness = 2.0 ** _bounded_number('exposure_ev', exposure_ev, -3, 3)
    wb_temp, wb_tint, wb_kelvin, wb_dbb = validate_wb_controls(wb_temp, wb_tint, wb_kelvin, wb_dbb)
    if wb_temp == wb_tint == 0 and wb_kelvin is None and wb_dbb is None:
        return brightness, 1.0, 1.0
    state = s5m2_wb_calc(wb_info).evaluate(
        DEFAULT_S5M2_AS_SHOT_WB if as_shot_wb is None else as_shot_wb,
        wb_temp=wb_temp, wb_tint=wb_tint, wb_kelvin=wb_kelvin, wb_dbb=wb_dbb)
    return brightness, state['wb_r'], state['wb_b']


def _sha(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def _style_paths(bundle, style_id):
    directory = bundle / 'photoStyleLUT/S5M2'
    return [directory / f'lut_{style_id}{suffix}.bin' for suffix in ('', '_low', '_high')]


def _style_tables(paths):
    gamma, low, high = (read_psl1(path) for path in paths)
    if (gamma.kind, low.kind, high.kind) != (0, 1, 1):
        raise ValueError('Photo-style resources have incorrect roles')
    return gamma, low, high


def _calibrated_tone(binary, digest, iso_name, target_id):
    if digest != FRAMEWORK_SHA:
        raise ValueError('Low-ISO calibration source changed; re-audit its layout before rendering')
    with binary.open('rb') as stream:
        stream.seek(PRELUT_ADDRESSES[iso_name] + 196 * target_id)
        values = struct.unpack('<98H', stream.read(196))
    return tone_curve(values[:49], values[49:])


def _read_prelut_json(path):
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except ValueError as error:
        raise ValueError(_CALIBRATION_SOURCE_CHANGED) from error
    if (not isinstance(data, dict) or data.get('source_sha256') != FRAMEWORK_SHA
            or not isinstance(data.get('isos'), dict)):
        raise ValueError(_CALIBRATION_SOURCE_CHANGED)
    return data


def _prelut_entry(data, iso_name, target_id):
    try:
        entry = data['isos'][str(iso_name)][str(target_id)]
        x, y = entry['x'], entry['y']
    except (KeyError, TypeError) as error:
        raise ValueError(_CALIBRATION_SOURCE_CHANGED) from error
    if not all(isinstance(axis, list) and len(axis) == 49
               and all(type(value) is int and 0 <= value <= 65535 for value in axis)
               for axis in (x, y)):
        raise ValueError(_CALIBRATION_SOURCE_CHANGED)
    return x, y


def _calibrated_tone_from_bundle(bundle, iso_name, target_id, *, hash_fn=_sha):
    prelut = Path(bundle) / PRELUT_FILE
    if prelut.is_file():
        x, y = _prelut_entry(_read_prelut_json(prelut), iso_name, target_id)
        return tone_curve(x, y)
    binary = Path(bundle) / _BINARY
    return _calibrated_tone(binary, hash_fn(binary), iso_name, target_id)


def _bundle_tone_valid(bundle, *, hash_fn=_sha) -> bool:
    prelut = Path(bundle) / PRELUT_FILE
    try:
        if prelut.is_file():
            data = _read_prelut_json(prelut)
            for iso_name in PRELUT_ADDRESSES:
                for target_id, _ in STYLES.values():
                    _prelut_entry(data, iso_name, target_id)
            return True
        binary = Path(bundle) / _BINARY
        return binary.is_file() and hash_fn(binary) == FRAMEWORK_SHA
    except (OSError, ValueError, KeyError, TypeError):
        return False


def _effective_lens_options(source, source_hash, options):
    """Only a content-matching converter audit may override donor lens flags."""
    sidecar = source.with_suffix('.json')
    try:
        report = json.loads(sidecar.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return options, None
    if (isinstance(report, dict) and report.get('converter') == 'Zf2Lumix'
            and report.get('output_sha256') == source_hash
            and report.get('lens_policy') == 'neutral'):
        return replace(options, lens_correction=False), 'verified-neutral-conversion'
    return options, None


def _validate_options(options):
    adjustment_gains(options.exposure_ev, options.wb_temp, options.wb_tint,
                     wb_kelvin=options.wb_kelvin, wb_dbb=options.wb_dbb)
    if options.photo_style not in STYLES:
        raise ValueError('Unknown photo style: ' + str(options.photo_style))
    if len(options.luts) > 2:
        raise ValueError('At most two LUT layers are supported')
    for value in (options.sharpness, options.noise_reduction):
        if not math.isfinite(value) or not 0 <= value <= 100:
            raise ValueError('Detail controls must be within 0–100')
    for layer in options.luts:
        if not math.isfinite(layer.strength) or not 0 <= layer.strength <= 1:
            raise ValueError('Each LUT strength must be within 0–1')
    if isinstance(options.jpeg_quality, bool) or not isinstance(options.jpeg_quality, int) or not 1 <= options.jpeg_quality <= 100:
        raise ValueError('JPEG quality must be within 1–100')
    for layer in options.luts:
        read_cube(layer.path)


@lru_cache(maxsize=16)
def _template_render_tags(path):
    ifd = rw2_root(zlib.decompress(path.read_bytes()))
    digital_gains = tuple(int(ifd.get(i)) for i in (24, 25, 26))
    maxima = tuple(int(ifd.get(i)) for i in (14, 15, 16))
    wb_info = ifd.get(0x27) if 0x27 in ifd.tags else None
    return digital_gains, maxima, wb_info


def _publish_with_rename(destination, publish):
    for i in range(1, 100000):
        candidate = destination if i == 1 else destination.with_name(f'{destination.stem}_{i}{destination.suffix}')
        if os.path.lexists(candidate):
            continue
        try:
            return publish(candidate)
        except FileExistsError:
            continue
    raise FileExistsError('同名文件过多，请选择新的输出文件夹')


class Developer:
    """Synchronous backend API suitable for an APP's existing worker thread."""
    def __init__(self, bundle=None, *, cache=None):
        self.bundle = DEFAULT_BUNDLE if bundle is None or not str(bundle).strip() else Path(bundle).expanduser()
        self.cache = Path(cache) if cache else Path.home() / 'Library/Caches/Zf2Lumix/raw-developer'

    def styles(self):
        """Available named styles; absence is explicit, never a fallback filter."""
        return [dict(id=name, name=title) for name, (_, title) in STYLES.items()
                if all(path.is_file() for path in _style_paths(self.bundle, name))]

    def _runner(self):
        if sys.platform != 'darwin':
            raise RuntimeError('Independent RAW rendering currently requires macOS Metal')
        bundled = HERE / 'raw-developer-runner'
        if bundled.is_file():
            return bundled
        compiler = shutil.which('swiftc')
        if not compiler:
            raise RuntimeError('RAW renderer is not built; install the developer tools or build the bundled runner')
        source = HERE / 'runner.swift'
        destination = self.cache / ('runner-' + _sha(source)[:20])
        if destination.is_file():
            return destination
        self.cache.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix='compile-', dir=self.cache) as directory:
            temporary = Path(directory) / 'runner'
            run = subprocess.run([compiler, str(source), '-O', '-o', str(temporary)], capture_output=True, text=True)
            if run.returncode:
                raise RuntimeError('Cannot build RAW renderer: ' + run.stderr)
            os.replace(temporary, destination)
        return destination

    def render(self, source, destination, options=None, *, progress=None):
        """Develop one RW2, apply selected style and 0–2 LUTs, publish JPEG.

        Returns an audit dictionary. No source or existing output is modified.
        Progress receives short stage names; no GUI is accessed from here.
        """
        options = options or RenderOptions()
        source = Path(source).expanduser().resolve(strict=True)
        destination = Path(destination).expanduser().absolute()
        if source.suffix.lower() != '.rw2':
            raise ValueError('The developer accepts RW2; convert NEF with the existing converter first')
        _validate_options(options)
        if destination.suffix.lower() not in ('.jpg', '.jpeg') or not destination.parent.is_dir():
            raise ValueError('Choose a JPEG filename in an existing output directory')
        if os.path.lexists(destination):
            raise FileExistsError(destination)
        notify = progress or (lambda stage: None)
        notify('读取 RAW 与格调')
        metadata = inspect(source)
        options, lens_policy = _effective_lens_options(source, metadata['sha256'], options)
        tags = metadata['root_ifd']
        def tag(number, default=None):
            entry = next((v for k, v in tags.items() if k.startswith(f'0x{number:04x} ')), None)
            return default if entry is None else entry['value']
        if tag(0x110) != 'DC-S5M2':
            raise ValueError('This renderer currently requires S5M2-compatible RW2 metadata')
        home = Path(getattr(sys, '_MEIPASS', HERE.parent))
        read = run_tool(exiftool_command(home) + ['-config', '', '-j', '-n', '-PhotoStyle', str(source)], capture_output=True, timeout=45)
        if read.returncode:
            raise ValueError('Cannot read RAW photo-style metadata: ' + read.stderr)
        source_style = json.loads(read.stdout)[0].get('PhotoStyle')
        if not isinstance(source_style, int) or not 0 <= source_style <= 27:
            raise ValueError('Missing or unsupported source photo-style metadata')

        def read_input(root):
            notify('解包 RAW')
            with rawpy.imread(str(source)) as raw:
                if raw.raw_pattern is None or bytes(raw.color_desc[i] for i in raw.raw_pattern.flatten()) != b'RGGB':
                    raise ValueError('Only RGGB RAW mosaics are supported')
                height, width = raw.raw_image.shape
                crop = raw.sizes._asdict()
                np.maximum(raw.raw_image.astype(np.int32) - int(tag(29)), 0).astype('<u2').tofile(root / 'input')
            return width, height, crop

        with tempfile.TemporaryDirectory(prefix='zf2lumix-render-') as temporary:
            return self._render_pipeline(
                Path(temporary), source, destination, options, read_input, notify=notify,
                source_hash=metadata['sha256'], iso=int(tag(0x37)), source_style=source_style,
                wb_levels=tuple(tag(i) for i in (36, 37, 38)), digital_gains=tuple(tag(i) for i in (24, 25, 26)),
                wb_info=tag(0x27), ctemp=tag(0x11c), maxima=tuple(tag(i) for i in (14, 15, 16)),
                lens_policy=lens_policy, ca=tag(0x11b), distortion=tag(0x119), orientation=tag(0x112, 1))

    def _render_pipeline(self, root, source, destination, options, read_input, *, notify, source_hash,
                         iso, source_style, wb_levels, digital_gains, wb_info, ctemp, maxima,
                         lens_policy, orientation, ca=None, distortion=None, collision='error'):
        """Prepare Metal jobs and publish the JPEG from the supplied mosaic and metadata."""
        target_id = STYLES[options.photo_style][0]
        policy = s5m2_style_policy(iso, source_style, target_id)
        wr, wb, _, green_gain = s5m2_wb_outputs(iso, source_style, wb_levels, digital_gains)
        wb_state = s5m2_wb_calc(wb_info).evaluate(
            (wr, wb), wb_temp=options.wb_temp, wb_tint=options.wb_tint,
            wb_kelvin=options.wb_kelvin, wb_dbb=options.wb_dbb)
        _, weight = style_weight(ctemp_tag=ctemp, fallback_kelvin=wb_state['as_shot_kelvin'])
        paths = _style_paths(self.bundle, options.photo_style)
        gamma, low, high = _style_tables(paths)
        correction = np.asarray(low.values, dtype=np.float32) * np.float32(1 - weight) + np.asarray(high.values, dtype=np.float32) * np.float32(weight)
        tone = (0., 1.)
        if policy['valid_tone_correct']:
            tone = _calibrated_tone_from_bundle(self.bundle, policy['prelut_iso_name'], target_id)
        layers = [(read_cube(layer.path), layer.strength) for layer in options.luts]
        lut_audit = [dict(path=str(Path(layer.path).resolve()), strength=layer.strength, sha256=_sha(layer.path)) for layer in options.luts]
        user_brightness = 2.0 ** float(options.exposure_ev)
        wb_r, wb_b = wb_state['wb_r'], wb_state['wb_b']
        effective_brightness = s5m2_cnv2_brightness(user_brightness, green_gain)
        maximum = int(maxima[1])
        if maximum != 16383:
            raise ValueError('Only the audited 14-bit S5M2 RAW scale is currently supported')
        runner = self._runner()
        width, height, crop = read_input(root)
        if crop['crop_width'] <= 0 or crop['crop_height'] <= 0:
            raise ValueError('RAW has no valid output crop')

        def put(name, data):
            (root / name).write_bytes(data)
        def floats(name, values):
            np.asarray(values, dtype='<f4').tofile(root / name)
        put('size', struct.pack('<2I', width, height))
        put('front', pack_params(front_end_params(wr, wb, (0, 0, 0), maxima, policy['valid_tone_correct'])))
        put('demosaic', struct.pack('<3fI', 819., f32(math.log(819)), f32((f32(math.log(17199)) - f32(math.log(819))) / 4095), 0))
        put('color', pack_neutral_params(pixel_max=maximum, brightness=effective_brightness, wb_r=wb_r, wb_b=wb_b, style_enabled=True,
                                        tone_enabled=bool(policy['valid_tone_correct']), valid_ycc=True, vlog_clip=policy['vlog_clip']))
        floats('gamma', gamma.values)
        cube = correction.reshape(-1, 3)
        floats('style_cube', np.column_stack((cube, np.zeros(len(cube), dtype=np.float32))))
        floats('tone', tone)
        put('chroma', struct.pack('<3f4i', *normal_raw_chroma_params()))
        nr_buffers, nr_info = normal_raw_nr_buffers(iso, options.noise_reduction)
        for name, data in nr_buffers.items():
            put('nr_' + name, data)
        put('sharp', struct.pack('<2f', 4095., sharpness_factor(options.sharpness)))
        lut_params, first, second = metal_buffers(layers, input_max=4095, output_max=255)
        for name, data in (('lut_params', lut_params), ('lut_first', first), ('lut_second', second)):
            put(name, data)
        jobs = []
        previous = 'input'
        def job(name, kernel, buffers, channels=3, output_index=1):
            nonlocal previous
            jobs.append(dict(name=name, kernel='recovered' + kernel, buffers=buffers,
                             output=name, outputBufferIndex=output_index, outputBytes=width * height * channels * 2,
                             pixels=width * height, gridWidth=width, gridHeight=height))
            previous = name
        # FrontEnd uses a linear thread index; the other kernels use uint2.
        job('front_out', 'FrontEnd', [previous, '', 'front', 'size'], 1)
        jobs[-1].pop('gridWidth'); jobs[-1].pop('gridHeight')
        for name, count in (('PreProcess', 7), ('FirstProcess', 3), ('SecondProcess', 3)):
            job(name, name, [previous, '', 'demosaic', 'size'], count)
        lens = {}
        if options.lens_correction:
            if ca and bytes.fromhex(ca['hex'])[29] == 1:
                red, blue = aberration_rates(bytes.fromhex(ca['hex']), width, height)
                floats('ca_red', red); floats('ca_blue', blue)
                parameters = bytearray(pack_lens(width, height, pixel_max=maximum))
                struct.pack_into('<i', parameters, 44, 1); put('ca', parameters)
                job('ca_out', 'LensA', [previous, '', 'ca', 'size', 'ca_red', 'ca_blue'])
                lens['aberration'] = True
            if distortion and bytes.fromhex(distortion['hex'])[14] == 1:
                values = struct.unpack('<16h', bytes.fromhex(distortion['hex']))
                floats('rates', distortion_rate([values[i] for i in (5, 8, 4, 11)]))
                put('lens', pack_lens(width, height, pixel_max=maximum))
                job('lens_out', 'LensD', [previous, '', 'lens', 'size', 'rates'])
                lens['distortion'] = True
        job('styled', 'Cnv2Neutral', [previous, '', 'color', 'size', 'gamma', 'style_cube', 'tone'])
        original = previous
        job('chroma_h', 'ChromaH', [previous, '', 'chroma', 'size'])
        job('chroma_v', 'ChromaV', [previous, '', 'chroma', 'size'])
        job('chroma_out', 'ChromaFinish', [previous, original, '', 'chroma', 'size'], output_index=2)
        for name, count in (('First', 7), ('Second', 11), ('HLPF', 10), ('Third', 10), ('Fourth', 12), ('Fifth', 3)):
            buffers = [previous, '', 'nr_' + name.lower()]
            if name in ('Second', 'Fifth'):
                buffers += ['nr_weightsL', 'nr_weightsC']
            job('nr_out_' + name, 'NR' + name, buffers + ['size'], count)
        if options.sharpness > 0:
            job('sharp_pre', 'SharpPre', [previous, '', 'sharp', 'size'], 6)
            job('sharp_out', 'Sharp', [previous, '', 'sharp', 'size'])
        job('lut_out', 'FileLUT', [previous, '', 'lut_params', 'size', 'lut_first', 'lut_second'])
        put('jobs.json', json.dumps(jobs).encode())
        metal_source = '\n'.join((HERE / f'reference_{name}.metal').read_text() for name in ('frontend', 'demosaic', 'color', 'chroma', 'nr', 'sharp', 'lens', 'lut'))
        put('pipeline.metal', metal_source.encode())
        notify('显影、格调与 LUT')
        run = subprocess.run([str(runner), '-', str(root), str(root / 'pipeline.metal'), '--prune-intermediates'], capture_output=True, text=True)
        if run.returncode:
            raise RuntimeError('RAW GPU processing failed: ' + run.stderr)
        pixels = np.memmap(root / previous, dtype='<u2', mode='r', shape=(height, width, 3))
        x, y = crop['crop_left_margin'], crop['crop_top_margin']
        cw, ch = crop['crop_width'], crop['crop_height']
        if x < 0 or y < 0 or x + cw > width or y + ch > height:
            raise ValueError('RAW crop falls outside the decoded image')
        if _sha(source) != source_hash:
            raise RuntimeError('Source changed during rendering; no JPEG was published')
        notify('保存 JPG')
        def publish(candidate):
            return export_jpeg(pixels[y:y + ch, x:x + cw, ::-1], candidate, pixel_max=255,
                               orientation=orientation, quality=options.jpeg_quality)

        output = publish(destination) if collision == 'error' else _publish_with_rename(destination, publish)
        del pixels
        return dict(source=str(source), source_sha256=source_hash, output=str(output), output_sha256=_sha(output),
                    photo_style=options.photo_style, luts=lut_audit, iso=iso, policy=policy, style_high_weight=weight, brightness=effective_brightness,
                    adjustments=dict(exposure_ev=float(options.exposure_ev), wb_temp=float(options.wb_temp),
                                     wb_tint=float(options.wb_tint), user_brightness=user_brightness, wb_r=wb_r, wb_b=wb_b,
                                     as_shot_kelvin=wb_state['as_shot_kelvin'], as_shot_dbb=wb_state['as_shot_dbb'],
                                     target_kelvin=wb_state['target_kelvin'], target_dbb=wb_state['target_dbb']),
                    detail=dict(sharpness=options.sharpness, noise_reduction=nr_info), lens=lens, lens_policy=lens_policy, lens_correction_enabled=options.lens_correction, crop=crop,
                    resources={str(p): _sha(p) for p in paths}, gpu=run.stdout.strip(),
                    limitations=['Phone equivalence not established across all inputs/styles', 'Low-ISO phone references not yet supplied',
                                 'Lens active-rectangle lifecycle still under verification'])

    def _render_nef_direct(self, source, destination, options, *, profile, notify, collision):
        import converter

        with tempfile.TemporaryDirectory(prefix='zf2lumix-render-') as temporary:
            root = Path(temporary)
            notify('读取 NEF 与拍摄信息')
            source_hash = _sha(source)
            source_mosaic = root / 'src.u16'
            with ThreadPoolExecutor(max_workers=1) as pool:
                metadata_job = pool.submit(converter.metadata, source)
                with rawpy.imread(str(source)) as raw:
                    black, bit_scale, src_ceiling = converter.source_levels(raw)
                    arr = raw.raw_image_visible
                    geometry = converter.crop_geometry(raw.sizes, arr.shape)
                    source_wb = list(raw.camera_whitebalance)
                    arr.tofile(source_mosaic)
                    del arr
                source_meta = metadata_job.result()

            iso = source_meta['ISO']
            warnings = []
            if not 100 <= iso <= 12800:
                warnings.append('ISO 超出 100–12800 校准范围，使用最近边界的转换参数。')
            if iso < 100:
                warnings.append('RAW 显影使用 ISO 100，EXIF 保留拍摄 ISO。')

            notify('映射颜色与生成目标 RAW')
            matrix, wb_levels, template_id, warm_weight, projection = converter.choose_profile(iso, source_wb, profile)
            ctemp = converter.estimate_ctemp_position(wb_levels)
            template = converter.HOME / 'assets/templates' / f'{template_id}.prefix.z'
            digital_gains, maxima, wb_info = _template_render_tags(template)
            encoder = encoder_path(converter.HOME)
            if not encoder.is_file():
                raise RuntimeError('RAW 编码器不存在，请先编译 encode_pana8')
            width, height = 6008, 4008
            dst_crop = geometry['output_crop']
            params, mapped_path = root / 'params.txt', root / 'mapped.u16'
            converter.write_mapping_params(params, geometry, black, bit_scale, src_ceiling, matrix,
                                           (width, height), (dst_crop['left'], dst_crop['top']))
            run = run_tool([encoder, '--map', source_mosaic, params, mapped_path], capture_output=True, timeout=180)
            if run.returncode:
                raise RuntimeError('RAW 映射失败：' + run.stderr.strip())
            source_mosaic.unlink()
            params.unlink()
            mapped = np.fromfile(mapped_path, dtype='<u2')
            np.maximum(mapped.astype(np.int32) - 512, 0).astype('<u2').tofile(root / 'input')
            del mapped
            mapped_path.unlink()

            crop = dict(crop_left_margin=dst_crop['left'], crop_top_margin=dst_crop['top'],
                        crop_width=dst_crop['width'], crop_height=dst_crop['height'])
            result = self._render_pipeline(
                root, source, destination, replace(options, lens_correction=False),
                lambda _: (width, height, crop), notify=notify, source_hash=source_hash,
                iso=max(100, int(iso)), source_style=1, wb_levels=tuple(int(v) for v in wb_levels),
                digital_gains=digital_gains, wb_info=wb_info, ctemp=ctemp, maxima=maxima,
                lens_policy='nef-direct-neutral', orientation=source_meta['Orientation'], collision=collision)

        conversion = dict(
            converter='Zf2Lumix', version=converter.VERSION, direct_bypass=True,
            source=str(source), source_sha256=source_hash, source_metadata=source_meta,
            profile_mode=profile, warm_light_weight=warm_weight, unclamped_wb_projection=projection,
            ctemp_position=ctemp, profile_version=converter.PROFILES['version'],
            template_id=template_id, lens_policy='neutral', matrix_row_rgb=matrix.tolist(),
            source_wb=source_wb, target_wb_levels=wb_levels.tolist(), **geometry,
            output_image_size=[dst_crop['width'], dst_crop['height']], raw_shape=[height, width], warnings=list(warnings))
        result.update(output_mode='jpg_only', jpg_output=result['output'], rw2_output=None,
                      nef_source=str(source), warnings=list(warnings), conversion=conversion)
        return result

    def render_file(self, source, output_directory, options=None, *, profile='auto', progress=None,
                    output_mode='rw2_and_jpg', collision='error'):
        """Convert/develop a photo, atomically publishing the requested outputs."""
        from converter import convert

        source = Path(source).expanduser().resolve(strict=True)
        output_directory = Path(output_directory).expanduser().absolute()
        if not output_directory.is_dir():
            raise ValueError('Choose an existing output directory')
        if output_mode not in ('jpg_only', 'rw2_and_jpg', 'rw2_only'):
            raise ValueError('Unknown output mode')
        if collision not in ('error', 'rename'):
            raise ValueError('Unknown collision policy')
        if profile not in ('auto', 'daylight', 'lowlight'):
            raise ValueError('Unknown conversion profile')
        if output_mode != 'rw2_only':
            _validate_options(options or RenderOptions())
        kind = source.suffix.lower()
        if kind not in ('.nef', '.rw2'):
            raise ValueError('Choose a Nikon Zf NEF or S5M2-compatible RW2')
        if kind == '.rw2' and output_mode == 'rw2_only':
            return dict(source=str(source), output=str(source), rw2_output=str(source), jpg_output=None,
                        output_mode=output_mode, skipped=True, warnings=['输入已是 S5M2 RW2 文件，仅 RW2 模式下无需重复转换。'])
        destination = output_directory / (source.stem + '.jpg')
        if output_mode != 'rw2_only' and collision == 'error' and os.path.lexists(destination):
            raise FileExistsError(destination)

        notify = progress or (lambda stage: None)
        if kind == '.nef' and output_mode == 'jpg_only':
            return self._render_nef_direct(source, destination, options or RenderOptions(),
                                           profile=profile, notify=notify, collision=collision)

        rw2, conversion = source, None
        if kind == '.nef':
            rw2, conversion = convert(source, output_directory, mode=profile, lens_policy='neutral',
                                      status=notify, include_previews=True)
            if output_mode == 'rw2_only':
                return dict(source=str(source), nef_source=str(source), output=str(rw2), rw2_output=str(rw2),
                            jpg_output=None, output_mode=output_mode, conversion=conversion,
                            warnings=list(conversion.get('warnings', [])))
            options = replace(options or RenderOptions(), lens_correction=False)
        if collision == 'error':
            result = self.render(rw2, destination, options, progress=progress)
        else:
            result = _publish_with_rename(destination, lambda candidate: self.render(rw2, candidate, options, progress=progress))
        result.update(output_mode=output_mode, jpg_output=result['output'],
                      rw2_output=str(rw2) if output_mode == 'rw2_and_jpg' else None)
        if conversion is not None:
            result.update(conversion=conversion, nef_source=str(source))
        return result
