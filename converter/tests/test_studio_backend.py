"""Studio wire formats, RAW color parity, publication and session lifecycle."""
from base64 import b64decode
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, nullcontext
from dataclasses import replace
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

import numpy as np
from PIL import Image

import converter
import raw_converter
from workflow import PhotoWorkflow
from raw_developer import rw2_reader
from raw_developer.cameras import s5m2
from raw_developer.cameras.s5m2 import STYLE_GROUPS, S5M2CameraProfile, PRELUT_FILE
from jpeg_export import export_jpeg
from raw_developer import Developer, RenderOptions, adjustment_gains, backend
from raw_developer.backend import DEFAULT_BUNDLE, _validate_options
from raw_developer.cube_lut import CubeLUT, apply_layers, read_cube
from raw_developer.preview import (PreviewEngine, _orient_array,
                                   _rw2_lens_quad_preview, render_preview_cpu_rgb8)
from raw_developer.reference_cnv2 import cnv2_neutral
from raw_developer.reference_raw_state import s5m2_cnv2_brightness
from raw_developer.reference_style import read_psl1
from raw_developer.reference_tone import tone_curve
from raw_developer.reference_wb import DEFAULT_S5M2_AS_SHOT_WB, s5m2_wb_calc
from studio_server import JPEG_STAGES, MAX_HISTORY, StudioServer, StudioSession, collect_studio_inputs, default_recipe
from studio_store import StudioStore, resolve_lut_name

STYLES_DIR = DEFAULT_BUNDLE / 'photoStyleLUT/S5M2'
NATIVE_RW2 = converter.HOME.parent / 'Samples/rw2/daylight/iso800.rw2'
DAYLIGHT_NEF = converter.HOME.parent / 'Samples/nef/daylight/iso800.nef'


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

    def test_render_packs_adjustments_and_audits_effective_gains(self):
        from raw_developer import backend

        source = self.root/'tiny.RW2'
        source.write_bytes(b'fixture')
        tags = {0x110: 'DC-S5M2', 0x37: 800, 0x11c: 360, 29: 512,
                36: 512, 37: 320, 38: 448, 24: 256, 25: 256, 26: 256,
                14: 16383, 15: 16383, 16: 16383}
        metadata = dict(sha256=backend._sha(source),
                        root_ifd={f'0x{tag:04x} field': dict(value=value) for tag, value in tags.items()})
        self.stack.enter_context(patch.object(rw2_reader, 'inspect', return_value=metadata))
        self.stack.enter_context(patch.object(rw2_reader, 'run_tool', return_value=SimpleNamespace(
            returncode=0, stdout='[{"PhotoStyle":1}]')))
        raw = SimpleNamespace(raw_pattern=np.array([[0, 1], [3, 2]]), color_desc=b'RGBG',
                              raw_image=np.zeros((4, 4), np.uint16), sizes=Mock())
        raw.sizes = SimpleNamespace(crop_width=4, crop_height=4, crop_left_margin=0, crop_top_margin=0)
        self.stack.enter_context(patch.object(rw2_reader.rawpy, 'imread', return_value=nullcontext(raw)))
        developer = Developer(self.root)
        self.stack.enter_context(patch.object(developer, '_runner', return_value='test-runner'))
        for file in S5M2CameraProfile().style_paths(self.root, 'standard'):
            file.parent.mkdir(parents=True, exist_ok=True)
            file.touch()
        cube = SimpleNamespace(kind=1, values=np.zeros(33**3*3, 'f4'))
        self.stack.enter_context(patch.object(backend, 'read_psl1',
            side_effect=[SimpleNamespace(kind=0, values=np.zeros(2048, 'f4')), cube, cube]))
        observed = []
        def runner(argv, **kwargs):
            working = Path(argv[2])
            observed.extend(struct.unpack_from('<3f', (working/'color').read_bytes()))
            (working/'lut_out').write_bytes(bytes(4*4*3))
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
        engine = PhotoWorkflow()
        with patch.object(engine.converter_registry.list_sources()[0], 'read_metadata', return_value=fields), \
             patch.object(rawpy, 'imread', side_effect=open_raw) as reads, \
             patch.object(converter, 'metadata', return_value=fields), \
             patch.object(converter, 'assemble', wraps=converter.assemble) as assemble:
            out, report = converter.convert(source, self.root, include_previews=False)
            self.assertEqual(reads.call_count, 2)  # One source open and one final-file verification.
            self.assertEqual(assemble.call_count, 1)
            self.assertEqual(assemble.call_args.args[2].size, (16, 16))
            self.assertEqual(report['decoded_samples'], 24080064)
            before, a = engine.preview_base(source)
            after, b = engine.preview_base(out)
        self.assertEqual(a, b)
        geometry = converter.crop_geometry(raw.sizes, raw.raw_image_visible.shape)
        with patch.object(rawpy, 'imread', side_effect=open_raw), \
             patch.object(engine.converter_registry.list_sources()[0], 'read_metadata', return_value=fields):
            def mapped():
                return raw_converter.convert_to_frame(source, registry=engine.converter_registry, region='active_crop').mosaic
            native = mapped()
            with patch('raw_converter.mappers.dual_illuminant_matrix.encoder_path', return_value=self.root/'absent'):
                np.testing.assert_array_equal(native, mapped())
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

    @unittest.skipUnless(DAYLIGHT_NEF.is_file(), 'local daylight NEF sample required')
    def test_real_nef_timing_cache_and_metadata(self):
        engine = PhotoWorkflow(max_full_cache=1, max_thumb_cache=1)
        invalid = self.root / 'invalid.NEF'
        invalid.write_bytes(b'not a valid nef file')
        with patch('raw_converter.probe_source', wraps=raw_converter.probe_source) as metadata:
            start = time.perf_counter()
            summary = engine.inspect_photo_meta(DAYLIGHT_NEF)
            meta, full = engine.preview_base(DAYLIGHT_NEF)
            elapsed = time.perf_counter()-start
            with ThreadPoolExecutor(4) as pool:
                hits = list(pool.map(lambda _: engine.preview_base(DAYLIGHT_NEF), range(4)))
            self.assertTrue(all(hit[1] is full for hit in hits))
            self.assertEqual({k: summary[k] for k in meta['exif']}, meta['exif'])
            meta['exif']['iso'] = -1
            self.assertEqual(engine.inspect_photo_meta(DAYLIGHT_NEF)['iso'], 800)
            thumb, small = engine.preview_base(DAYLIGHT_NEF, size='thumb')
            self.assertEqual(metadata.call_count, 1)
        self.assertEqual((meta['width'], meta['height'], meta['orientation']), (1536, 1024, 1))
        self.assertEqual(meta['output_size'], [6000, 4000])
        self.assertEqual(thumb['width'], 340)
        self.assertEqual(len(small), 340*thumb['height']*8)
        rgba = np.frombuffer(full, '<f2').reshape(1024, 1536, 4)
        self.assertTrue(np.isfinite(rgba).all())
        self.assertTrue((rgba[..., 3] == 1).all())
        self.assertGreater(rgba[..., :3].max(), 0.5)
        print(f'\nDaylight RAW metadata + full preview: {elapsed:.3f}s, cache reused the original texture.')
        for args in ({'profile': 'bad'}, {'size': 'tiny'}):
            with self.assertRaises(ValueError):
                engine.preview_base(DAYLIGHT_NEF, **args)
        with self.assertRaises(ValueError):
            engine.preview_base(invalid)

    @unittest.skipUnless(NATIVE_RW2.is_file(), 'local native S5M2 RW2 sample required')
    def test_real_rw2(self):
        engine = PhotoWorkflow()
        with patch('raw_developer.rw2_reader.inspect', wraps=__import__(
                'raw_developer.inspect_raw_metadata', fromlist=['inspect']).inspect) as inspect_raw:
            exif = engine.inspect_photo_meta(NATIVE_RW2)
            meta, texture = engine.preview_base(NATIVE_RW2, size='thumb')
            self.assertEqual(inspect_raw.call_count, 1)
        self.assertEqual(exif['camera'], 'DC-S5M2')
        self.assertEqual(meta['source_style'], 1)
        self.assertEqual(meta['source_kind'], 'rw2')
        self.assertEqual(len(texture), meta['width']*meta['height']*8)

    @unittest.skipUnless(NATIVE_RW2.is_file(), 'local native S5M2 RW2 sample required')
    def test_native_rw2_preview_lens_alignment(self):
        engine = PhotoWorkflow()
        meta, texture = engine.preview_base(NATIVE_RW2, size='full')
        self.assertIs(meta['lens_corrected'], True)
        self.assertEqual(meta['as_shot_wb'], [588/256, 353/256])

    def test_lateral_ca_resamples_red_and_blue_around_the_green_grid(self):
        mosaic = np.broadcast_to(np.arange(16, dtype=np.uint16) * 16, (16, 16))
        crop = dict(left=2, top=2, width=8, height=8)
        ca = bytearray(64)
        ca[29] = 1
        meta = SimpleNamespace(width=16, height=16, lens=SimpleNamespace(
            distortion_blob=None, aberration_blob=bytes(ca), correction_allowed=True))
        with patch.object(s5m2, 'aberration_rates', return_value=([0.125] * 1024, [-0.125] * 1024)) as decode:
            dist, rates = S5M2CameraProfile().lens_corrections(meta)
        decode.assert_called_once_with(bytes(ca), 16, 16)
        actual = _rw2_lens_quad_preview(mosaic, crop, 0, (4, 4), dist, rates)
        # First quad center x=2.5 (dx=-5.5): R at 8-5.5*1.125=1.8125, G at 2.5, B at 8-5.5*0.875=3.1875.
        np.testing.assert_array_equal(actual[0, 0], [29, 40, 51])
        # Zero CA must co-register R, G, and B onto the quad center without false chroma fringes.
        neutral = _rw2_lens_quad_preview(mosaic, crop, 0, (4, 4), None, ([0.] * 1024, [0.] * 1024))
        np.testing.assert_array_equal(neutral[0, 0], [40, 40, 40])

    @unittest.skipUnless(DAYLIGHT_NEF.is_file(), 'local daylight NEF sample required')
    def test_real_texture_color_parity_two_luts(self):
        engine = PhotoWorkflow()
        meta, base = engine.preview_base(DAYLIGHT_NEF, size='thumb')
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
        self.assertEqual({style['id'] for style in builtin_styles}, set(s5m2.STYLES))
        calibration = json.loads((DEFAULT_BUNDLE / PRELUT_FILE).read_text(encoding='utf-8'))
        with patch('raw_developer.cameras.s5m2._calibrated_tone', side_effect=AssertionError('framework read')), \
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
        for reason, content in (('hash', good.replace(s5m2.FRAMEWORK_SHA, 'invalid')),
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
        binary = self.root / s5m2._BINARY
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
    def test_numeric_cube_rows_and_strict_fallback(self):
        path = self.root / 'chart.cube'
        header = 'TITLE "A # chart"\nLUT_3D_SIZE 33\nDOMAIN_MIN -1 0 0\n'
        body = '1.25e-2 -0.2 2.5 # RGB\n' * (33**3 - 1)
        path.write_text(header + body + '0.5 1 0\n', encoding='utf-8-sig')
        cube = read_cube(path)
        self.assertFalse(cube.values.flags.writeable)
        self.assertEqual(cube.title, 'A # chart')
        np.testing.assert_array_equal(cube.values[0], np.float32([.0125, -.2, 2.5]))
        np.testing.assert_array_equal(cube.values[-1], [.5, 1, 0])
        path.write_text(header + '"0.5" 1 0\n' + body)
        np.testing.assert_array_equal(read_cube(path).values[0], [.5, 1, 0])
        for row, reason in [('0 1', 'expected RGB data'), ('TITLE "late"', 'late header'),
                            ('NaN 1 0', 'finite float32'), ('1e40 1 0', 'finite float32')]:
            with self.subTest(row=row), self.assertRaisesRegex(ValueError, reason):
                path.write_text(header + '0 1 0\n' + row + '\n' + body.split('\n', 1)[1])
                read_cube(path)
        path.write_text(header + '0 1 0\n')
        with self.assertRaisesRegex(ValueError, 'exactly 35937'):
            read_cube(path)

    def test_lut_preview_cache_reuse_repair_and_removal(self):
        lut = self.store.import_luts([make_cube(self.root/'look.cube')])['imported'][0]
        path = self.store.lut_path(lut['id'])
        cache = path.with_suffix('.rgba32f')
        def table():
            return StudioStore(self.store.root).lut_table_bytes(lut['id'])[1]

        with patch('studio_store.read_cube', side_effect=AssertionError('reparsed imported LUT')):
            expected = table()
        data = cache.read_bytes()
        cache.write_bytes(data[:-1] + bytes([data[-1] ^ 1]))
        self.assertEqual(table(), expected)
        self.assertEqual(cache.read_bytes(), data)
        cache.unlink()
        with patch('studio_store.NamedTemporaryFile', side_effect=OSError('read only')):
            self.assertEqual(table(), expected)
        self.assertFalse(cache.exists())
        self.assertEqual(table(), expected)
        path.write_text('LUT_3D_SIZE 33\n' + '0 0 0\n' * 33**3)
        self.assertNotEqual(table(), expected)
        self.store.delete_lut(lut['id'])
        self.assertFalse(cache.exists())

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
                           {'default_target_model': 123}, {'default_target_model': ' '}, {'output_mode': 'both'}, {'lumix_bundle': 1}, {'lumix_bundle': None},
                           {'lumix_bundle': False}, {'unknown': False}):
            with self.assertRaises(ValueError):
                self.store.update_settings(patch_data)
        self.assertEqual(old, self.store.get_settings())
        self.store._save('settings', {**old, 'collision': 'error'})
        self.assertNotIn('collision', self.store.get_settings())
        with ThreadPoolExecutor(3) as pool:
            list(pool.map(self.store.update_settings, [{'output_dir': str(self.root)}, {'jpeg_quality': 80}, {'output_mode': 'rw2_only'}]))
        reopened = StudioStore(self.store.root)
        self.assertEqual(reopened.get_settings(), {**old, 'output_dir': str(self.root), 'jpeg_quality': 80, 'output_mode': 'rw2_only'})
        self.assertEqual(reopened.list_presets(), [preset])
        self.assertTrue(reopened.delete_preset(preset['id']))
        self.assertEqual(self.store.list_presets(), [])

    def test_non_destructive_brand_migration(self):
        with patch.object(Path, 'home', return_value=self.root):
            legacy = StudioStore(self.root/'Library/Application Support/Zf2Lumix')
            lut = legacy.import_luts([make_cube(self.root/'look.cube')])['imported'][0]
            preset = legacy.save_preset(dict(name='Look', photo_style='natural', lut1_id=lut['id']))
            old_output = self.root/'Pictures/Zf2Lumix'
            legacy.update_settings(dict(output_dir=str(old_output), jpeg_quality=88))
            before = {p.relative_to(legacy.root): p.read_bytes() for p in legacy.root.rglob('*') if p.is_file()}
            root = legacy.root.with_name('Lumet')
            root.mkdir()
            migrated = StudioStore()
            self.assertEqual(migrated.root, root)
            self.assertEqual(migrated.get_settings()['output_dir'], str(self.root/'Pictures/Lumet'))
            self.assertEqual(json.loads((root/'settings.json').read_bytes())['jpeg_quality'], 88)
            self.assertEqual(migrated.list_presets(), [preset])
            self.assertEqual(migrated.list_luts(), [lut])
            self.assertEqual(migrated.lut_path(lut['id']).read_bytes(), legacy.lut_path(lut['id']).read_bytes())
            custom = str(self.root/'custom output')
            migrated.update_settings(dict(output_dir=custom))
            self.assertEqual(StudioStore().get_settings()['output_dir'], custom)
            self.assertEqual(before, {p.relative_to(legacy.root): p.read_bytes() for p in legacy.root.rglob('*') if p.is_file()})
            self.assertEqual(StudioStore(self.root/'isolated').list_presets(), [])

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
        workflow = PhotoWorkflow()
        self.process = self.enterContext(patch.object(workflow, 'process_file'))
        self.session = StudioSession(self.store, workflow=workflow)
        self.server = StudioServer(self.session)
        self.server.start()
        self.addCleanup(self.server.stop)
        self.photos = [self.root/'a.nEf', self.root/'b.RW2']
        for p in self.photos:
            p.touch()
        inspect = workflow.inspect_photo_meta
        def fixture_meta(path, **kwargs):
            if path == self.photos[0]:
                return dict(source_camera='nikon_zf', camera='NIKON Z f')
            if path == self.photos[1]:
                return dict(camera_model='DC-S5M2', camera='DC-S5M2')
            return inspect(path, **kwargs)
        self.enterContext(patch.object(workflow, 'inspect_photo_meta', side_effect=fixture_meta))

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
        self.assertEqual(state['capabilities']['default_target_model'], 'DC-S5M2')
        self.assertIn('camera_matrix', state['capabilities']['developer_models']['DC-S5M2']['wb_calibration'])
        self.assertEqual(state['queue'], [])
        self.assertEqual(state['settings']['output_mode'], 'jpg_only')
        self.assertFalse(state['can_undo_queue'])
        self.assertFalse(state['can_undo'])
        self.assertFalse(state['can_redo'])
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

    def test_incremental_import_keeps_order_and_one_undo_step(self):
        files = [self.root/f'photo-{i:02}.nef' for i in range(26)]
        for path in files:
            path.touch()
        client = self.session.subscribe()
        self.addCleanup(self.session.unsubscribe, client)
        flow = self.session.workflow
        with patch.object(flow, 'prime_metadata') as prime, patch.object(flow, 'inspect_photo_meta',
                return_value=dict(source_camera='nikon_zf', camera='NIKON Z f')):
            result = self.session.import_paths(files)
        self.assertEqual([c.args[0] for c in prime.call_args_list], [files[:4], files[4:]])
        event, progress = client.get_nowait()
        self.assertEqual(event, 'import_progress')
        self.assertEqual(progress, dict(added=result['added'][:4], first=True))
        self.assertEqual([p['path'] for p in result['queue']], list(map(str, files)))
        self.assertEqual(self.session.undo_history()['queue'], [])

    def test_import_checks_exact_exif_and_continues_after_rejections(self):
        # ExifTool reads real TIFF EXIF tags, independently of the filename.
        def nef(name, model):
            path = self.root/name
            tags = Image.Exif()
            if model:
                tags[272] = model
            tags[34855] = 800
            Image.new('L', (2, 2)).save(path, format='TIFF', exif=tags)
            return path

        unknown = nef('unknown.NEF', 'NIKON Z 8')
        missing = nef('missing.NEF', '')
        valid = nef('registered.NEF', 'NIKON Z f')
        rw2 = self.root/'unregistered.RW2'
        model = b'DC-UNREGISTERED\0'
        rw2.write_bytes(struct.pack('<4sIHHHII', b'IIU\0', 8, 1, 0x110, 2, len(model), 22) + model)
        corrupt = self.root/'corrupt.RW2'
        corrupt.touch()
        text = self.root/'unsupported.txt'
        text.touch()
        errors = [unknown, missing, rw2, corrupt, text]
        result = self.call('POST', '/api/queue/import', dict(paths=[str(p) for p in [*errors, valid]]))
        self.assertEqual(result['unsupported'], [str(text), *map(str, errors[:-1])])
        reasons = {item['name']: item['reason'] for item in result['rejected']}
        self.assertEqual({item['path'] for item in result['rejected']}, set(map(str, errors)))
        self.assertEqual(reasons[unknown.name], '不支持的源相机机型：NIKON Z 8（当前未注册该机型的转换配置）')
        self.assertEqual(reasons[missing.name], '无法从 EXIF 识别源相机机型，当前不支持此 RAW 文件')
        self.assertEqual(reasons[rw2.name], '不支持的松下机身：DC-UNREGISTERED')
        self.assertEqual(reasons[text.name], '不支持的文件格式（.txt）')
        self.assertTrue(reasons[corrupt.name])
        photo, = result['added']
        self.assertEqual((photo['detected_camera'], photo['detected_source_camera'], photo['recipe']['source_camera']),
                         ('NIKON Z f', 'nikon_zf', 'nikon_zf'))

    def test_manual_route_preview_export_and_mixed_queue_undo(self):
        from raw_converter.sources.nikon_zf import NikonZfAdapter
        from raw_converter.targets.s5m2 import S5M2Rw2Writer

        class OtherSource(NikonZfAdapter):
            source_id = 'second_nef'
            def matches_metadata(self, exif):
                return exif.get('Model') == 'Second body'

        class OtherTarget(S5M2CameraProfile):
            model_id = 'DC-TEST'

        flow = self.session.workflow
        reg = flow.converter_registry
        other = OtherSource()
        reg.register_source(other)
        target = S5M2Rw2Writer()
        target.spec = replace(target.spec, model_id=OtherTarget.model_id)
        reg.register_target(target)
        flow.developer_registry.register(OtherTarget())
        fields = dict(Model='NIKON Z f', ISO=800, Orientation=1)
        self.enterContext(patch.object(NikonZfAdapter, 'read_metadata', return_value=fields))
        self.assertFalse(other.matches_metadata(fields))
        source = self.root/'tiny.NEF'
        source.touch()
        raw = SimpleNamespace(white_level=4095, raw_pattern=np.array([[0, 1], [3, 2]]),
            camera_whitebalance=[2., 1., 1.25, 1.], black_level_per_channel=[240]*4,
            rgb_xyz_matrix=target.spec.xyz_to_cam, raw_image_visible=np.arange(1024, dtype=np.uint16).reshape(32,32),
            sizes=SimpleNamespace(width=32, height=32, left_margin=0, top_margin=0,
                                  crop_left_margin=0, crop_top_margin=0, crop_width=32, crop_height=32, pixel_aspect=1))
        self.enterContext(patch('rawpy.imread', return_value=nullcontext(raw)))
        self.session.settings(dict(default_target_model=OtherTarget.model_id))
        photo, native = self.session.import_paths([source, self.photos[1]])['added']
        self.assertEqual(photo['recipe']['target_model'], OtherTarget.model_id)
        ids = [photo['id'], native['id']]
        self.assertEqual(flow.inspect_photo_meta(source, source_camera=other.source_id)['source_camera'], other.source_id)
        endpoint = '/api/photo/'+photo['id']
        headers, first = self.call('GET', endpoint+'/preview?size=thumb')
        self.assertEqual(headers['X-Source-Camera'], 'nikon_zf')
        self.assertEqual(json.loads(b64decode(headers['X-Photo-Info']))['source_camera'], 'nikon_zf')
        override = {**photo['recipe'], 'source_camera': other.source_id}
        changed, unchanged = self.session.update_recipes(ids, override, record_undo=True)['queue']
        self.assertEqual(changed['source_camera'], other.source_id)
        self.assertEqual(changed['detected_source_camera'], 'nikon_zf')
        self.assertEqual(unchanged, native)
        self.assertIsNone(native['recipe']['source_camera'])
        self.assertEqual(native['recipe']['target_model'], 'DC-S5M2')
        headers, second = self.call('GET', endpoint+'/preview?size=thumb')
        self.assertEqual((headers['X-Source-Camera'], headers['X-Pair-Tier'], headers['X-Strategy']),
                         (other.source_id, 'pcs', 'pcs_matrix'))
        self.assertNotEqual(first, second)
        detail = self.call('GET', endpoint+'/meta')
        self.assertTrue(detail['source_camera_overridden'])
        self.assertEqual((detail['source_camera'], detail['strategy'], detail['pair_tier'], detail['calibration_quality']),
                         (other.source_id, 'pcs_matrix', 'pcs', 'pcs_libraw_fallback'))
        headers, restored = self.call('GET', endpoint+'/preview?size=thumb&source_camera=nikon_zf')
        self.assertEqual((headers['X-Source-Camera'], restored), ('nikon_zf', first))
        self.assertEqual(self.call('GET', endpoint+'/meta?source_camera=nikon_zf')['pair_tier'], 'sensor_family_pair')
        with self.assertRaisesRegex(ValueError, 'Unknown source_camera'):
            self.session.update_recipes(ids, dict(source_camera='unknown'))
        self.assertEqual(self.session.update_recipes(ids, dict(source_camera=None))['queue'][0], changed)
        self.process.side_effect = PhotoWorkflow.process_file.__get__(flow)
        with patch.object(raw_converter, 'convert_to_rw2', return_value=(self.root/'out.RW2', {})) as convert:
            self.session.start_export(dict(output_dir=str(self.root), output_mode='rw2_only'))
            self.session.worker.join(5)
        self.assertEqual(self.session.batch_report['counts']['success'], 2)
        self.assertEqual(convert.call_args.args[2].source_camera, other.source_id)
        self.assertEqual([c.kwargs['source_camera'] for c in self.process.call_args_list], [other.source_id, None])
        self.assertEqual(self.session.undo_recipes()['queue'], [photo, native])
        self.assertEqual(self.call('POST', '/api/history/undo')['queue'], [changed, native])
        self.assertEqual(self.call('POST', '/api/history/undo')['queue'], [photo, native])
        self.assertEqual(self.call('POST', '/api/history/redo')['queue'], [changed, native])

    def test_multi_step_recipe_history_and_new_branch(self):
        initial = self.session.import_paths(self.photos[:1])['queue']
        ids = [initial[0]['id']]
        snapshots = [initial]
        for patch_data in [{'exposure_ev': .5}, {'photo_style': 'monochrome'}, initial[0]['default_recipe']]:
            result = self.call('POST', '/api/queue/recipes', dict(photo_ids=ids, patch=patch_data))
            self.assertTrue(result['can_undo'])
            self.assertFalse(result['can_redo'])
            snapshots.append(result['queue'])
        self.assertEqual(snapshots[-1], initial)
        for expected in reversed(snapshots[:-1]):
            restored = self.call('POST', '/api/history/undo')
            self.assertEqual(restored['queue'], expected)
            self.assertTrue(restored['can_redo'])
        for expected in snapshots[1:]:
            self.assertEqual(self.call('POST', '/api/history/redo')['queue'], expected)
        self.assertFalse(self.call('POST', '/api/history/redo')['can_redo'])
        self.assertTrue(self.call('POST', '/api/history/undo')['can_redo'])
        branch = self.call('POST', '/api/queue/recipes', dict(photo_ids=ids, patch={'wb_tint': 40}))
        self.assertFalse(branch['can_redo'])
        self.assertEqual(self.call('POST', '/api/history/redo')['queue'], branch['queue'])

    def test_no_op_recipe_edit_does_not_change_history(self):
        photo = self.session.import_paths(self.photos[:1])['added'][0]
        ids = [photo['id']]
        self.call('POST', '/api/queue/recipes', dict(photo_ids=ids, patch={'exposure_ev': .5}))
        self.call('POST', '/api/queue/recipes', dict(photo_ids=ids, patch={'exposure_ev': .5}))
        self.assertEqual(self.call('POST', '/api/history/undo')['queue'], [photo])
        no_op = self.call('POST', '/api/queue/recipes', dict(photo_ids=ids, patch={'exposure_ev': 0}, record_undo=True))
        self.assertTrue(no_op['can_redo'])
        self.assertTrue(no_op['can_undo_recipes'])
        self.assertTrue(self.call('POST', '/api/queue/recipes/undo')['can_redo'])
        self.assertEqual(self.call('POST', '/api/history/redo')['queue'][0]['recipe']['exposure_ev'], .5)

    def test_queue_history_import_remove_and_clear(self):
        first = self.call('POST', '/api/queue/import', dict(paths=[str(self.photos[0])]))['queue']
        both = self.call('POST', '/api/queue/import', dict(paths=[str(self.photos[1])]))['queue']
        second = self.call('POST', '/api/queue/remove', dict(photo_ids=[first[0]['id']]))['queue']
        cleared = self.call('POST', '/api/queue/clear')
        self.assertEqual(cleared['queue'], [])
        self.assertTrue(cleared['can_undo_queue'])
        self.assertEqual(self.call('POST', '/api/queue/undo')['queue'], second)
        for expected in ([], second, both, first, []):
            restored = self.call('POST', '/api/history/undo')
            self.assertEqual(restored['queue'], expected)
            self.assertFalse(restored['can_undo_queue'])
        self.assertFalse(restored['can_undo'])
        for expected in (first, both, second, [], second):
            restored = self.call('POST', '/api/history/redo')
            self.assertEqual(restored['queue'], expected)
        self.assertFalse(restored['can_redo'])

    def test_batch_sync_history(self):
        photos = self.session.import_paths(self.photos)['queue']
        ids = [p['id'] for p in photos]
        patch_data = {'exposure_ev': -.75, 'photo_style': 'natural'}
        before = self.session.update_recipes(ids[:1], patch_data)['queue']
        synced = self.call('POST', '/api/queue/recipes', dict(photo_ids=ids, patch=patch_data, record_undo=True))
        self.assertTrue(synced['can_undo_recipes'])
        self.assertTrue(all(p['customized'] for p in synced['queue']))
        undone = self.call('POST', '/api/history/undo')
        self.assertEqual(undone['queue'], before)
        self.assertFalse(undone['can_undo_recipes'])
        self.assertEqual(self.call('POST', '/api/history/redo')['queue'], synced['queue'])

    def test_history_limit(self):
        ids = [self.session.import_paths(self.photos[:1])['added'][0]['id']]
        for value in range(1, MAX_HISTORY + 2):
            self.session.update_recipes(ids, {'wb_tint': value - 50})
        for _ in range(MAX_HISTORY):
            restored = self.session.undo_history()
        self.assertFalse(restored['can_undo'])
        self.assertEqual(restored['queue'][0]['recipe']['wb_tint'], -49)
        for _ in range(MAX_HISTORY):
            restored = self.session.redo_history()
        self.assertFalse(restored['can_redo'])
        self.assertEqual(restored['queue'][0]['recipe']['wb_tint'], MAX_HISTORY - 49)

    def test_deleted_lut_is_removed_from_both_history_stacks(self):
        photo = self.session.import_paths(self.photos[:1])['added'][0]
        ids = [photo['id']]
        lut_id = self.store.import_luts([make_cube(self.root/'look.cube')])['imported'][0]['id']
        self.session.update_recipes(ids, {'lut1_id': lut_id})
        self.session.update_recipes(ids, {'lut2_id': lut_id})
        self.session.update_recipes(ids, {'exposure_ev': .5})
        self.call('POST', '/api/history/undo')
        deleted = self.call('DELETE', '/api/luts/' + lut_id)
        self.assertEqual(deleted['queue'], [photo])
        self.assertEqual(self.call('POST', '/api/history/undo')['queue'], [photo])
        self.assertEqual(self.call('POST', '/api/history/redo')['queue'], [photo])
        redone = self.call('POST', '/api/history/redo')['queue'][0]
        self.assertEqual(redone['recipe'], {**photo['recipe'], 'exposure_ev': .5})
        self.assertTrue(redone['customized'])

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
        self.assertNotIn('target_model', preset)
        self.assertNotIn('source_camera', preset)
        self.assertNotIn('profile', preset)
        for scope, ev in [('look', 0), ('full', -.5)]:
            q = self.call('POST', '/api/queue/apply-preset', dict(photo_ids=ids, preset_id=preset['id'], scope=scope))
            for p in q['queue']:
                self.assertTrue(p['customized'])
                self.assertEqual(p['recipe']['exposure_ev'], ev)
                self.assertEqual(p['recipe']['photo_style'], 'monochrome')
            self.assertEqual(self.call('POST', '/api/queue/recipes/undo')['queue'], added)
        previous = self.call('POST', '/api/queue/recipes', dict(photo_ids=ids[:1], patch={'wb_tint': 30}))['queue']
        for bad in [{'target_model':'unsupported'}, {'wb_tint': 200}, {'lut2_strength': True}, {'profile': 'x'}, {'photo_style': 'unknown'}]:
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

    @unittest.skipUnless(DAYLIGHT_NEF.is_file(), 'local daylight NEF sample required')
    def test_binary_streams_settings_and_missing_resources(self):
        photo = self.session.import_paths([DAYLIGHT_NEF])['added'][0]
        path = '/api/photo/'+photo['id']
        headers, data = self.call('GET', path+'/preview?profile=daylight&size=thumb')
        self.assertEqual(len(data), int(headers['X-Width'])*int(headers['X-Height'])*8)
        self.assertEqual(headers['X-Camera-Model'], 'DC-S5M2')
        self.assertEqual(headers['X-Requires-Conversion'], '1')
        self.assertEqual(headers['X-Source-Kind'], 'nef')
        self.assertEqual(headers['X-Output-Height'], '4000')
        meta = self.call('GET', path+'/meta?profile=daylight')
        self.assertEqual(meta['exif']['iso'], 800)
        self.assertEqual(json.loads(headers['X-Exposure-Response']), meta['exposure_response'])
        self.assertEqual(len(meta['exposure_response']), 1)
        self.assertEqual(headers['X-As-Shot-Wb'], ','.join(f'{v:.10g}' for v in meta['as_shot_wb']))
        self.assertEqual(headers['X-As-Shot-Kelvin'], f"{meta['as_shot_kelvin']:.6f}")
        self.assertEqual(headers['X-As-Shot-Dbb'], f"{meta['as_shot_dbb']:.8f}")
        self.assertEqual(headers['X-Wb-Anchors'], ','.join(f'{v:.10g}' for v in meta['wb_anchors']))
        headers, data = self.call('GET', '/api/style/vlog/pack?model=DC-S5M2&iso=400&source_style=1')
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

    def test_export_conflict_waits_for_batch_choice_and_skip_is_not_failure(self):
        self.session.import_paths(self.photos)
        existing = self.root/'a.jpg'
        existing.write_bytes(b'original')
        request = dict(output_dir=str(self.root), output_mode='jpg_only')
        self.process.return_value = dict(output='ok')
        def start(**choice):
            return self.call('POST', '/api/export/start', {**request, **choice})
        with patch.object(self.session.preview, 'bundle_status',
                          return_value={'available': True, 'styles': [{'id': 'standard'}]}):
            prompt = start()
            self.assertEqual(prompt, dict(conflicts=dict(count=1, example='a.jpg')))
            self.assertFalse(self.session.export_status()['export_state']['running'])
            self.process.assert_not_called()
            start(collision='skip')
            self.session.worker.join(5)
            report = self.session.batch_report
            self.assertEqual(report['counts'], dict(total=2, success=1, failed=0, stopped=0, skipped=1))
            self.process.assert_called_once()
            self.assertEqual(self.process.call_args.args[0], self.photos[1])
            self.assertEqual(start(), prompt)
            start(collision='rename')
            self.session.worker.join(5)
            self.assertEqual(self.process.call_count, 3)
            self.assertEqual(self.process.call_args.kwargs['collision'], 'rename')
            self.assertEqual(existing.read_bytes(), b'original')

    def test_rw2_sidecar_and_combined_export_skip_entire_photo(self):
        self.session.import_paths(self.photos[:1])
        (self.root/'a_S5M2.json').touch()
        with patch.object(self.session.preview, 'bundle_status',
                          return_value={'available': True, 'styles': [{'id': 'standard'}]}):
            for mode in ('rw2_only', 'rw2_and_jpg'):
                request = dict(output_dir=str(self.root), output_mode=mode)
                self.assertEqual(self.session.start_export(request)['conflicts']['example'], 'a_S5M2.json')
                self.session.start_export(dict(request, collision='skip'))
                self.session.worker.join(5)
                self.assertEqual(self.session.batch_report['items'][0]['status'], 'skipped')
                self.assertEqual(self.session.batch_report['outcome'], 'completed')
                self.process.assert_not_called()

    def test_same_batch_conflicts_only_reserve_generated_outputs(self):
        photos = self.session.import_paths(self.photos)['added']
        photos[1]['path'] = str(self.root/'other'/'a.RW2')
        conflicts = self.session._export_conflicts
        self.assertEqual(conflicts(photos, self.root, 'jpg_only'), {1: 'a.jpg'})
        self.assertEqual(conflicts(photos, self.root, 'rw2_only'), {})
        (self.root/'a_S5M2.RW2').touch()
        self.assertEqual(conflicts(photos, self.root, 'rw2_and_jpg'), {0: 'a_S5M2.RW2'})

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
        self.process.side_effect = render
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
                                  ('queue/recipes', {'photo_ids': ids, 'patch': {}}),
                                  ('history/undo', {}), ('history/redo', {})]:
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
        self.process.assert_called_once()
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
        render = self.process
        render.side_effect = [OSError('disk full'), dict(output='ok')]
        with patch.object(self.session.preview, 'bundle_status', return_value={'available': True, 'styles': [{'id': 'flat'}]}):
            self.session.start_export(dict(output_dir=str(self.root), photo_ids=ids))
            self.session.worker.join(5)
            report = self.session.export_status()['batch_report']
            self.assertEqual(report['counts'], dict(total=2, failed=1, success=1, stopped=0, skipped=0))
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
