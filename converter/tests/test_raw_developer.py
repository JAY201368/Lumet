from contextlib import nullcontext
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

import converter
from raw_developer.backend import _effective_lens_options
from raw_developer import Developer, RenderOptions, LUTLayer, adjustment_gains, backend
from raw_developer.inspect_raw_metadata import inspect
from raw_developer.reference_cnv2 import pack_neutral_params
from raw_developer.reference_tone import tone_curve
from raw_developer.reference_wb import (DEFAULT_S5M2_ANCHORS, DEFAULT_S5M2_AS_SHOT_WB,
                                        pack_anchors, parse_wb_info, s5m2_wb_calc)
from rw2 import kelvin_position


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


class DeveloperContractTests(unittest.TestCase):
    def test_reject_invalid_profile_in_all_modes_before_reading_sources(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with patch.object(backend, '_sha') as sha, patch.object(backend.rawpy, 'imread') as imread, \
                    patch.object(converter, 'metadata') as metadata, patch.object(converter, 'convert') as convert:
                for suffix in ('.NEF', '.RW2'):
                    source = root / f'photo{suffix}'
                    source.touch()
                    for mode in ('jpg_only', 'rw2_and_jpg', 'rw2_only'):
                        with self.subTest(suffix=suffix, mode=mode), self.assertRaisesRegex(ValueError, 'profile'):
                            Developer().render_file(source, root, output_mode=mode, profile='unknown')
                for reader in (sha, imread, metadata, convert):
                    reader.assert_not_called()

    def test_reject_bad_options_before_nef_conversion(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); source = root / 'photo.nef'; source.write_bytes(b'unchanged')
            bad = (RenderOptions(photo_style='missing'), RenderOptions(luts=(LUTLayer(root/'missing', float('nan')),)),
                   RenderOptions(luts=tuple(LUTLayer(root/'missing') for _ in range(3))))
            with patch('converter.convert') as convert:
                for options in bad:
                    with self.assertRaises(ValueError): Developer().render_file(source, root, options)
                convert.assert_not_called()
            self.assertEqual(source.read_bytes(), b'unchanged')
            self.assertEqual(list(root.iterdir()), [source])

    def test_nef_workflow_keeps_neutral_policy(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); source = root / 'photo.nef'; source.write_bytes(b'original')
            raw = root / 'photo.rw2'; options = RenderOptions(photo_style='natural')
            with patch('converter.convert', return_value=(raw, {'verified': True})) as convert, patch.object(Developer, 'render', return_value={'output': 'photo.jpg'}) as render:
                result = Developer().render_file(source, root, options, profile='daylight')
                self.assertEqual(convert.call_args.kwargs['lens_policy'], 'neutral')
                self.assertEqual(convert.call_args.kwargs['mode'], 'daylight')
                self.assertEqual(render.call_args.args[:2], (raw, root/'photo.jpg'))
                self.assertFalse(render.call_args.args[2].lens_correction)
                self.assertEqual(render.call_args.args[2].photo_style, 'natural')
                self.assertTrue(options.lens_correction)
                self.assertTrue(result['conversion']['verified'])

    def test_reopened_neutral_rw2_requires_matching_content_hash(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'renamed.RW2'
            options = RenderOptions()
            sidecar = source.with_suffix('.json')
            report = dict(converter='Zf2Lumix', output_sha256='actual', lens_policy='neutral')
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

    def test_existing_jpeg_stops_before_conversion(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); source = root/'photo.nef'; source.write_bytes(b'original')
            destination = root/'photo.jpg'; destination.write_bytes(b'keep')
            with patch('converter.convert') as convert:
                with self.assertRaises(FileExistsError): Developer().render_file(source, root)
                convert.assert_not_called()
            self.assertEqual(destination.read_bytes(), b'keep')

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
        self.enterContext(patch.object(backend, 'inspect', return_value=self.metadata))
        self.enterContext(patch.object(backend, 'run_tool', return_value=SimpleNamespace(
            returncode=0, stdout='[{"PhotoStyle":1}]')))
        raw = SimpleNamespace(raw_pattern=np.array([[0, 1], [3, 2]]), color_desc=b'RGBG',
                              raw_image=np.zeros((6, 8), dtype=np.uint16),
                              sizes=SimpleNamespace(_asdict=lambda: dict(
                                  crop_left_margin=1, crop_top_margin=1, crop_width=4, crop_height=4)))
        self.enterContext(patch.object(backend.rawpy, 'imread', return_value=nullcontext(raw)))
        self.developer = Developer(self.root)
        self.enterContext(patch.object(self.developer, '_runner', return_value='test-runner'))
        for path in backend._style_paths(self.root, 'standard'):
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
            (workspace / 'lut_out').write_bytes(bytes(8*6*3*2))
            return SimpleNamespace(returncode=0, stdout='test-runner')

        with patch.object(backend.subprocess, 'run', side_effect=run), \
                patch.object(backend, 'export_jpeg', wraps=backend.export_jpeg) as export:
            result = self.developer.render(self.source, self.root/'photo.jpg',
                                           RenderOptions(lens_correction=lens_correction, **options))
        self.assertEqual(export.call_args.kwargs['pixel_max'], 255)
        self.assertEqual(export.call_args.args[0].shape, (4, 4, 3))
        self.assertEqual(self.jobs[-1]['kernel'], 'recoveredFileLUT')
        self.assertEqual(self.jobs[-1]['outputBytes'], 8*6*6)
        self.assertEqual(struct.unpack_from('<2f', self.params['lut_params']), (4095., 255.))
        return result

    def test_low_iso_export_passes_json_tone_to_metal(self):
        self.metadata['root_ifd']['0x0037 field']['value'] = 50
        x = [65535 * index // 48 for index in range(49)]
        y = [value // 2 for value in x]
        calibration = dict(source_sha256=backend.FRAMEWORK_SHA, isos={'50': {'1': dict(x=x, y=y)}})
        (self.root / backend.PRELUT_FILE).write_text(json.dumps(calibration), encoding='utf-8')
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

    def test_nef_jpg_only_maps_once_and_retries_publication(self):
        source = self.root / 'photo.NEF'
        source.write_bytes(b'original NEF')
        out = self.root / 'output'
        out.mkdir()
        sensor = np.full((4, 4), 1000, dtype='<u2')
        sizes = SimpleNamespace(height=4, width=4, top_margin=0, left_margin=0, pixel_aspect=1,
                                crop_left_margin=0, crop_top_margin=0, crop_width=4, crop_height=4)
        raw = SimpleNamespace(raw_image_visible=sensor, sizes=sizes, camera_whitebalance=[2., 1., 1.5, 1.],
                              black_level_per_channel=[512]*4, white_level=16383, raw_pattern=[[0, 1], [3, 2]])
        encoder = self.root / 'encode_pana8'
        encoder.touch()

        def map_raw(argv, **kwargs):
            self.assertEqual(argv[:2], [encoder, '--map'])
            np.testing.assert_array_equal(np.fromfile(argv[2], dtype='<u2'), sensor.ravel())
            self.assertEqual(argv[3].read_text().splitlines()[4].split()[-1], '512')
            np.array([0, 512, 513, 16383], dtype='<u2').tofile(argv[4])
            return SimpleNamespace(returncode=0)

        def run_metal(argv, **kwargs):
            workspace = Path(argv[2])
            np.testing.assert_array_equal(np.fromfile(workspace / 'input', dtype='<u2'), [0, 0, 1, 15871])
            self.assertFalse(any((workspace / name).exists() for name in ('src.u16', 'params.txt', 'mapped.u16')))
            self.assertEqual(argv[-1], '--prune-intermediates')
            job = json.loads((workspace / 'jobs.json').read_text())[-1]
            with (workspace / job['output']).open('wb') as output:
                output.truncate(job['outputBytes'])
            return SimpleNamespace(returncode=0, stdout='test-runner')

        publish_jpeg = backend.export_jpeg

        def publish(pixels, destination, **kwargs):
            if destination == out / 'photo.jpg':
                destination.write_bytes(b'concurrent publisher')
                raise FileExistsError(destination)
            return publish_jpeg(pixels, destination, **kwargs)

        with patch.object(converter, 'metadata', return_value={'ISO': 64, 'Orientation': 6}), \
                patch.object(converter, 'convert') as convert, \
                patch.object(backend.rawpy, 'imread', return_value=nullcontext(raw)) as imread, \
                patch.object(backend, 'encoder_path', return_value=encoder), \
                patch.object(backend, 'run_tool', side_effect=map_raw) as mapper, \
                patch.object(backend.subprocess, 'run', side_effect=run_metal) as metal, \
                patch.object(backend, 'export_jpeg', side_effect=publish) as export:
            result = self.developer.render_file(source, out, output_mode='jpg_only', collision='rename')

        convert.assert_not_called()
        backend.inspect.assert_not_called()
        imread.assert_called_once_with(str(source))
        mapper.assert_called_once()
        metal.assert_called_once()
        self.assertEqual([call.args[1].name for call in export.call_args_list], ['photo.jpg', 'photo_2.jpg'])
        self.assertEqual(export.call_args.kwargs['orientation'], 6)
        self.assertEqual(result['lens_policy'], 'nef-direct-neutral')
        self.assertFalse(result['lens_correction_enabled'])
        self.assertEqual(result['iso'], 100)
        self.assertEqual(result['conversion']['source_metadata']['ISO'], 64)
        self.assertIn('RAW 显影使用 ISO 100，EXIF 保留拍摄 ISO。', result['warnings'])
        self.assertEqual(result['conversion']['warnings'], result['warnings'])
        self.assertIsNone(result['rw2_output'])
        self.assertEqual(Path(result['jpg_output']), out / 'photo_2.jpg')
        self.assertEqual((out / 'photo.jpg').read_bytes(), b'concurrent publisher')
        self.assertCountEqual([p.name for p in out.iterdir()], ['photo.jpg', 'photo_2.jpg'])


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
