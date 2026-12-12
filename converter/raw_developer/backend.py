"""Metal and CPU development and atomic JPEG publication for Lumix sensor frames."""
from dataclasses import dataclass, field, replace
from pathlib import Path
import json
import math
import os
import shutil
import struct
import subprocess
import sys
import tempfile

import cv2
import numpy as np
from functools import lru_cache
from threading import Lock

from jpeg_export import export_jpeg
from lumix_raw_contract import LumixRawFrame, bayer_phase_xor, verify_neutral_conversion_sidecar
from . import rw2_reader
from .models import file_sha256 as _sha
from .registry import default_model_registry
from .cube_lut import read_cube, metal_buffers
from .reference_frontend import front_end_params, pack_params
from .reference_style import read_psl1
from .reference_cnv2 import pack_neutral_params
from .reference_detail import sharpness_factor
from .reference_chroma import normal_raw_chroma_params
from .reference_lens import pack_lens
from .reference_wb import _bounded_number, validate_wb_controls

HERE = Path(__file__).resolve().parent
DEFAULT_BUNDLE = HERE


@dataclass(frozen=True)
class LUTLayer:
    path: Path
    strength: float = 1.0


@dataclass(frozen=True)
class RenderOptions:
    photo_style: str | None = None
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

    def for_camera(self, profile):
        return self if self.photo_style is not None else replace(self, photo_style=profile.default_photo_style)


def adjustment_gains(exposure_ev: float = 0.0, wb_temp: float = 0.0,
                     wb_tint: float = 0.0, *, as_shot_wb=None, wb_info=None,
                     wb_kelvin=None, wb_dbb=None, camera_model=None, registry=None) -> tuple[float, float, float]:
    brightness = 2.0 ** _bounded_number('exposure_ev', exposure_ev, -3, 3)
    wb_temp, wb_tint, wb_kelvin, wb_dbb = validate_wb_controls(wb_temp, wb_tint, wb_kelvin, wb_dbb)
    if wb_temp == wb_tint == 0 and wb_kelvin is None and wb_dbb is None:
        return brightness, 1.0, 1.0
    registry = registry or default_model_registry()
    profile = registry.get(camera_model or registry.default_model_id())
    state = profile.wb_calc(wb_info).evaluate(
        profile.default_as_shot_wb() if as_shot_wb is None else as_shot_wb,
        wb_temp=wb_temp, wb_tint=wb_tint, wb_kelvin=wb_kelvin, wb_dbb=wb_dbb)
    return brightness, state['wb_r'], state['wb_b']


def _style_tables(paths):
    gamma, low, high = (read_psl1(path) for path in paths)
    if (gamma.kind, low.kind, high.kind) != (0, 1, 1):
        raise ValueError('Photo-style resources have incorrect roles')
    return gamma, low, high


def _effective_lens_options(source, source_hash, options):
    if verify_neutral_conversion_sidecar(source, source_hash):
        return replace(options, lens_correction=False), 'verified-neutral-conversion'
    return options, None


@lru_cache(maxsize=16)
def _parsed_cube(path, signature):
    return read_cube(path)


def _cube(path):
    path = Path(path).resolve(strict=True)
    st = path.stat()
    return _parsed_cube(path, (st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns))


# One full-sensor graph at a time, including background Studio refinements.
_gpu = Lock()


def _run_jobs(runner, root, jobs):
    if isinstance(runner, Path) and runner.suffix in ('.dll', '.dylib', '.so'):
        from .cpu_runner import run_jobs
        with _gpu:
            return run_jobs(runner, root, jobs)
    (root / 'jobs.json').write_text(json.dumps(jobs))
    sections = ('frontend', 'demosaic', 'color', 'chroma', 'nr', 'sharp', 'lens', 'lut')
    shader = root / 'pipeline.metal'
    shader.write_text('\n'.join((HERE / f'reference_{name}.metal').read_text(encoding='utf-8') for name in sections))
    with _gpu:
        run = subprocess.run([str(runner), '-', str(root), str(shader), '--prune-intermediates'],
                             capture_output=True, text=True)
    if run.returncode:
        raise RuntimeError('RAW GPU processing failed: ' + run.stderr)
    return run.stdout.strip()


def _validate_options(options, *, profile=None, registry=None):
    _bounded_number('exposure_ev', options.exposure_ev, -3, 3)
    validate_wb_controls(options.wb_temp, options.wb_tint, options.wb_kelvin, options.wb_dbb)
    models = [profile] if profile else (registry or default_model_registry()).list_models()
    if options.photo_style is not None and (not isinstance(options.photo_style, str) or
            not any(options.photo_style in model.styles for model in models)):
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
        _cube(layer.path)


def _subtract_black(mosaic, black, pattern):
    if isinstance(black, int):
        return cv2.subtract(mosaic, black)
    # Preserve both green sites and the original CFA phase in the full-sensor shell.
    phase = bayer_phase_xor(pattern)
    output = np.empty_like(mosaic)
    for site in range(4):
        level = black[(0, 1, 1, 2)[site ^ phase]]
        samples = mosaic[site//2::2, site%2::2]
        corrected = output[site//2::2, site%2::2]
        np.maximum(samples, level, out=corrected)
        corrected -= level
    return output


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
    def __init__(self, bundle=None, *, cache=None, registry=None):
        self.registry = registry or default_model_registry()
        self.bundle = DEFAULT_BUNDLE if bundle is None or not str(bundle).strip() else Path(bundle).expanduser()
        self.cache = Path(cache) if cache else Path.home() / 'Library/Caches/Lumet/raw-developer'

    def models(self):
        return [dict(model_id=p.model_id, display_name=p.display_name) for p in self.registry.list_models()]

    def styles(self, camera_model=None):
        profile = self.registry.get(camera_model or self.registry.default_model_id())
        groups = {name: group for group, names in profile.style_groups.items() for name in names}
        return [dict(id=name, name=title, group=groups.get(name, 'standard'))
                for name, (_, title) in profile.styles.items()
                if all(path.is_file() for path in profile.style_paths(self.bundle, name))]

    def wb_calibration(self, camera_model=None):
        return self.registry.get(camera_model or self.registry.default_model_id()).wb_calibration_data()

    def _runner(self):
        if sys.platform == 'win32':
            library = HERE / 'lumet_cpu.dll'
            if not library.is_file():
                raise RuntimeError('缺少 Windows 显影组件 lumet_cpu.dll，请重新解压完整安装包。')
            return library
        if sys.platform != 'darwin':
            raise RuntimeError('RAW rendering requires Windows x64 or macOS Metal')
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

    @staticmethod
    def _destination(destination, collision):
        destination = Path(destination).expanduser().absolute()
        if destination.suffix.lower() not in ('.jpg', '.jpeg') or not destination.parent.is_dir():
            raise ValueError('Choose a JPEG filename in an existing output directory')
        if collision not in ('error', 'rename'):
            raise ValueError('Unknown collision policy')
        if collision == 'error' and os.path.lexists(destination):
            raise FileExistsError(destination)
        return destination

    def render(self, source, destination, options=None, *, progress=None):
        return self.develop_rw2(source, destination, options, collision='error', progress=progress)

    def develop_rw2(self, source, destination, options=None, *, collision='error', progress=None):
        source = Path(source).expanduser().resolve()
        if source.suffix.lower() != '.rw2':
            raise ValueError('Expected a native Lumix RW2')
        destination = self._destination(destination, collision)
        if options is not None:
            _validate_options(options, registry=self.registry)
        frame = rw2_reader.read_rw2_frame(source, registry=self.registry, progress=progress)
        return self.develop_frame(frame, destination, options, collision=collision, progress=progress)

    def develop_frame(self, frame: LumixRawFrame, destination, options=None, *, collision='error', progress=None,
                      linear=None, rendered=None):
        destination = self._destination(destination, collision)
        result = self._process(frame, options, destination=destination, collision=collision, progress=progress,
                               linear=linear, rendered=rendered)
        result['warnings'] = list(frame.warnings)
        return result

    def preview_pixels(self, frame, options, *, linear=None):
        """Return full-sensor BGR16 after optics, or finished RGB8 from that same buffer."""
        return self._process(frame, options, linear=linear)

    def _process(self, frame, options, *, destination=None, collision=None, progress=None, linear=None, rendered=None):
        meta = frame.metadata
        profile = self.registry.get(meta.camera_model)
        options = (options or RenderOptions()).for_camera(profile)
        _validate_options(options, profile=profile)
        profile.validate_signal(meta.maxima, meta.black_level, meta.bayer_pattern)
        width, height, crop = meta.width, meta.height, meta.crop
        if (frame.mosaic.shape != (height, width) or frame.mosaic.dtype != np.uint16
                or min(crop.width, crop.height) <= 0 or min(crop.left, crop.top) < 0
                or crop.left + crop.width > width or crop.top + crop.height > height):
            raise ValueError('Invalid RAW mosaic or crop')
        if not meta.lens.correction_allowed or not profile.lens_correction_supported:
            options = replace(options, lens_correction=False)
        with tempfile.TemporaryDirectory(prefix='lumet-render-') as directory:
            root = Path(directory)
            if rendered is not None:
                if rendered.shape != (height, width, 3) or rendered.dtype != np.uint8:
                    raise ValueError('Invalid rendered pixels')
            elif linear is None:
                _subtract_black(frame.mosaic, meta.black_level, meta.bayer_pattern).tofile(root / 'input')
            else:
                if linear.shape != (height, width, 3) or linear.dtype != np.uint16:
                    raise ValueError('Invalid linear RAW buffer')
                linear.tofile(root / 'input')
            return self._render_pipeline(root, meta, profile, destination, options, collision,
                                         progress or (lambda _: None), linear is not None, rendered)

    def _render_pipeline(self, root, meta, profile, destination, options, collision, notify, use_linear, rendered):
        iso, source_style = meta.iso, meta.source_style
        width, height, crop = meta.width, meta.height, meta.crop.as_libraw_dict()
        source, source_hash, orientation = meta.source_path, meta.source_sha256, meta.orientation
        maxima = meta.maxima
        bayer_xor = bayer_phase_xor(meta.bayer_pattern)
        target_id = profile.styles[options.photo_style][0]
        policy = profile.style_policy(iso, source_style, target_id)
        wr, wb, _, green_gain = profile.wb_outputs(iso, source_style, meta.wb_levels, meta.digital_gains)
        maximum = profile.pixel_max
        runner = self._runner() if rendered is None else None

        def put(name, data):
            (root / name).write_bytes(data)
        def floats(name, values):
            np.asarray(values, dtype='<f4').tofile(root / name)
        put('size', struct.pack('<2I', width, height))
        encoding = profile.log_encoding
        put('front', pack_params(front_end_params(wr, wb, (0, 0, 0), maxima, policy['valid_tone_correct'],
                                                  bayer_xor=bayer_xor, encoding=encoding)))
        put('demosaic', encoding.demosaic_params(bayer_xor))
        jobs = []
        previous = 'input'
        def job(name, kernel, buffers, channels=3, output_index=1, item_size=2):
            nonlocal previous
            jobs.append(dict(name=name, kernel='recovered' + kernel, buffers=buffers,
                             output=name, outputBufferIndex=output_index, outputBytes=width * height * channels * item_size,
                             pixels=width * height, gridWidth=width, gridHeight=height))
            previous = name
        distortion, ca = profile.lens_corrections(meta) if options.lens_correction else (None, None)
        lens = {name: True for name, table in (('aberration', ca), ('distortion', distortion))
                if table is not None}
        if not use_linear and rendered is None:
            # FrontEnd uses a linear thread index; the other kernels use uint2.
            job('front_out', 'FrontEnd', [previous, '', 'front', 'size'], 1)
            jobs[-1].pop('gridWidth'); jobs[-1].pop('gridHeight')
            for name, count in (('PreProcess', 7), ('FirstProcess', 3), ('SecondProcess', 3)):
                job(name, name, [previous, '', 'demosaic', 'size'], count)
            if 'aberration' in lens:
                red, blue = ca
                floats('ca_red', red); floats('ca_blue', blue)
                parameters = bytearray(pack_lens(width, height, pixel_max=maximum))
                struct.pack_into('<i', parameters, 44, 1); put('ca', parameters)
                job('ca_out', 'LensA', [previous, '', 'ca', 'size', 'ca_red', 'ca_blue'])
            if 'distortion' in lens:
                floats('rates', distortion)
                put('lens', pack_lens(width, height, pixel_max=maximum))
                job('lens_out', 'LensD', [previous, '', 'lens', 'size', 'rates'])
            if destination is None:
                _run_jobs(runner, root, jobs)
                return np.fromfile(root / previous, dtype='<u2').reshape(height, width, 3)

        wb_state = profile.wb_calc(profile.parse_wb_info(meta.wb_info)).evaluate(
            (wr, wb), wb_temp=options.wb_temp, wb_tint=options.wb_tint,
            wb_kelvin=options.wb_kelvin, wb_dbb=options.wb_dbb)
        _, weight = profile.style_weight(ctemp_tag=meta.ctemp_tag, fallback_kelvin=wb_state['as_shot_kelvin'])
        paths = profile.style_paths(self.bundle, options.photo_style)
        gamma, low, high = _style_tables(paths)
        correction = np.asarray(low.values, dtype=np.float32) * np.float32(1 - weight) + np.asarray(high.values, dtype=np.float32) * np.float32(weight)
        tone = (0., 1.)
        if policy['valid_tone_correct']:
            tone = profile.low_iso_tone(self.bundle, policy['prelut_iso_name'], target_id)
        layers = [(_cube(layer.path), layer.strength) for layer in options.luts]
        lut_audit = [dict(path=str(Path(layer.path).resolve()), strength=layer.strength, sha256=_sha(layer.path)) for layer in options.luts]
        user_brightness = 2.0 ** float(options.exposure_ev)
        wb_r, wb_b = wb_state['wb_r'], wb_state['wb_b']
        effective_brightness = profile.cnv2_brightness(user_brightness, green_gain)
        put('color', pack_neutral_params(pixel_max=maximum, brightness=effective_brightness, wb_r=wb_r, wb_b=wb_b, style_enabled=True,
                                        tone_enabled=bool(policy['valid_tone_correct']), valid_ycc=True, vlog_clip=policy['vlog_clip']))
        floats('gamma', gamma.values)
        cube = correction.reshape(-1, 3)
        floats('style_cube', np.column_stack((cube, np.zeros(len(cube), dtype=np.float32))))
        floats('tone', tone)
        put('chroma', struct.pack('<3f4i', *normal_raw_chroma_params()))
        nr_buffers, nr_info = profile.nr_buffers(iso, options.noise_reduction)
        for name, data in nr_buffers.items():
            put('nr_' + name, data)
        put('sharp', struct.pack('<2f', 4095., sharpness_factor(options.sharpness)))
        lut_params, first, second = metal_buffers(layers, input_max=4095, output_max=255)
        for name, data in (('lut_params', lut_params), ('lut_first', first), ('lut_second', second)):
            put(name, data)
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
        job('lut_out', 'FileLUT', [previous, '', 'lut_params', 'size', 'lut_first', 'lut_second'], item_size=1)
        notify('显影、格调与 LUT')
        if rendered is not None:
            pixels = rendered
            gpu = 'Reused full-resolution preview'
        else:
            gpu = _run_jobs(runner, root, jobs)
            if destination is None:
                return np.fromfile(root / previous, dtype='u1').reshape(height, width, 3)
            pixels = np.memmap(root / previous, dtype='u1', mode='r', shape=(height, width, 3))
        x, y = crop['crop_left_margin'], crop['crop_top_margin']
        cw, ch = crop['crop_width'], crop['crop_height']
        notify('保存 JPG')
        def publish(candidate):
            if source is not None and source_hash is not None and _sha(source) != source_hash:
                raise RuntimeError('Source changed during rendering; no JPEG was published')
            return export_jpeg(pixels[y:y + ch, x:x + cw], candidate, pixel_max=255,
                               orientation=orientation, quality=options.jpeg_quality)

        output = publish(destination) if collision == 'error' else _publish_with_rename(destination, publish)
        del pixels
        return dict(camera_model=profile.model_id, source=str(source) if source else None, source_sha256=source_hash, output=str(output), output_sha256=_sha(output),
                    photo_style=options.photo_style, luts=lut_audit, iso=iso, policy=policy, style_high_weight=weight, brightness=effective_brightness,
                    adjustments=dict(exposure_ev=float(options.exposure_ev), wb_temp=float(options.wb_temp),
                                     wb_tint=float(options.wb_tint), user_brightness=user_brightness, wb_r=wb_r, wb_b=wb_b,
                                     as_shot_kelvin=wb_state['as_shot_kelvin'], as_shot_dbb=wb_state['as_shot_dbb'],
                                     target_kelvin=wb_state['target_kelvin'], target_dbb=wb_state['target_dbb']),
                    detail=dict(sharpness=options.sharpness, noise_reduction=nr_info), lens=lens, lens_policy=meta.lens.policy_reason, lens_correction_enabled=options.lens_correction, crop=crop,
                    resources={str(p): _sha(p) for p in paths}, gpu=gpu,
                    limitations=['Phone equivalence not established across all inputs/styles', 'Low-ISO phone references not yet supplied',
                                 'Lens active-rectangle lifecycle still under verification'])
