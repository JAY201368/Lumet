from contextlib import nullcontext
import hashlib
import json
import shutil
import struct
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from unittest.mock import patch

import numpy as np

from dataclasses import replace
from raw_developer import rw2_reader, default_model_registry, PreviewEngine
from raw_developer.cameras.s5m2 import S5M2CameraProfile, FRAMEWORK_SHA, PRELUT_FILE
from raw_developer.cameras.s9 import S9CameraProfile, S9_DEFAULT_ANCHORS
from raw_developer.reference_wb import LumixWBCalc, wb_calc_for_calibration
from raw_developer.backend import _effective_lens_options
from raw_developer import Developer, RenderOptions, LUTLayer, adjustment_gains, backend
from raw_developer.inspect_raw_metadata import inspect
from raw_developer.reference_cnv2 import pack_neutral_params
from raw_developer.reference_tone import tone_curve
from raw_developer.reference_wb import (DEFAULT_S5M2_ANCHORS, DEFAULT_S5M2_AS_SHOT_WB,
                                        pack_anchors, parse_wb_info, s5m2_wb_calc)
from lumix_raw_contract import kelvin_position


class ReferenceWBTests(unittest.TestCase):
    def test_anchor_targets_and_sample_roundtrips(self):
        calc = s5m2_wb_calc()
        cases = [
            (DEFAULT_S5M2_ANCHORS[9], (5350, 0.004)),
            (DEFAULT_S5M2_ANCHORS[10], (6300, 0.0)),
            (DEFAULT_S5M2_ANCHORS[11], (6700, 0.003)),
            (DEFAULT_S5M2_ANCHORS[3], (3300, 0.008)),
            ((588/256, 353/256), (7182.72357183824, -0.00014126930279613568)),
            ((350/256, 662/256), (3131.07067764236, 0.006954992011149462)),
            ((512/320, 448/320), (4607.86897401133, -0.019231389242810072)),
        ]
        for wb, expected in cases:
            with self.subTest(wb=wb):
                point = calc.wb_to_kelvin(*wb)
                np.testing.assert_allclose(point, expected, atol=1e-10, rtol=0)
                np.testing.assert_allclose(calc.kelvin_to_wb(*point), wb, atol=1e-10, rtol=0)

    def test_wb_info_uses_complete_anchors_and_caches_normalized_values(self):
        payload = struct.pack('<H16H', 4, 9, 531, 256, 417, 10, 561, 256, 393,
                              11, 591, 256, 375, 3, 369, 256, 634)
        expected = DEFAULT_S5M2_ANCHORS.copy()
        expected[9] = (531/256, 417/256)
        packed = pack_anchors(expected)
        for value in (payload, {'hex': payload.hex()}, expected, packed, list(packed),
                      {str(key): pair for key, pair in expected.items()}):
            with self.subTest(value=value):
                self.assertEqual(parse_wb_info(value), expected)
                self.assertIs(s5m2_wb_calc(value), s5m2_wb_calc(packed))
        missing = struct.pack('<H', 3) + payload[2:-8]
        zero_green = payload[:6] + b'\0\0' + payload[8:]
        for value in (None, b'', payload[:-1], payload + b'\0', missing, zero_green,
                      {'hex': 'invalid'}, {'hex': None}, {9: (2, 1)}, packed[:-1], [True, *packed[1:]]):
            with self.subTest(value=value):
                self.assertEqual(parse_wb_info(value), DEFAULT_S5M2_ANCHORS)
                self.assertIs(s5m2_wb_calc(value), s5m2_wb_calc())

    def test_native_rw2_wb_info_blob(self):
        source = backend.HERE.parents[1] / 'Samples/rw2/daylight/iso800.rw2'
        if not source.is_file():
            self.skipTest('local S5M2 RW2 sample required')
        tag = inspect(source)['root_ifd']['0x0027 wb_info']
        self.assertEqual(tag['type'], 7)
        self.assertEqual(parse_wb_info(bytes.fromhex(tag['value']['hex'])), DEFAULT_S5M2_ANCHORS)

    def test_dbb_limits_sliders_and_direct_overrides(self):
        calc = s5m2_wb_calc()
        self.assertEqual(calc.dbb_min_max(2000), (-0.05, 0.0221875))
        self.assertEqual(calc.dbb_min_max(5350), (-0.05, 0.05))
        wb = DEFAULT_S5M2_AS_SHOT_WB
        self.assertEqual(adjustment_gains(0, 0, 0, as_shot_wb=wb), (1.0, 1.0, 1.0))
        for temp, kelvin in ((-100, 2000), (0, 5350), (100, 9000)):
            lo, hi = calc.dbb_min_max(kelvin)
            for tint, dbb in ((-100, lo), (0, float(np.float32(0.004))), (100, hi)):
                with self.subTest(temp=temp, tint=tint):
                    state = calc.evaluate(wb, wb_temp=temp, wb_tint=tint)
                    self.assertEqual(state['target_kelvin'], kelvin)
                    self.assertEqual(state['target_dbb'], dbb)
                    brightness, r, b = adjustment_gains(-0.7, temp, tint)
                    self.assertEqual(brightness, 2**-0.7)
                    self.assertEqual((r, b), (state['wb_r'], state['wb_b']))
        state = calc.evaluate(wb, wb_temp=-100, wb_tint=100, wb_kelvin=6300, wb_dbb=-0.01)
        self.assertEqual((state['target_kelvin'], state['target_dbb']), (6300, -0.01))
        target = calc.kelvin_to_wb(6300, -0.01)
        self.assertEqual(adjustment_gains(wb_kelvin=6300, wb_dbb=-0.01),
                         (1.0, *(float(np.float32(v/base)) for v, base in zip(target, wb))))
        state = calc.evaluate(DEFAULT_S5M2_ANCHORS[10], wb_tint=-0.1)
        self.assertEqual(state['target_dbb'], -0.0001)

    def test_rejects_invalid_wb_chromaticities(self):
        calc = s5m2_wb_calc()
        for wb in ((True, 1.0), (0, 1.0), (float('inf'), 1.0), (1.0, float('nan')), (.01, 1.0)):
            with self.subTest(wb=wb), self.assertRaises(ValueError):
                calc.wb_to_kelvin(*wb)
        with self.assertRaises(ValueError):
            calc.kelvin_to_wb(1500, 0.0)


    def test_generic_calibration_and_cached_anchors(self):
        camera = S5M2CameraProfile()
        cal = dict(camera.wb_calibration_data(), camera_matrix=[[1,0,0],[0,1,0],[0,0,1]],
                   default_anchors={**camera.wb_calibration_data()['default_anchors'], '9':[535,256,410]})
        calc = LumixWBCalc(cal)
        anchors = parse_wb_info(None, default_anchors={9:(535/256, 410/256)})
        self.assertEqual(anchors[9], (535/256,410/256))
        np.testing.assert_allclose(calc.wb_to_kelvin(*anchors[9]), (5350,.004), atol=1e-10)
        point = (2., 1.5)
        self.assertNotEqual(calc.wb_to_kelvin(*point), s5m2_wb_calc().wb_to_kelvin(*point))
        np.testing.assert_allclose(calc.kelvin_to_wb(*calc.wb_to_kelvin(*point)), point, atol=1e-10)
        self.assertIs(wb_calc_for_calibration(cal), wb_calc_for_calibration(cal))


class DeveloperContractTests(unittest.TestCase):
    def test_quad_sampling_and_front_end_follow_all_bayer_phases(self):
        from raw_developer.preview import _quad_rgb
        from raw_developer.reference_frontend import front_end, front_end_params, pack_params

        samples = [120, 230, 350, 460]
        args = (2., 1.5, (0, 0, 0), (16383,)*3, 1)
        rggb = front_end_params(*args)
        reference = front_end(samples, 2, rggb)
        self.assertEqual(front_end(samples, 2, rggb[:9]), reference)
        self.assertEqual(pack_params(rggb[:9]), pack_params(rggb))
        for phase in range(4):
            sites = [samples[i ^ phase] for i in range(4)]
            params = front_end_params(*args, bayer_xor=phase)
            self.assertEqual(front_end(sites, 2, params), [reference[i ^ phase] for i in range(4)])
            sub = np.array(sites, np.uint16).reshape(2, 2)
            np.testing.assert_array_equal(_quad_rgb(sub, 50, True, phase)[0, 0], [70, 240, 410])
        with self.assertRaises(ValueError):
            front_end_params(*args, bayer_xor=4)

    def test_rw2_validates_before_reading(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(rw2_reader, 'read_rw2_frame') as read:
            root = Path(tmp)
            developer = Developer()
            dst = root/'a.jpg'
            for source, dest, opts, collision in [('a.nef',dst,None,'error'), ('a.rw2',root/'a.png',None,'error'),
                    ('a.rw2',dst,None,'replace'), ('a.rw2',dst,RenderOptions(photo_style='missing'),'error')]:
                with self.assertRaises(ValueError):
                    developer.develop_rw2(root/source, dest, opts, collision=collision)
            dst.touch()
            with self.assertRaises(FileExistsError):
                developer.render(root/'a.rw2',dst)
            read.assert_not_called()

    def test_reopened_neutral_rw2_requires_matching_content_hash(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'renamed.RW2'
            options = RenderOptions()
            sidecar = source.with_suffix('.json')
            report = dict(converter='Lumet', output_sha256='actual', lens_policy='neutral')
            sidecar.write_text(json.dumps(report))
            effective, reason = _effective_lens_options(source, 'actual', options)
            self.assertFalse(effective.lens_correction)
            self.assertEqual(reason, 'verified-neutral-conversion')
            for value in (dict(report, output_sha256='stale'), dict(report, lens_policy='template'),
                          dict(report, converter='other'), []):
                sidecar.write_text(json.dumps(value))
                self.assertEqual(_effective_lens_options(source, 'actual', options), (options, None))
            sidecar.write_text('invalid')
            self.assertEqual(_effective_lens_options(source, 'actual', options), (options, None))
            sidecar.unlink()
            self.assertEqual(_effective_lens_options(source, 'actual', options), (options, None))

    def test_missing_style_assets_do_not_invent_fallback(self):
        with tempfile.TemporaryDirectory() as directory:
            self.assertEqual(Developer(directory).styles(), [])


class RenderJobTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        self.source = self.root / 'photo.rw2'
        self.source.write_bytes(b'fixture')
        ca = bytearray(64)
        ca[29] = 1
        for offset, radius in zip((34, 32, 8, 22), (1, 2, 3, 4)):
            struct.pack_into('<H', ca, offset, radius)
        lens = bytearray(32)
        lens[14] = 1
        tags = {0x110: 'DC-S5M2', 0x37: 800, 0x11c: 360, 29: 512,
                36: 512, 37: 320, 38: 448, 24: 256, 25: 256, 26: 256,
                14: 16383, 15: 16383, 16: 16383,
                0x11b: {'hex': ca.hex()}, 0x119: {'hex': lens.hex()}}
        self.metadata = dict(sha256=backend._sha(self.source),
                             root_ifd={f'0x{tag:04x} field': dict(value=value) for tag, value in tags.items()})
        self.enterContext(patch.object(rw2_reader, 'inspect', return_value=self.metadata))
        self.enterContext(patch.object(rw2_reader, 'run_tool', return_value=SimpleNamespace(
            returncode=0, stdout='[{"PhotoStyle":1}]')))
        raw = SimpleNamespace(raw_pattern=np.array([[0, 1], [3, 2]]), color_desc=b'RGBG',
                              raw_image=np.zeros((6, 8), dtype=np.uint16),
                              sizes=SimpleNamespace(
                                  crop_left_margin=1, crop_top_margin=1, crop_width=4, crop_height=4))
        self.enterContext(patch.object(rw2_reader.rawpy, 'imread', return_value=nullcontext(raw)))
        self.developer = Developer(self.root)
        self.enterContext(patch.object(self.developer, '_runner', return_value='test-runner'))
        for path in S5M2CameraProfile().style_paths(self.root, 'standard'):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch()
        gamma = SimpleNamespace(kind=0, values=np.zeros(2048, dtype=np.float32))
        cube = SimpleNamespace(kind=1, values=np.zeros(33**3*3, dtype=np.float32))
        self.enterContext(patch.object(backend, '_style_tables', return_value=(gamma, cube, cube)))

    def render(self, *, lens_correction, **options):
        def run(argv, **kwargs):
            workspace = Path(argv[2])
            self.jobs = json.loads((workspace / 'jobs.json').read_text())
            self.params = {name: (workspace / name).read_bytes() for name in ('ca', 'lens', 'lut_params', 'tone')
                           if (workspace / name).is_file()}
            (workspace / 'lut_out').write_bytes(bytes(8*6*3))
            return SimpleNamespace(returncode=0, stdout='test-runner')

        with patch.object(backend.subprocess, 'run', side_effect=run), \
                patch.object(backend, 'export_jpeg', wraps=backend.export_jpeg) as export:
            result = self.developer.render(self.source, self.root/'photo.jpg',
                                           RenderOptions(lens_correction=lens_correction, **options))
        self.assertEqual(export.call_args.kwargs['pixel_max'], 255)
        self.assertEqual(export.call_args.args[0].shape, (4, 4, 3))
        self.assertEqual(self.jobs[-1]['kernel'], 'recoveredFileLUT')
        self.assertEqual(self.jobs[-1]['outputBytes'], 8*6*3)
        self.assertEqual(struct.unpack_from('<2f', self.params['lut_params']), (4095., 255.))
        return result

    def test_low_iso_export_passes_json_tone_to_metal(self):
        self.metadata['root_ifd']['0x0037 field']['value'] = 50
        x = [65535 * index // 48 for index in range(49)]
        y = [value // 2 for value in x]
        calibration = dict(source_sha256=FRAMEWORK_SHA, isos={'50': {'1': dict(x=x, y=y)}})
        (self.root / PRELUT_FILE).write_text(json.dumps(calibration), encoding='utf-8')
        self.render(lens_correction=False)
        self.assertEqual(self.params['tone'], np.asarray(tone_curve(x, y), dtype='<f4').tobytes())

    def test_lens_jobs_use_full_sensor_before_photo_style(self):
        result = self.render(lens_correction=True)
        kernels = [job['kernel'] for job in self.jobs]
        index = kernels.index('recoveredSecondProcess')
        self.assertEqual(kernels[index+1:index+4], ['recoveredLensA', 'recoveredLensD', 'recoveredCnv2Neutral'])
        self.assertEqual([job['buffers'][0] for job in self.jobs[index+1:index+4]],
                         ['SecondProcess', 'ca_out', 'lens_out'])
        for job, name in zip(self.jobs[index+1:index+3], ('ca', 'lens')):
            self.assertEqual((job['gridWidth'], job['gridHeight']), (8, 6))
            self.assertEqual(job['buffers'][2], name)
            self.assertEqual(struct.unpack_from('<f', self.params[name], 4)[0], 16383.)
        self.assertEqual(struct.unpack_from('<i', self.params['ca'], 44)[0], 1)
        self.assertEqual(result['lens'], {'aberration': True, 'distortion': True})

    def test_disabled_lens_jobs_are_skipped(self):
        result = self.render(lens_correction=False)
        kernels = [job['kernel'] for job in self.jobs]
        self.assertNotIn('recoveredLensA', kernels)
        self.assertNotIn('recoveredLensD', kernels)
        index = kernels.index('recoveredSecondProcess')
        self.assertEqual(kernels[index+1], 'recoveredCnv2Neutral')
        self.assertEqual(self.jobs[index+1]['buffers'][0], 'SecondProcess')
        self.assertEqual(result['lens'], {})

    def test_missing_ctemp_uses_as_shot_kelvin_for_photo_style(self):
        del self.metadata['root_ifd']['0x011c field']
        result = self.render(lens_correction=False, wb_kelvin=9000, wb_dbb=0)
        kelvin, dbb = s5m2_wb_calc().wb_to_kelvin(512/320, 448/320)
        position = kelvin_position(kelvin)
        self.assertEqual(result['style_high_weight'], (position - 256) / 256)
        self.assertEqual(result['adjustments']['as_shot_kelvin'], kelvin)
        self.assertEqual(result['adjustments']['as_shot_dbb'], dbb)
        self.assertEqual(result['adjustments']['target_kelvin'], 9000.0)

    def test_frame_bayer_phase_and_source_validation(self):
        frame = rw2_reader.read_rw2_frame(self.source)
        class BGGRProfile(S5M2CameraProfile):
            model_id = 'DC-S9-MOCK'
            bayer_pattern = 'BGGR'
        self.developer.registry.register(BGGRProfile())
        frame.metadata = replace(frame.metadata, camera_model='unknown')
        out = self.root/'frame.jpg'
        with self.assertRaisesRegex(ValueError, 'Unsupported Lumix'):
            self.developer.develop_frame(frame,out)
        frame.metadata = replace(frame.metadata, camera_model='DC-S9-MOCK', bayer_pattern='BGGR')
        frame.mosaic[0,:3] = [500,512,520]
        def run(argv, **kw):
            root = Path(argv[2])
            self.assertEqual(argv[-1], '--prune-intermediates')
            for name, fmt in [('front','<5fI3fI'), ('demosaic','<3fI')]:
                self.assertEqual(struct.unpack(fmt,(root/name).read_bytes())[-1],3)
            np.testing.assert_array_equal(np.fromfile(root/'input','<u2')[:3],[0,0,8])
            (root/'lut_out').write_bytes(bytes(6*8*3))
            return SimpleNamespace(returncode=0,stdout='')
        with patch.object(rw2_reader,'read_rw2_frame',side_effect=AssertionError), patch.object(backend.subprocess,'run',side_effect=run):
            result = self.developer.develop_frame(frame,out)
            self.assertEqual(result['camera_model'],'DC-S9-MOCK')
            self.source.write_bytes(b'changed')
            other = self.root/'changed.jpg'
            with self.assertRaisesRegex(RuntimeError, 'Source changed'):
                self.developer.develop_frame(frame,other)
            self.assertFalse(other.exists())


class S9CameraProfileTests(unittest.TestCase):
    def test_registry_and_signal_scale_policies(self):
        registry = default_model_registry()
        self.assertEqual(registry.default_model_id(), 'DC-S5M2')
        self.assertTrue(registry.has('DC-S9'))
        profile = registry.get('DC-S9')
        self.assertIsInstance(profile, S9CameraProfile)
        self.assertEqual(len(Developer().styles('DC-S9')), 16)
        self.assertEqual(profile.wb_calibration_data()['default_anchors'], S9_DEFAULT_ANCHORS)
        # 12-bit native S9 signal (default) and 14-bit fallback both validate cleanly.
        profile.validate_signal((4095, 4095, 4095), 128, 'RGGB')
        profile.validate_signal((16383, 16383, 16383), 512, 'RGGB')
        self.assertEqual(profile.signal_scale((4095, 4095, 4095))[0], 4095)
        self.assertEqual(profile.signal_scale((16383, 16383, 16383))[0], 16383)
        with self.assertRaisesRegex(ValueError, 'DC-S9'):
            profile.validate_signal((8191, 8191, 8191), 128, 'RGGB')
        # Unknown newer S9 source PhotoStyle IDs (>27) fall back to standard base-ISO policy.
        self.assertEqual(profile.style_policy(100, 30, 1), profile.style_policy(100, 1, 1))
        self.assertEqual(profile.wb_outputs(100, 30, (529, 256, 428), (256, 256, 256)),
                         profile.wb_outputs(100, 1, (529, 256, 428), (256, 256, 256)))
        with self.assertRaises(ValueError):
            profile.style_policy(100, -1, 1)

    @staticmethod
    def _s9_frame(source, registry, black, maximum, level):
        source.write_bytes(b's9-rw2')
        distortion = bytearray(32)
        distortion[14] = 1
        aberration = bytearray(64)
        aberration[29] = 1
        for offset, radius in zip((34, 32, 8, 22), (1, 2, 3, 4)):
            struct.pack_into('<H', aberration, offset, radius)
        tags = {0x110: 'DC-S9', 0x37: 100, 0x11c: 599, 29: black, 0x112: 8,
                14: maximum, 15: maximum, 16: maximum, 24: 256, 25: 256, 26: 256,
                36: 529, 37: 256, 38: 428,
                0x119: {'hex': distortion.hex()}, 0x11b: {'hex': aberration.hex()}}
        metadata = {'sha256': hashlib.sha256(b's9-rw2').hexdigest(),
                    'root_ifd': {f'0x{k:04x} field': {'value': v} for k, v in tags.items()}}
        mosaic = np.full((6, 8), black + level, dtype=np.uint16)
        raw = SimpleNamespace(raw_pattern=np.array([[0, 1], [3, 2]]), color_desc=b'RGBG',
                              raw_image=mosaic,
                              sizes=SimpleNamespace(crop_left_margin=1, crop_top_margin=1, crop_width=4, crop_height=4))
        fields = SimpleNamespace(returncode=0, stdout='[{"PhotoStyle":1}]')
        with (patch.object(rw2_reader, 'inspect', return_value=metadata),
              patch.object(rw2_reader, 'run_tool', return_value=fields),
              patch.object(rw2_reader.rawpy, 'imread', return_value=nullcontext(raw))):
            return rw2_reader.read_rw2_frame(source, registry=registry)

    def test_s9_preview_and_export_switch_bit_depth_per_frame(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        developer = Developer(root)
        preview = PreviewEngine(root, registry=developer.registry)
        options = RenderOptions(lens_correction=True)
        gamma = SimpleNamespace(kind=0, values=np.zeros(2048, dtype=np.float32))
        cube = SimpleNamespace(kind=1, values=np.zeros(33**3 * 3, dtype=np.float32))
        for path in S9CameraProfile().style_paths(root, 'standard'):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch()
        captured = {}

        def capture_jobs(runner, workspace, jobs):
            for name in ('front', 'demosaic', 'ca', 'lens', 'color', 'input'):
                captured[name] = (workspace / name).read_bytes()
            (workspace / 'lut_out').write_bytes(bytes(jobs[-1]['outputBytes']))
            return 'test-runner'

        self.enterContext(patch.object(backend, '_style_tables', return_value=(gamma, cube, cube)))
        self.enterContext(patch.object(developer, '_runner', return_value='test-runner'))
        self.enterContext(patch.object(backend, '_run_jobs', side_effect=capture_jobs))

        # Equivalent green levels in a synthetic mixed-depth queue, using one registry.
        cases = {12: (128, 4095, 1000, 204.75), 14: (512, 16383, 4000, 819.)}
        for index, bits in enumerate((12, 14, 12)):
            with self.subTest(index=index, bits=bits):
                black, maximum, level, epsilon = cases[bits]
                source = root / f's9-{index}.RW2'
                frame = self._s9_frame(source, developer.registry, black, maximum, level)
                self.assertEqual(frame.metadata.camera_model, 'DC-S9')
                self.assertEqual(frame.metadata.black_level, black)
                self.assertEqual(frame.metadata.maxima, (maximum,) * 3)

                meta, texture = preview.preview_from_frame(frame)
                self.assertEqual(meta['camera_model'], 'DC-S9')
                self.assertEqual(meta['orientation'], 8)
                self.assertTrue(meta['lens_corrected'])
                # The linear HD preview normalizes an already demosaiced BGR16 buffer.
                linear = np.full((*frame.mosaic.shape, 3), level, dtype=np.uint16)
                with patch.object(Developer, 'preview_pixels', return_value=linear):
                    hd, pixels = preview.refine(source, lambda: frame, options, [0, 0, 4, 4], 4, finished=False)
                for info, data in ((meta, texture), (hd, pixels)):
                    self.assertEqual(info['format'], 'rgba16f')
                    rgba = np.frombuffer(data, '<f2').reshape(info['height'], info['width'], 4)
                    np.testing.assert_allclose(rgba[..., 1], level / maximum, rtol=1e-3)

                captured.clear()
                result = developer.develop_frame(frame, source.with_suffix('.jpg'), options)
                self.assertEqual(result['camera_model'], 'DC-S9')
                self.assertEqual(result['lens'], {'aberration': True, 'distortion': True})
                np.testing.assert_array_equal(np.frombuffer(captured['input'], '<u2'), np.full(48, level))
                front = struct.unpack('<5fI3fI', captured['front'])
                demosaic = struct.unpack('<3fI', captured['demosaic'])
                self.assertEqual((front[0], demosaic[0]), (epsilon, epsilon))
                self.assertAlmostEqual(front[2] * demosaic[2], 1.0, places=6)
                self.assertEqual(front[6:9], (maximum,) * 3)
                for name, offset in (('ca', 4), ('lens', 4), ('color', 60)):
                    self.assertEqual(struct.unpack_from('<f', captured[name], offset)[0], maximum, name)


@unittest.skipUnless(sys.platform == 'darwin' and shutil.which('swiftc'), 'macOS Metal and swiftc required')
class MetalToneTests(unittest.TestCase):
    def test_pruned_chain_matches_on_disk_chain(self):
        pixels = np.array([1, 15, 511, 4095], dtype='<u2')
        intermediate = 'intermediates/first'
        jobs = [dict(name=name, kernel='recoveredIncrement', buffers=[source, ''], output=name,
                     pixels=len(pixels), outputBytes=pixels.nbytes)
                for source, name in (('input', intermediate), (intermediate, 'intermediates/second'),
                                     ('intermediates/second', 'final'))]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            runner = Developer(cache=root/'cache')._runner()
            kernel = root / 'chain.metal'
            kernel.write_text('''
                #include <metal_stdlib>
                using namespace metal;
                kernel void recoveredIncrement(device const ushort *input [[buffer(0)]],
                                               device ushort *output [[buffer(1)]],
                                               uint i [[thread_position_in_grid]]) {
                    output[i] = input[i] + 1;
                }
            ''')
            outputs = []
            for prune in (False, True):
                workspace = root / ('memory' if prune else 'disk')
                workspace.mkdir()
                # An intermediate write would fail in prune mode because its parent is absent.
                if not prune:
                    (workspace / 'intermediates').mkdir()
                pixels.tofile(workspace / 'input')
                (workspace / 'jobs.json').write_text(json.dumps(jobs))
                command = [str(runner), '-', str(workspace), str(kernel)]
                if prune:
                    command.append('--prune-intermediates')
                run = subprocess.run(command, capture_output=True, text=True, timeout=30)
                self.assertEqual(run.returncode, 0, run.stderr)
                for job in jobs[:-1]:
                    self.assertEqual((workspace / job['output']).is_file(), not prune)
                outputs.append((workspace / 'final').read_bytes())
                self.assertEqual((workspace / 'input').read_bytes(), pixels.tobytes())
        self.assertEqual(outputs, [(pixels + 3).astype('<u2').tobytes()] * 2)

    def test_tone_enabled_preserves_black_and_scales_nonblack(self):
        pixels = np.array([[0, 0, 0], [5000, 7700, 12500], [12345, 8192, 4321]], dtype='<u2')
        ramp = np.linspace(0, 1, 2048, dtype='<f4')
        grid = np.arange(33, dtype=np.float32) / 32
        b, g, r = np.meshgrid(grid, grid, grid, indexing='ij')
        identity = np.stack((r, g, b, np.zeros_like(r)), axis=-1).astype('<f4')
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            runner = Developer(cache=root/'cache')._runner()
            pixels.tofile(root / 'input')
            ramp.tofile(root / 'gamma')
            (ramp * np.float32(.5)).tofile(root / 'tone')
            identity.tofile(root / 'style_cube')
            (root / 'size').write_bytes(struct.pack('<2I', len(pixels), 1))
            (root / 'color').write_bytes(pack_neutral_params(
                pixel_max=16383, brightness=1., wb_r=1., wb_b=1., style_enabled=True, tone_enabled=True))
            job = dict(name='styled', kernel='recoveredCnv2Neutral', output='styled', outputBytes=pixels.nbytes,
                       pixels=len(pixels), gridWidth=len(pixels), gridHeight=1,
                       buffers=['input', '', 'color', 'size', 'gamma', 'style_cube', 'tone'])
            (root / 'jobs.json').write_text(json.dumps([job]))
            run = subprocess.run([str(runner), '-', str(root), str(backend.HERE/'reference_color.metal')],
                                 capture_output=True, text=True, timeout=30)
            self.assertEqual(run.returncode, 0, run.stderr)
            actual = np.fromfile(root / 'styled', dtype='<u2').reshape(pixels.shape)
        expected = np.trunc(pixels * (0.5 * 4095 / 16383)).astype(np.uint16)
        np.testing.assert_array_equal(actual, expected)


if __name__ == '__main__': unittest.main()
