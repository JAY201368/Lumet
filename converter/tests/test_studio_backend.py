"""Studio wire formats, RAW color parity, publication and session lifecycle."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, nullcontext
from http.client import HTTPConnection
import json
from pathlib import Path
import shutil
import struct
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import cv2
import numpy as np
from PIL import Image, ImageOps

import converter
from jpeg_export import export_jpeg
from raw_developer import Developer, RenderOptions, adjustment_gains, backend
from raw_developer.backend import DEFAULT_BUNDLE, PRELUT_FILE, _validate_options
from raw_developer.cube_lut import CubeLUT, apply_layers, read_cube
from raw_developer.preview import (PreviewEngine, STYLE_GROUPS, _nef_mosaic, _orient_array,
                                   _rw2_lens_quad_preview, render_preview_cpu_rgb8)
from raw_developer.reference_cnv2 import cnv2_neutral
from raw_developer.reference_raw_state import s5m2_cnv2_brightness
from raw_developer.reference_style import read_psl1
from raw_developer.reference_tone import tone_curve
from raw_developer.reference_wb import DEFAULT_S5M2_AS_SHOT_WB, s5m2_wb_calc
from studio_server import JPEG_STAGES, StudioServer, StudioSession, collect_studio_inputs, default_recipe
from studio_store import StudioStore, resolve_lut_name

NEF = converter.HOME / 'test-input/测试 竖幅 ISO640.NEF'
ASSETS = converter.HOME.parent / 'outputs/raw-developer-check-2026-11-01'
RW2 = ASSETS / 'neutral-fixed/iso800_S5M2.RW2'
STYLES_DIR = DEFAULT_BUNDLE / 'photoStyleLUT/S5M2'
NATIVE_RW2 = converter.HOME.parent / 'Samples/rw2/daylight/iso800.rw2'
DAYLIGHT_NEF = converter.HOME.parent / 'Samples/nef/daylight/iso800.nef'
PHONE_REFERENCE = Path('/Users/jay/Downloads/iso800标准.JPG')


def make_cube(path, title='交换通道'):
    # Red-fastest, deliberately asymmetric mapping and a non-unit domain.
    with path.open('w') as stream:
        stream.write(f'TITLE "{title}"\nLUT_3D_SIZE 33\nDOMAIN_MIN 0 0.1 0\nDOMAIN_MAX 1 0.9 1\n')
        for b in range(33):
            for g in range(33):
                for r in range(33):
                    stream.write(f'{b/32} {r/32} {g/32}\n')
    return path


class TempCase(unittest.TestCase):
    def setUp(self):
        self.stack = self.enterContext(ExitStack())
        self.root = Path(self.stack.enter_context(tempfile.TemporaryDirectory())).resolve()
        self.store = StudioStore(self.root / 'store')


class DevelopmentTests(TempCase):
    def mock_nef_render_tools(self, developer, run_metal):
        sizes = SimpleNamespace(height=4, width=4, top_margin=0, left_margin=0, pixel_aspect=1,
                                crop_left_margin=0, crop_top_margin=0, crop_width=4, crop_height=4)
        raw = SimpleNamespace(raw_image_visible=np.zeros((4, 4), '<u2'), sizes=sizes,
                              camera_whitebalance=[2., 1., 1.5, 1.], black_level_per_channel=[512]*4,
                              white_level=16383, raw_pattern=[[0, 1], [3, 2]])
        encoder = self.root / 'encode_pana8'
        encoder.touch()

        def map_raw(argv, **kwargs):
            self.assertEqual(argv[1], '--map')
            np.full((4, 4), 512, '<u2').tofile(argv[-1])
            return SimpleNamespace(returncode=0)

        for target, kwargs in (
            ('converter.metadata', dict(return_value={'ISO': 800, 'Orientation': 1})),
            ('raw_developer.backend.rawpy.imread', dict(return_value=nullcontext(raw))),
            ('raw_developer.backend.encoder_path', dict(return_value=encoder)),
            ('raw_developer.backend.run_tool', dict(side_effect=map_raw)),
            ('raw_developer.backend.subprocess.run', dict(side_effect=run_metal)),
        ):
            self.stack.enter_context(patch(target, **kwargs))
        self.stack.enter_context(patch.object(developer, '_runner', return_value='test-runner'))
        for path in backend._style_paths(developer.bundle, 'standard'):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch()
        gamma = SimpleNamespace(values=np.zeros(2048, 'f4'))
        cube = SimpleNamespace(values=np.zeros(33**3*3, 'f4'))
        self.stack.enter_context(patch.object(backend, '_style_tables', return_value=(gamma, cube, cube)))

    def test_adjustments_ranges_and_exact_defaults(self):
        self.assertEqual(adjustment_gains(), (1., 1., 1.))
        calc = s5m2_wb_calc()
        target = calc.kelvin_to_wb(9000, -0.05)
        self.assertEqual(adjustment_gains(-3, 100, -100),
                         (2**-3, *(float(np.float32(v/ref)) for v, ref in zip(target, DEFAULT_S5M2_AS_SHOT_WB))))
        for field, lo, hi in (('exposure_ev', -3, 3), ('wb_temp', -100, 100), ('wb_tint', -100, 100),
                              ('wb_kelvin', 2000, 90000), ('wb_dbb', -0.05, 0.05)):
            values = (True, float('inf'), -float('inf'), float('nan'), lo-.01, hi+.01, '0')
            if field in ('exposure_ev', 'wb_temp', 'wb_tint'):
                values += (None,)
            for value in values:
                with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                    _validate_options(RenderOptions(**{field: value}))

    def test_output_modes_staging_and_collision_race(self):
        source = self.root / 'portrait.NEF'
        source.write_bytes(b'original')
        def convert(path, directory, **kw):
            self.assertEqual(kw['lens_policy'], 'neutral')
            self.assertEqual(directory, self.root)
            self.assertTrue(kw['include_previews'])
            rw2 = directory / 'converted.RW2'
            rw2.write_bytes(b'raw')
            rw2.with_suffix('.json').write_text('{}')
            return rw2, dict(warnings=['calibration'])
        def render(path, destination, options, **kw):
            self.assertTrue(path.is_file())
            self.assertFalse(options.lens_correction)
            if destination.stem.endswith('_4'):
                destination.write_bytes(b'concurrent publisher')
                raise FileExistsError(destination)
            with destination.open('xb') as output:
                output.write(b'jpg')
            return dict(output=str(destination))
        developer = Developer(self.root / 'bundle')
        convert_mock = self.stack.enter_context(patch('converter.convert', side_effect=convert))
        render_mock = self.stack.enter_context(patch.object(developer, 'render', side_effect=render))

        def run_metal(argv, **kwargs):
            workspace = Path(argv[2])
            job = json.loads((workspace / 'jobs.json').read_text())[-1]
            with (workspace / job['output']).open('wb') as output:
                output.truncate(job['outputBytes'])
            return SimpleNamespace(returncode=0, stdout='test-runner')

        metal = Mock(side_effect=run_metal)
        self.mock_nef_render_tools(developer, metal)
        (self.root / 'portrait.jpg').write_bytes(b'keep')
        def publish(pixels, destination, **kwargs):
            self.assertFalse(list(self.root.glob('.zf2lumix-stage-*')))
            self.assertFalse(list(self.root.glob('*.RW2')))
            if destination.stem.endswith('_2'):
                destination.write_bytes(b'concurrent publisher')
            return export_jpeg(pixels, destination, **kwargs)
        with patch.object(backend, 'export_jpeg', side_effect=publish) as export:
            result = developer.render_file(source, self.root, output_mode='jpg_only', collision='rename')
        self.assertEqual([c.args[1].name for c in export.call_args_list], ['portrait_2.jpg', 'portrait_3.jpg'])
        convert_mock.assert_not_called()
        render_mock.assert_not_called()
        metal.assert_called_once()
        self.assertEqual(Path(result['jpg_output']).name, 'portrait_3.jpg')
        self.assertIsNone(result['rw2_output'])
        self.assertEqual((self.root/'portrait.jpg').read_bytes(), b'keep')
        self.assertEqual((self.root/'portrait_2.jpg').read_bytes(), b'concurrent publisher')
        self.assertFalse(list(self.root.glob('.zf2lumix-stage-*')))
        self.assertEqual(list(self.root.glob('*.RW2')), [])
        both = developer.render_file(source, self.root, output_mode='rw2_and_jpg', collision='rename')
        self.assertEqual(Path(both['jpg_output']).name, 'portrait_5.jpg')
        self.assertEqual((self.root/'portrait_4.jpg').read_bytes(), b'concurrent publisher')
        self.assertEqual(Path(both['rw2_output']).name, 'converted.RW2')
        rw = developer.render_file(source, self.root, output_mode='rw2_only')
        self.assertEqual(rw['warnings'], ['calibration'])
        self.assertIsNone(rw['jpg_output'])
        skipped = developer.render_file(rw['output'], self.root, output_mode='rw2_only')
        self.assertTrue(skipped['skipped'])
        self.assertEqual(skipped['output'], rw['output'])
        for kw in (dict(output_mode='jpeg'), dict(collision='replace'), dict(output_mode='rw2_only', profile='bad')):
            with self.assertRaises(ValueError):
                developer.render_file(source, self.root, **kw)
        self.assertEqual(source.read_bytes(), b'original')

    def test_render_packs_adjustments_and_audits_effective_gains(self):
        from raw_developer import backend

        source = self.root/'tiny.RW2'
        source.write_bytes(b'fixture')
        tags = {0x110: 'DC-S5M2', 0x37: 800, 0x11c: 360, 29: 512,
                36: 512, 37: 320, 38: 448, 24: 256, 25: 256, 26: 256,
                14: 16383, 15: 16383, 16: 16383}
        metadata = dict(sha256=backend._sha(source),
                        root_ifd={f'0x{tag:04x} field': dict(value=value) for tag, value in tags.items()})
        self.stack.enter_context(patch.object(backend, 'inspect', return_value=metadata))
        self.stack.enter_context(patch.object(backend, 'run_tool', return_value=SimpleNamespace(
            returncode=0, stdout='[{"PhotoStyle":1}]')))
        raw = SimpleNamespace(raw_pattern=np.array([[0, 1], [3, 2]]), color_desc=b'RGBG',
                              raw_image=np.zeros((4, 4), np.uint16), sizes=Mock())
        raw.sizes._asdict.return_value = dict(crop_width=4, crop_height=4, crop_left_margin=0, crop_top_margin=0)
        self.stack.enter_context(patch.object(backend.rawpy, 'imread', return_value=nullcontext(raw)))
        developer = Developer(self.root)
        self.stack.enter_context(patch.object(developer, '_runner', return_value='test-runner'))
        for file in backend._style_paths(self.root, 'standard'):
            file.parent.mkdir(parents=True, exist_ok=True)
            file.touch()
        cube = SimpleNamespace(kind=1, values=np.zeros(33**3*3, 'f4'))
        self.stack.enter_context(patch.object(backend, 'read_psl1',
            side_effect=[SimpleNamespace(kind=0, values=np.zeros(2048, 'f4')), cube, cube]))
        observed = []
        def runner(argv, **kwargs):
            working = Path(argv[2])
            observed.extend(struct.unpack_from('<3f', (working/'color').read_bytes()))
            (working/'lut_out').write_bytes(bytes(4*4*3*2))
            return SimpleNamespace(returncode=0, stdout='test-runner')
        self.stack.enter_context(patch.object(backend.subprocess, 'run', side_effect=runner))
        options = RenderOptions(exposure_ev=-.4, wb_temp=-35, wb_tint=20)
        result = developer.render(source, self.root/'tiny.jpg', options)
        as_shot_wb = (512/320, 448/320)
        user_gain, wr, wb = adjustment_gains(-.4, -35, 20, as_shot_wb=as_shot_wb)
        state = s5m2_wb_calc().evaluate(as_shot_wb, wb_temp=-35, wb_tint=20)
        expected = s5m2_cnv2_brightness(user_gain, 320/256)
        np.testing.assert_array_equal(observed, np.asarray([expected, wr, wb], 'f4'))
        self.assertEqual(result['brightness'], expected)
        self.assertEqual(result['adjustments'], dict(exposure_ev=-.4, wb_temp=-35., wb_tint=20.,
            user_brightness=user_gain, wb_r=wr, wb_b=wb,
            **{key: state[key] for key in ('as_shot_kelvin', 'as_shot_dbb', 'target_kelvin', 'target_dbb')}))
        self.assertEqual(result['style_high_weight'], (360 - 256) / 256)

    def test_staging_removed_after_render_error(self):
        source = self.root / 'portrait.NEF'
        source.touch()
        output_directory = self.root / 'output'
        output_directory.mkdir()
        workspaces = []
        def run_metal(argv, **kwargs):
            workspace = Path(argv[2])
            workspaces.append(workspace)
            self.assertTrue(workspace.name.startswith('zf2lumix-render-'))
            self.assertFalse(workspace.resolve().is_relative_to(output_directory))
            self.assertTrue((workspace / 'input').is_file())
            self.assertEqual(list(output_directory.iterdir()), [])
            return SimpleNamespace(returncode=1, stderr='test GPU failure')
        developer = Developer(self.root / 'bundle')
        self.mock_nef_render_tools(developer, run_metal)
        with self.assertRaisesRegex(RuntimeError, 'test GPU failure'):
            developer.render_file(source, output_directory, output_mode='jpg_only')
        self.assertEqual(len(workspaces), 1)
        self.assertFalse(workspaces[0].exists())
        self.assertEqual(list(output_directory.iterdir()), [])

    @unittest.skipUnless(sys.platform == 'darwin' and shutil.which('swiftc') and DAYLIGHT_NEF.is_file()
                         and converter.encoder_path(converter.HOME).is_file(),
                         'local ISO800 NEF, encoder and Metal runner required')
    def test_real_nef_jpg_only_matches_rw2_and_jpg(self):
        direct_dir, rw2_dir = self.root / 'direct', self.root / 'rw2'
        direct_dir.mkdir()
        rw2_dir.mkdir()
        developer = Developer()
        options = RenderOptions(photo_style='natural', exposure_ev=-.4, wb_temp=-10, wb_tint=15)
        stages = []
        direct = developer.render_file(DAYLIGHT_NEF, direct_dir, options, output_mode='jpg_only', progress=stages.append)
        roundtrip = developer.render_file(DAYLIGHT_NEF, rw2_dir, options, output_mode='rw2_and_jpg')
        with Image.open(direct['jpg_output']) as a, Image.open(roundtrip['jpg_output']) as b:
            self.assertTrue(np.array_equal(np.asarray(a), np.asarray(b)))
        self.assertIs(direct['conversion']['direct_bypass'], True)
        self.assertCountEqual(list(direct_dir.iterdir()), [Path(direct['jpg_output'])])
        self.assertTrue(Path(roundtrip['rw2_output']).is_file())
        self.assertEqual(stages, ['读取 NEF 与拍摄信息', '映射颜色与生成目标 RAW', '显影、格调与 LUT', '保存 JPG'])
        fractions = [JPEG_STAGES[stage] for stage in stages]
        self.assertTrue(all(a < b for a, b in zip(fractions, fractions[1:])))

    def test_all_orientations_match_jpeg_publication(self):
        arr = np.random.default_rng(4).integers(0, 256, size=(24, 36, 3), dtype=np.uint8)
        for orientation in range(1, 9):
            path = export_jpeg(arr, self.root/f'{orientation}.jpg', orientation=orientation, quality=100)
            with Image.open(path) as image:
                actual = np.asarray(image).astype(int)
            np.testing.assert_allclose(actual, _orient_array(arr, orientation), atol=4, rtol=0)


class PreviewTests(TempCase):
    @unittest.skipUnless(converter.encoder_path(converter.HOME).is_file(), 'compile the native encoder first')
    def test_12bit_low_iso_preview_matches_final_rw2(self):
        import rawpy
        source = self.root / 'ISO 64.NEF'
        source.write_bytes(b'synthetic RGGB sensor fixture')
        raw = SimpleNamespace(white_level=4095, raw_pattern=np.array([[0, 1], [3, 2]]),
                              camera_whitebalance=[1.6, 1., 1.8, 1.], black_level_per_channel=[240, 248, 264, 272],
                              sizes=SimpleNamespace(width=256, height=192, left_margin=0, top_margin=0,
                                  crop_left_margin=4, crop_top_margin=4, crop_width=248, crop_height=184, pixel_aspect=1))
        raw.raw_image_visible = np.random.default_rng(47).integers(0, 4096, (192, 256), dtype=np.uint16)
        imread = rawpy.imread
        def open_raw(path):
            return nullcontext(raw) if Path(path) == source else imread(path)
        fields = {'ISO': 64, 'Model': 'NIKON Z f', 'Orientation': 1}
        with patch.object(rawpy, 'imread', side_effect=open_raw) as reads, \
             patch.object(converter, 'metadata', return_value=fields), \
             patch.object(converter, 'assemble', wraps=converter.assemble) as assemble:
            out, report = converter.convert(source, self.root, include_previews=False)
            self.assertEqual(reads.call_count, 2)  # One source open and one final-file verification.
            self.assertEqual(assemble.call_count, 1)
            self.assertEqual(assemble.call_args.args[2].size, (16, 16))
            self.assertEqual(report['decoded_samples'], 24080064)
            engine = PreviewEngine()
            before, a = engine.preview_base(source)
            after, b = engine.preview_base(out)
        self.assertEqual(a, b)
        geometry = converter.crop_geometry(raw.sizes, raw.raw_image_visible.shape)
        args = (raw.raw_image_visible, geometry, *converter.source_levels(raw),
                np.asarray(report['matrix_row_rgb'], dtype=np.float32))
        with patch('raw_developer.preview._nef_mosaic_numpy', side_effect=AssertionError('expected native mapping')):
            native = _nef_mosaic(*args)
        with patch('raw_developer.preview.encoder_path', return_value=self.root/'absent-encoder'):
            fallback = _nef_mosaic(*args)
        np.testing.assert_array_equal(native, fallback)
        crop = geometry['output_crop']
        y, x = crop['top'], crop['left']
        with imread(str(out)) as decoded:
            np.testing.assert_array_equal(native, decoded.raw_image[y:y+crop['height'], x:x+crop['width']])
        for meta in (before, after):
            self.assertEqual(meta['iso'], 100)
            self.assertEqual(meta['exif']['iso'], 64)
            self.assertEqual(meta['ctemp_tag'], report['ctemp_position'])
            self.assertEqual(meta['green_gain'], 1.)
            self.assertIs(meta['lens_corrected'], False)
        for key in ('as_shot_wb', 'as_shot_kelvin', 'as_shot_dbb', 'wb_anchors'):
            self.assertEqual(before[key], after[key])
        self.assertFalse(engine.style_pack('standard', iso=before['iso'])[0]['tone_enabled'])

    @unittest.skipUnless(NEF.is_file(), 'local portrait NEF required')
    def test_real_nef_timing_cache_and_metadata(self):
        engine = PreviewEngine(max_full_cache=1, max_thumb_cache=1)
        with patch('converter.metadata', wraps=converter.metadata) as metadata:
            start = time.perf_counter()
            summary = engine.inspect_photo_meta(NEF)
            meta, full = engine.preview_base(NEF)
            elapsed = time.perf_counter()-start
            with ThreadPoolExecutor(4) as pool:
                hits = list(pool.map(lambda _: engine.preview_base(NEF), range(4)))
            self.assertTrue(all(hit[1] is full for hit in hits))
            self.assertEqual(summary, meta['exif'])
            meta['exif']['iso'] = -1
            self.assertEqual(engine.inspect_photo_meta(NEF)['iso'], 640)
            thumb, small = engine.preview_base(NEF, size='thumb')
            self.assertEqual(metadata.call_count, 1)
        self.assertEqual((meta['width'], meta['height'], meta['orientation']), (1024, 1536, 6))
        self.assertEqual(meta['output_size'], [4000, 6000])
        self.assertEqual(thumb['height'], 340)
        self.assertEqual(len(small), thumb['width']*340*8)
        rgba = np.frombuffer(full, '<f2').reshape(1536, 1024, 4)
        self.assertTrue(np.isfinite(rgba).all())
        self.assertTrue((rgba[..., 3] == 1).all())
        self.assertGreater(rgba[..., :3].max(), 1)
        print(f'\nPortrait RAW metadata + full preview: {elapsed:.3f}s, cache reused the original texture.')
        for args in ({'profile': 'bad'}, {'size': 'tiny'}):
            with self.assertRaises(ValueError):
                engine.preview_base(NEF, **args)
        with self.assertRaises(ValueError):
            engine.preview_base(NEF.parent/'invalid.NEF')

    @unittest.skipUnless(RW2.is_file(), 'local S5M2 RW2 fixture required')
    def test_real_rw2(self):
        engine = PreviewEngine()
        with patch('raw_developer.preview.inspect', wraps=__import__(
                'raw_developer.inspect_raw_metadata', fromlist=['inspect']).inspect) as inspect_raw:
            exif = engine.inspect_photo_meta(RW2)
            meta, texture = engine.preview_base(RW2, size='thumb')
            self.assertEqual(inspect_raw.call_count, 1)
        self.assertEqual(exif['camera'], 'DC-S5M2')
        self.assertEqual(meta['source_style'], 1)
        self.assertEqual(meta['source_kind'], 'rw2')
        self.assertEqual(len(texture), meta['width']*meta['height']*8)

    @unittest.skipUnless(NATIVE_RW2.is_file(), 'local native S5M2 RW2 sample required')
    def test_native_rw2_preview_lens_alignment(self):
        engine = PreviewEngine()
        meta, texture = engine.preview_base(NATIVE_RW2, size='full')
        self.assertIs(meta['lens_corrected'], True)
        self.assertEqual(meta['as_shot_wb'], [588/256, 353/256])
        if PHONE_REFERENCE.is_file():
            style, tables = engine.style_pack('standard', iso=meta['iso'], source_style=meta['source_style'])
            actual = render_preview_cpu_rgb8(meta, texture, style, tables)
            with Image.open(PHONE_REFERENCE) as image:
                ref = np.asarray(ImageOps.exif_transpose(image).convert('RGB'))
            ref = cv2.resize(ref, (meta['width'], meta['height']), interpolation=cv2.INTER_AREA)
            mae = np.abs(actual.astype(np.int16) - ref).mean()
            self.assertLess(mae, 6.0)

    def test_lateral_ca_resamples_red_and_blue_around_the_green_grid(self):
        mosaic = np.broadcast_to(np.arange(16, dtype=np.uint16) * 16, (16, 16))
        crop = dict(left=2, top=2, width=8, height=8)
        ca = bytearray(64)
        ca[29] = 1
        with patch('raw_developer.preview.aberration_rates',
                   return_value=([0.125] * 1024, [-0.125] * 1024)) as rates:
            actual = _rw2_lens_quad_preview(mosaic, crop, 0, (4, 4), None, bytes(ca))
        rates.assert_called_once_with(bytes(ca), 16, 16)
        # First quad center x=2.5 (dx=-5.5): R at 8-5.5*1.125=1.8125, G at 2.5, B at 8-5.5*0.875=3.1875.
        np.testing.assert_array_equal(actual[0, 0], [29, 40, 51])
        # Zero CA must co-register R, G, and B onto the quad center without false chroma fringes.
        with patch('raw_developer.preview.aberration_rates',
                   return_value=([0.0] * 1024, [0.0] * 1024)):
            neutral = _rw2_lens_quad_preview(mosaic, crop, 0, (4, 4), None, bytes(ca))
        np.testing.assert_array_equal(neutral[0, 0], [40, 40, 40])

    @unittest.skipUnless(NEF.is_file(), 'local NEF required')
    def test_real_texture_color_parity_two_luts(self):
        engine = PreviewEngine()
        meta, base = engine.preview_base(NEF, size='thumb')
        # Select actual texture samples across the frame for the scalar oracle.
        samples = np.frombuffer(base, '<f2').reshape(-1, 4)[::1171][:48]
        meta.update(width=len(samples), height=1)
        cube = read_cube(make_cube(self.root / 'first.cube'))
        second = CubeLUT('inverted', 1-cube.values, (0, 0, 0), (1, 1, 1))
        layers = ((cube, .34), (second, .71))
        for iso, style, weight, adjustments in ((640, 'vlog', meta['style_weight'], (0, 0, 0)),
                                                 (50, 'standard', .29, (-.7, 39, -12))):
            with self.subTest(style=style):
                sm, pack = engine.style_pack(style, iso=iso)
                self.assertEqual(len(pack), 1166368)
                meta['style_weight'] = weight
                ev, temp, tint = adjustments
                result = render_preview_cpu_rgb8(meta, samples.tobytes(), sm, pack, exposure_ev=ev,
                                                 wb_temp=temp, wb_tint=tint, luts=layers)
                gamma, low, high = [read_psl1(STYLES_DIR/f'lut_{style}{s}.bin').values for s in ('', '_low', '_high')]
                correction = np.asarray(low, 'f4')*np.float32(1-weight) + np.asarray(high, 'f4')*np.float32(weight)
                tone = np.frombuffer(pack[-8192:], '<f4') if sm['tone_enabled'] else None
                brightness, wr, wb = adjustment_gains(
                    *adjustments, as_shot_wb=meta['as_shot_wb'], wb_info=meta['wb_anchors'])
                expected = []
                for row in samples:
                    bgr = tuple(round(float(v)*16383) for v in row[:3][::-1])
                    styled = cnv2_neutral(bgr, pixel_max=16383, brightness=s5m2_cnv2_brightness(brightness, meta['green_gain']),
                                          wb_r=wr, wb_b=wb, gamma=gamma, correction=correction,
                                          vlog_clip=sm['vlog_clip'], tone=tone)
                    layered = apply_layers(np.array(styled[::-1], dtype='f4')/4095, layers)
                    expected.append(np.trunc(layered*np.float32(255)))
                # The scalar oracle takes uint16 sensor codes, the wire input is half float.
                np.testing.assert_allclose(result[0].astype(int), expected, atol=1, rtol=0)

    def test_builtin_styles_and_low_iso_tones(self):
        engine = PreviewEngine()
        builtin_styles = Developer().styles()
        self.assertEqual(len(builtin_styles), 16)
        self.assertEqual({style['id'] for style in builtin_styles}, set(backend.STYLES))
        calibration = json.loads((DEFAULT_BUNDLE / PRELUT_FILE).read_text(encoding='utf-8'))
        with patch.object(backend, '_calibrated_tone', side_effect=AssertionError('framework read')), \
                patch('raw_developer.preview._sha', side_effect=AssertionError('framework hash')):
            status = engine.bundle_status()
            self.assertTrue(status['bundled'] and status['available'] and status['framework_valid'])
            self.assertEqual(status['bundle_path'], str(DEFAULT_BUNDLE))
            for iso, source_style, selected in ((50, 1, '50'), (125, 18, '64')):
                with self.subTest(iso=iso, source_style=source_style):
                    meta, packed = engine.style_pack('standard', iso=iso, source_style=source_style)
                    entry = calibration['isos'][selected]['1']
                    expected = np.asarray(tone_curve(entry['x'], entry['y']), '<f4')
                    self.assertTrue(meta['tone_enabled'])
                    self.assertEqual(packed[-8192:], expected.tobytes())

    def test_tampered_prelut_invalidates_cached_low_iso_tone(self):
        (self.root / 'photoStyleLUT').symlink_to(STYLES_DIR.parent, target_is_directory=True)
        calibration = self.root / PRELUT_FILE
        good = (DEFAULT_BUNDLE / PRELUT_FILE).read_text(encoding='utf-8')
        calibration.write_text(good, encoding='utf-8')
        engine = PreviewEngine(self.root)
        self.assertTrue(engine.bundle_status()['framework_valid'])
        self.assertTrue(engine.style_pack('standard', iso=50)[0]['tone_enabled'])

        invalid = json.loads(good)
        invalid['isos']['50']['1']['x'][0] = False
        missing = json.loads(good)
        del missing['isos']['50']['1']
        for reason, content in (('hash', good.replace(backend.FRAMEWORK_SHA, 'invalid')),
                                ('syntax', '{broken json'),
                                ('coordinates', json.dumps(invalid)),
                                ('missing entry', json.dumps(missing))):
            with self.subTest(reason=reason):
                calibration.write_text(content, encoding='utf-8')
                self.assertFalse(engine.bundle_status()['framework_valid'])
                with self.assertRaisesRegex(ValueError, 'calibration source changed'):
                    engine.style_pack('standard', iso=50)
                meta, packed = engine.style_pack('standard', iso=800)
                self.assertFalse(meta['tone_enabled'])
                self.assertEqual(packed[-8192:], np.linspace(0, 1, 2048, dtype='<f4').tobytes())

    def test_legacy_bundle_rejects_tampered_framework(self):
        (self.root / 'photoStyleLUT').symlink_to(STYLES_DIR.parent, target_is_directory=True)
        binary = self.root / backend._BINARY
        binary.parent.mkdir(parents=True)
        binary.write_bytes(b'unrecognized framework')
        engine = PreviewEngine(self.root)
        self.assertFalse(engine.bundle_status()['framework_valid'])
        with self.assertRaisesRegex(ValueError, 'calibration source changed'):
            engine.style_pack('standard', iso=50)

    def test_missing_bundle_and_style_policy(self):
        engine = PreviewEngine(self.root)
        status = engine.bundle_status()
        self.assertFalse(status['available'])
        self.assertIn(str(self.root), status['missing_reason'])
        with self.assertRaises(FileNotFoundError):
            engine.style_pack('standard')
        with self.assertRaises(ValueError):
            engine.style_pack('unknown')
        engine.set_bundle(None)
        status = engine.bundle_status()
        self.assertTrue(status['bundled'] and status['framework_valid'])
        for style in status['styles']:
            self.assertIn(style['id'], STYLE_GROUPS[style['group']])
        engine.style_pack('standard')
        engine.set_bundle(self.root)
        with self.assertRaises(FileNotFoundError):
            engine.style_pack('standard')


class StoreTests(TempCase):
    def test_legacy_lut_without_default_style_is_read_without_rewriting(self):
        cube = make_cube(self.root/'Legacy.cube')
        record = self.store.import_luts([cube])['imported'][0]
        self.assertIsNone(record.pop('default_style'))
        index = self.store.root/'lut_library.json'
        original = json.dumps([record])
        index.write_text(original, encoding='utf-8')
        self.assertIsNone(StudioStore(self.store.root).list_luts()[0]['default_style'])
        self.assertEqual(index.read_text(encoding='utf-8'), original)

    def test_resolve_lut_name(self):
        for title in ('', '  ', ' Generated by Resolve ', 'Generated by LUMIX Lab', 'CREATED BY Tool',
                      'Untitled', 'Untitled LUT', 'No Title', 'None', 'LUT', 'Default'):
            with self.subTest(title=title):
                self.assertEqual(resolve_lut_name(title, 'Filename'), 'Filename')
        for ext in ('.psd', '.psb', '.cube', '.3dl', '.tif', '.tiff', '.png', '.jpg', '.jpeg'):
            with self.subTest(ext=ext):
                self.assertEqual(resolve_lut_name(f' C100SP Plady{ext.upper()} ', 'Filename'), 'C100SP Plady')
        for title in ('交换通道', '.psd', 'Look.v2'):
            self.assertEqual(resolve_lut_name(f' {title} ', 'Filename'), title)

    def test_import_and_migrate_lut_display_names(self):
        generic = make_cube(self.root/'Resolve Look.cube', 'Generated by Resolve')
        document = make_cube(self.root/'C100SP Plady.cube', 'C100SP Plady.psd')
        custom = make_cube(self.root/'Colors.cube', '交换通道')
        library = self.store.import_luts([generic, document, custom])['imported']
        self.assertEqual([record['name'] for record in library], ['Resolve Look', 'C100SP Plady', '交换通道'])
        self.assertEqual(read_cube(document).title, 'C100SP Plady.psd')

        for record, old_name in zip(library, ['Created by Tool', 'C100SP Plady.PSD', 'Custom.psd']):
            record['name'] = old_name
        index = self.store.root/'lut_library.json'
        index.write_text(json.dumps(library), encoding='utf-8')
        reopened = StudioStore(self.store.root)
        expected = {'Resolve Look.cube': 'Resolve Look', 'C100SP Plady.cube': 'C100SP Plady',
                    'Colors.cube': 'Custom.psd'}
        with patch.object(reopened, '_save', wraps=reopened._save) as save:
            self.assertEqual({record['filename']: record['name'] for record in reopened.list_luts()}, expected)
            self.assertEqual({record['filename']: record['name'] for record in reopened.list_luts()}, expected)
            save.assert_called_once()
        self.assertEqual({record['filename']: record['name'] for record in json.loads(index.read_text())}, expected)

    def test_managed_luts_persistence_rejection_table_and_deletion(self):
        folder = self.root / 'imports'
        folder.mkdir()
        good = make_cube(folder/'Colors.CUBE')
        (folder/'bad.cube').write_text('LUT_3D_SIZE 17')
        bad = self.root/'legacy.png'
        bad.touch()
        report = self.store.import_luts([folder, good, bad])
        self.assertEqual(len(report['imported']), 1)
        record = report['imported'][0]
        self.assertEqual(report['duplicates'], [record])
        self.assertEqual([r['reason'] for r in report['rejected']],
                         ['Only LUT_3D_SIZE 33 is supported', '仅支持 .cube 格式的 33³ 3D LUT 文件'])
        lut_id = record['id']
        self.assertTrue(self.store.lut_path(lut_id).samefile(self.store.root/'luts'/record['managed_file']))
        self.store.update_lut(lut_id, name='Portrait', favorite=True)
        reopened = StudioStore(self.store.root)
        self.assertTrue(reopened.list_luts()[0]['favorite'])
        self.assertEqual(reopened.list_luts()[0]['name'], 'Portrait')
        _, table = reopened.lut_table_bytes(lut_id)
        rgba = np.frombuffer(table, '<f4').reshape(35937, 4)
        self.assertEqual(len(table), 574992)
        np.testing.assert_array_equal(rgba[:, :3], read_cube(good).values)
        self.assertTrue((rgba[:, 3] == 1).all())
        with self.assertRaises(ValueError):
            reopened.update_lut(lut_id, name='  ')
        reopened.lut_path(lut_id).unlink()
        with self.assertRaises(FileNotFoundError):
            reopened.lut_table_bytes(lut_id)
        self.assertTrue(reopened.delete_lut(lut_id))
        self.assertFalse(reopened.delete_lut(lut_id))
        self.assertTrue(good.is_file())
        with self.assertRaises(KeyError):
            reopened.lut_path(lut_id)

    def test_preset_settings_validation_and_atomic_updates(self):
        preset = self.store.save_preset(dict(name='Print', photo_style='flat', wb_tint=-15))
        self.assertEqual(preset['lut1_enabled'], True)
        for patch_data in ({'name': '  '}, {'exposure_ev': float('nan')}, {'photo_style': []}, {'wb_temp': True},
                           {'lut2_enabled': 1}, {'lut1_strength': -1}, {'noise_reduction': 101}, {'lut1_id': 4}):
            with self.assertRaises(ValueError):
                self.store.save_preset({'name': 'no', 'photo_style': 'standard', **patch_data})
        old = self.store.get_settings()
        for patch_data in ({'jpeg_quality': True}, {'jpeg_quality': 101}, {'output_dir': ''}, {'collision': 'replace'},
                           {'output_mode': 'both'}, {'lumix_bundle': 1}, {'lumix_bundle': None},
                           {'lumix_bundle': False}, {'unknown': False}):
            with self.assertRaises(ValueError):
                self.store.update_settings(patch_data)
        self.assertEqual(old, self.store.get_settings())
        with ThreadPoolExecutor(3) as pool:
            list(pool.map(self.store.update_settings, [{'collision': 'error'}, {'jpeg_quality': 80}, {'output_mode': 'rw2_only'}]))
        reopened = StudioStore(self.store.root)
        self.assertEqual(reopened.get_settings(), {**old, 'collision': 'error', 'jpeg_quality': 80, 'output_mode': 'rw2_only'})
        self.assertEqual(reopened.list_presets(), [preset])
        self.assertTrue(reopened.delete_preset(preset['id']))
        self.assertEqual(self.store.list_presets(), [])

    def test_legacy_default_bundle_migrates_on_read(self):
        path = self.store.root / 'settings.json'
        path.write_text(json.dumps({
            'lumix_bundle': '/Applications/LUMIX Lab.app/Wrapper/LUMIXLab.app',
            'jpeg_quality': 88,
        }), encoding='utf-8')
        self.assertEqual(self.store.get_settings()['lumix_bundle'], '')
        session = StudioSession(self.store)
        self.assertTrue(session.preview.bundle_status()['bundled'])
        self.assertEqual(self.store.get_settings()['jpeg_quality'], 88)


class ServerTests(TempCase):
    def setUp(self):
        super().setUp()
        self.factory = Mock()
        self.session = StudioSession(self.store, developer_factory=self.factory)
        self.server = StudioServer(self.session)
        self.server.start()
        self.addCleanup(self.server.stop)
        self.photos = [self.root/'a.nEf', self.root/'b.RW2']
        for p in self.photos:
            p.touch()

    def call(self, method, route, data=None, *, token=True, status=200, extra=None):
        conn = HTTPConnection('127.0.0.1', self.server.port, timeout=15)
        headers = {'X-Studio-Token': self.server.token} if token else {}
        try:
            conn.request(method, route, body=None if data is None else json.dumps(data),
                         headers={**headers, **(extra or {})})
            response = conn.getresponse()
            body = response.read()
            self.assertEqual(response.status, status, body[:500])
            self.assertIsNone(response.getheader('Access-Control-Allow-Origin'))
            if response.getheader('Content-Type').startswith('application/json'):
                return json.loads(body)
            return dict(response.getheaders()), body
        finally:
            conn.close()

    def test_authentication_static_and_bootstrap(self):
        for method, route in [('GET', 'bootstrap'), ('PATCH', 'settings'), ('POST', 'queue/clear'),
                              ('DELETE', 'luts/123'), ('GET', 'events')]:
            self.call(method, '/api/'+route, token=False, status=401)
        state = self.call('GET', '/api/bootstrap?token='+self.server.token, token=False)
        self.assertEqual(state['queue'], [])
        self.assertEqual(state['settings']['output_mode'], 'jpg_only')
        self.assertFalse(state['can_undo_queue'])
        self.assertIsNone(state['batch_report'])
        self.call('POST', '/api/export/start', {}, status=400)
        web = self.root/'web'
        web.mkdir()
        index = web/'index.html'
        index.write_text('<html><head></head><body></body></html>')
        with patch('studio_server.HOME', self.root):
            for filename in ('/', '/web/index.html'):
                _, body = self.call('GET', filename, token=False)
                self.assertIn(f'<meta name="studio-token" content="{self.server.token}">'.encode(), body)
            self.call('GET', '/', token=False, extra={'Host': 'example.org'}, status=403)
            self.call('GET', '/web/%2e%2e/store/settings.json', token=False, status=404)
            self.assertNotIn(self.server.token, index.read_text())

    def test_queue_and_recipe_undo_preset_scopes_and_validation(self):
        (self.root/'unknown.txt').touch()
        valid, other = collect_studio_inputs([self.root, self.photos[1]])
        self.assertEqual(valid, self.photos)
        self.assertIn(str(self.root/'unknown.txt'), other)
        added = self.call('POST', '/api/queue/import', dict(paths=list(map(str, self.photos))))['added']
        ids = [p['id'] for p in added]
        dup = self.call('POST', '/api/queue/import', dict(paths=[str(self.photos[1])]))
        self.assertEqual(dup['skipped_duplicates'], [str(self.photos[1])])
        preset = self.call('POST', '/api/presets', dict(name='Mono', photo_style='monochrome', exposure_ev=-.5))
        self.assertEqual(self.call('GET', '/api/presets'), [preset])
        for scope, ev in [('look', 0), ('full', -.5)]:
            q = self.call('POST', '/api/queue/apply-preset', dict(photo_ids=ids, preset_id=preset['id'], scope=scope))
            for p in q['queue']:
                self.assertTrue(p['customized'])
                self.assertEqual(p['recipe']['exposure_ev'], ev)
                self.assertEqual(p['recipe']['photo_style'], 'monochrome')
            self.assertEqual(self.call('POST', '/api/queue/recipes/undo')['queue'], added)
        previous = self.call('POST', '/api/queue/recipes', dict(photo_ids=ids[:1], patch={'wb_tint': 30}))['queue']
        for bad in [{'wb_tint': 200}, {'lut2_strength': True}, {'profile': 'x'}, {'photo_style': 'unknown'}]:
            self.call('POST', '/api/queue/recipes', dict(photo_ids=ids, patch=bad), status=400)
        self.call('POST', '/api/queue/recipes', dict(photo_ids=ids, patch=default_recipe(), record_undo=True))
        self.assertEqual(self.call('POST', '/api/queue/recipes/undo')['queue'], previous)
        for action, payload in [('remove', dict(photo_ids=ids[:1])), ('clear', {})]:
            q = self.call('POST', '/api/queue/'+action, payload)
            self.assertTrue(q['can_undo_queue'])
            restored = self.call('POST', '/api/queue/undo')
            self.assertEqual(restored['queue'], previous)
            self.assertFalse(restored['can_undo_queue'])
        self.call('DELETE', '/api/presets/'+preset['id'])
        self.assertEqual(self.call('GET', '/api/presets'), [])

    def test_managed_lut_default_style_patch(self):
        cube = make_cube(self.root/'Style.cube')
        record = self.call('POST', '/api/luts/import', dict(paths=[str(cube)]))['imported'][0]
        route = '/api/luts/'+record['id']
        self.assertIsNone(record['default_style'])
        updated = self.call('PATCH', route, dict(default_style='natural', favorite=True))
        self.assertEqual(updated['default_style'], 'natural')
        self.assertEqual(StudioStore(self.store.root).list_luts(), [updated])
        renamed = self.call('PATCH', route, dict(name='Portrait'))
        self.assertEqual(renamed['default_style'], 'natural')
        for invalid in ('unknown', 1, False, [], {}):
            with self.subTest(invalid=invalid):
                err = self.call('PATCH', route, dict(default_style=invalid, name='Rejected'), status=400)
                self.assertEqual(err['error'], 'Unknown default_style')
        self.assertEqual(self.call('GET', '/api/luts'), [renamed])
        for clear in ('', None):
            with self.subTest(clear=clear):
                self.call('PATCH', route, dict(default_style='natural'))
                self.assertIsNone(self.call('PATCH', route, dict(default_style=clear))['default_style'])
                self.assertIsNone(StudioStore(self.store.root).list_luts()[0]['default_style'])

    def test_managed_table_and_deleted_lut_undo_references(self):
        cube = make_cube(self.root/'test.cube')
        record = self.call('POST', '/api/luts/import', dict(paths=[str(cube)]))['imported'][0]
        route = '/api/luts/'+record['id']
        renamed = self.call('PATCH', route, dict(name='Test', favorite=True))
        self.assertEqual(self.call('GET', '/api/luts'), [renamed])
        headers, data = self.call('GET', route+'/table')
        self.assertEqual(len(data), 574992)
        np.testing.assert_allclose(list(map(float, headers['X-Domain-Min'].split(','))), [0, .1, 0])
        self.assertEqual(headers['Content-Type'], 'application/octet-stream')
        ids = [p['id'] for p in self.session.import_paths(self.photos)['added']]
        self.session.update_recipes(ids, {'lut2_id': record['id']})
        self.session.update_recipes(ids, {'exposure_ev': .5}, record_undo=True)
        self.session.remove_photos(ids[:1])
        self.call('DELETE', route)
        self.assertEqual(self.call('GET', '/api/luts'), [])
        for q in (self.session.undo_queue(), self.session.undo_recipes()):
            for p in q['queue']:
                self.assertIsNone(p['recipe']['lut2_id'])
        self.assertTrue(cube.is_file())

    @unittest.skipUnless(NEF.is_file(), 'local NEF required')
    def test_binary_streams_settings_and_missing_resources(self):
        photo = self.session.import_paths([NEF])['added'][0]
        path = '/api/photo/'+photo['id']
        headers, data = self.call('GET', path+'/preview?profile=daylight&size=thumb')
        self.assertEqual(len(data), int(headers['X-Width'])*int(headers['X-Height'])*8)
        self.assertEqual(headers['X-Source-Kind'], 'nef')
        self.assertEqual(headers['X-Output-Height'], '6000')
        meta = self.call('GET', path+'/meta?profile=daylight')
        self.assertEqual(meta['exif']['iso'], 640)
        self.assertEqual(headers['X-As-Shot-Wb'], ','.join(f'{v:.10g}' for v in meta['as_shot_wb']))
        self.assertEqual(headers['X-As-Shot-Kelvin'], f"{meta['as_shot_kelvin']:.6f}")
        self.assertEqual(headers['X-As-Shot-Dbb'], f"{meta['as_shot_dbb']:.8f}")
        self.assertEqual(headers['X-Wb-Anchors'], ','.join(f'{v:.10g}' for v in meta['wb_anchors']))
        headers, data = self.call('GET', '/api/style/vlog/pack?iso=400&source_style=1')
        self.assertEqual(len(data), 1166368)
        self.assertEqual(headers['X-Vlog-Clip'], '3400')
        self.assertEqual(headers['X-Tone-Enabled'], '0')
        response = self.call('PATCH', '/api/settings', dict(lumix_bundle=str(self.root/'absent')))
        self.assertFalse(response['bundle']['available'])
        self.assertEqual(self.call('GET', '/api/settings'), response['settings'])
        self.call('POST', '/api/export/start', dict(output_dir=str(self.root/'out')), status=400)
        self.call('GET', '/api/style/vlog/pack', status=404)
        self.assertFalse(self.session.export_state['running'])

    def test_bundle_reset_restores_builtin_style_endpoint(self):
        for reset in ('', ' \t '):
            with self.subTest(reset=reset):
                missing = str(self.root / 'absent')
                response = self.call('PATCH', '/api/settings', {'lumix_bundle': f' {missing} '})
                self.assertEqual(response['settings']['lumix_bundle'], missing)
                self.assertFalse(response['bundle']['available'])
                self.assertFalse(response['bundle']['bundled'])
                response = self.call('PATCH', '/api/settings', {'lumix_bundle': reset})
                self.assertEqual(response['settings']['lumix_bundle'], '')
                self.assertEqual(self.call('GET', '/api/settings'), response['settings'])
                bundle = response['bundle']
                self.assertTrue(bundle['bundled'] and bundle['available'] and bundle['framework_valid'])
                self.assertEqual(len(bundle['styles']), 16)
                headers, _ = self.call('GET', '/api/style/standard/pack?iso=50')
                self.assertEqual(headers['X-Tone-Enabled'], '1')

    def test_stop_after_current_photo_sse_and_reveal(self):
        ids = [p['id'] for p in self.session.import_paths(self.photos)['added']]
        self.session.update_recipes(ids, dict(wb_temp=27, exposure_ev=-1, sharpness=40))
        entered, release = threading.Event(), threading.Event()
        def render(source, out, options, **kw):
            self.assertEqual(options.wb_temp, 27)
            self.assertEqual(options.jpeg_quality, 79)
            self.assertEqual(kw['collision'], 'rename')
            kw['progress']('编码 RW2')
            entered.set()
            if not release.wait(8):
                raise RuntimeError('Test worker timed out')
            result = out/'rendered.RW2'
            result.touch()
            return dict(output=str(result), rw2_output=str(result))
        self.factory.return_value.render_file.side_effect = render
        conn = HTTPConnection('127.0.0.1', self.server.port, timeout=10)
        self.addCleanup(conn.close)
        conn.request('GET', '/api/events?token='+self.server.token)
        stream = conn.getresponse()
        self.addCleanup(stream.close)
        self.assertEqual(stream.getheader('Content-Type'), 'text/event-stream')
        self.assertEqual(stream.readline(), b': connected\n')
        self.assertEqual(stream.readline(), b'\n')
        out = self.root/'new'/'out'
        try:
            start = self.call('POST', '/api/export/start', dict(output_dir=str(out), output_mode='rw2_only', jpeg_quality=79))
            self.assertTrue(start['export_state']['running'])
            self.assertTrue(entered.wait(5))
            for path, payload in [('export/start', {}), ('queue/clear', {}), ('queue/remove', {'photo_ids': ids}),
                                  ('queue/recipes', {'photo_ids': ids, 'patch': {}})]:
                self.call('POST', '/api/'+path, payload, status=409)
            self.assertTrue(self.call('POST', '/api/export/stop')['export_state']['stopping'])
            self.assertTrue(self.session.export_state['running'])
        finally:
            release.set()
        events = []
        while True:
            line = stream.readline().decode()
            self.assertTrue(line)
            if line.startswith('event:'):
                event = line[7:].strip()
                events.append(event)
                payload = json.loads(stream.readline()[6:])
                if event == 'photo_stage':
                    self.assertEqual(payload['progress'], .43/2)
                if event == 'export_finished':
                    break
        self.assertEqual(events, ['export_started', 'photo_stage', 'export_stopping',
                                  'photo_result', 'photo_result', 'export_finished'])
        status = self.call('GET', '/api/export/status')
        report = status['batch_report']
        self.assertFalse(status['export_state']['running'])
        self.assertEqual(report['outcome'], 'stopped')
        self.assertEqual([p['status'] for p in report['items']], ['success', 'stopped'])
        self.assertRegex(report['started_at'], r'^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d$')
        self.factory.return_value.render_file.assert_called_once()
        with patch('studio_server.open_path') as opened:
            self.call('POST', '/api/os/reveal', dict(path=str(out/'rendered.RW2')))
            opened.assert_called_once_with(out/'rendered.RW2')
            self.call('POST', '/api/os/reveal', dict(path=str(self.root)), status=403)

    def test_failed_item_continues_and_selected_export_passes_recipe(self):
        ids = [p['id'] for p in self.session.import_paths(self.photos)['added']]
        cube = make_cube(self.root/'one.cube')
        lut = self.store.import_luts([cube])['imported'][0]['id']
        self.session.update_recipes(ids, dict(photo_style='flat', lut1_id=lut, lut1_enabled=False,
                                             lut2_id=lut, lut2_strength=.3, noise_reduction=34, profile='lowlight'))
        render = self.factory.return_value.render_file
        render.side_effect = [OSError('disk full'), dict(output='ok')]
        with patch.object(self.session.preview, 'bundle_status', return_value={'available': True, 'styles': [{'id': 'flat'}]}):
            self.session.start_export(dict(output_dir=str(self.root), photo_ids=ids))
            self.session.worker.join(5)
            report = self.session.export_status()['batch_report']
            self.assertEqual(report['counts'], dict(total=2, failed=1, success=1, stopped=0))
            self.assertEqual(report['items'][0]['error'], 'disk full')
            self.assertEqual(render.call_args.kwargs['profile'], 'lowlight')
            opts = render.call_args.args[2]
            self.assertEqual(opts.noise_reduction, 34)
            self.assertEqual([layer.strength for layer in opts.luts], [.3])
            render.side_effect = None
            render.return_value = dict(output='ok')
            self.session.start_export(dict(output_dir=str(self.root), photo_ids=ids[1:]))
            self.session.worker.join(5)
            report = self.session.batch_report
            self.assertEqual(report['outcome'], 'completed')
            self.assertEqual([p['photo_id'] for p in report['items']], ids[1:])
            self.store.lut_path(lut).unlink()
            with self.assertRaises(FileNotFoundError):
                self.session.start_export(dict(output_dir=str(self.root)))


if __name__ == '__main__':
    unittest.main()
