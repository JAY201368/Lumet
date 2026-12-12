"""Exercise the public pipeline with a target that does not inherit the S5M2 implementation."""
from contextlib import nullcontext
from dataclasses import replace
import json
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import zlib

import numpy as np

import raw_converter as rc
from raw_developer import (Developer, LogEncoding, LumixCameraProfile, LumixModelRegistry,
                           PreviewEngine, RenderOptions, Rw2Layout, backend, rw2_reader)
from raw_developer.cameras.s5m2 import S5M2CameraProfile
from raw_developer.preview import preview_exposure
from raw_developer.reference_frontend import f32
from raw_developer.reference_nr_parameters import normal_raw_nr_buffers
from studio_store import validate_recipe
from test_raw_converter import MockSony
from workflow import PhotoWorkflow


class Lab12(LumixCameraProfile):
    model_id = display_name = 'LAB12'
    bayer_pattern, pixel_max = 'BGGR', 4095
    log_encoding = LogEncoding(200, 4000)
    rw2_layout = Rw2Layout(iso=0x4000, maxima=(0x4001, 0x4002, 0x4003), black=(0x4004, 0x4005, 0x4006),
                           wb_levels=(0x4007, 0x4008, 0x4009), style_field='CustomStyle')
    styles = {'neutral': (7, 'Neutral')}
    style_groups = {'lab': ('neutral',)}
    default_source_style = 11
    wb_unit = 1024
    nr_buffers = staticmethod(normal_raw_nr_buffers)

    # Reuse only the existing WB calibration data and LUT files as test resources.
    def wb_calibration_data(self):
        return S5M2CameraProfile().wb_calibration_data()

    def style_paths(self, bundle, style_id):
        return S5M2CameraProfile().style_paths(bundle, 'standard') if style_id == 'neutral' else []

    def style_policy(self, iso, source_style, target_style_id):
        if (source_style, target_style_id) != (11, 7):
            raise ValueError('Wrong source or target style')
        return dict(valid_tone_correct=0, vlog_clip=4000)

    def wb_outputs(self, iso, source_style, rgb_levels, digital_gains=None):
        r, g, b = rgb_levels
        return r/g, b/g, 1., 1.25

    def style_weight(self, *, ctemp_tag, fallback_kelvin):
        return 100, .25

    def cnv2_brightness(self, user_brightness, green_gain):
        return green_gain * user_brightness**.75

    def bundle_tone_valid(self, bundle, **kwargs):
        return True

    def low_iso_tone(self, *args, **kwargs):
        raise AssertionError('No tone correction for this model')

    low_iso_tone_source = low_iso_tone


def raw_header():
    values = (125, 4095, 4080, 4090, 11, 23, 37, 2048, 1024, 1536)
    model = b'LAB12\0'
    count = len(values) + 1
    header = struct.pack('<4sIH', b'IIU\0', 8, count)
    header += struct.pack('<HHII', 0x110, 2, len(model), 10+12*count+4)
    return header + b''.join(struct.pack('<HHII', 0x4000+i, 3, 1, v)
                             for i, v in enumerate(values)) + bytes(4) + model


class TargetPolicies(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.camera = Lab12()
        self.models = LumixModelRegistry()
        self.models.register(self.camera)
        self.converter = rc.ConverterRegistry()
        self.source = MockSony()
        spec = rc.TargetLumixSpec('LAB12', 'Lab', 'Lab 12', (32, 32), (24, 24), (4, 4), 'BGGR',
                                  12, 23, 4095, 4072, np.eye(3), default_source_style=11, wb_unit=1024)
        self.writer = SimpleNamespace(spec=spec, estimate_ctemp_position=lambda levels: 420)
        self.mapper = rc.PcsMatrixMapper()
        self.converter.register_target(self.writer)
        self.converter.register_source(self.source)
        self.converter.register_mapper(self.mapper)
        self.flow = PhotoWorkflow(converter_registry=self.converter, developer_registry=self.models)

    def frame(self):
        path = self.root/'sample.RW2'
        path.write_bytes(raw_header())
        meta = rw2_reader.read_rw2_metadata(path, registry=self.models, fields=dict(CustomStyle=11, ISO=160))
        self.assertEqual((meta['iso'], meta['exif'].iso, meta['source_style']), (125, 160, 11))
        self.assertEqual(meta['black_level'], (11, 23, 37))
        self.assertIsNone(meta['digital_gains'])
        mosaic = np.tile(np.array([[337, 223], [223, 111]], np.uint16), (16, 16))
        return rc.LumixRawFrame(rc.LumixRawMetadata(**meta, width=32, height=32, bayer_pattern='BGGR',
                                                    crop=rc.SensorCrop(0, 0, 32, 32)), mosaic)

    def test_native_layout_preview_and_metal_parameters(self):
        frame = self.frame()
        engine = PreviewEngine(registry=self.models)
        meta, texture = engine.preview_from_frame(frame)
        np.testing.assert_allclose(np.frombuffer(texture, '<f2')[:3], np.array([200, 200, 450])/4095, rtol=.001)
        self.assertEqual(meta['style_weight'], .25)
        self.assertEqual(len(meta['exposure_response']), 121)
        self.assertEqual(engine.style_pack('neutral')[0]['vlog_clip'], 4000)

        def inspect_jobs(runner, root, jobs):
            raw = np.fromfile(root/'input', '<u2').reshape(32, 32)
            np.testing.assert_array_equal(raw[:2, :2], [[300, 200], [200, 100]])
            front = struct.unpack('<5fI3fI', (root/'front').read_bytes())
            inverse = struct.unpack('<3fI', (root/'demosaic').read_bytes())
            self.assertEqual((front[0], front[-1], inverse[0], inverse[-1]), (200, 3, 200, 3))
            self.assertEqual(front[6:9], (4095, 4080, 4090))
            self.assertAlmostEqual(front[2]*inverse[2], 1., places=6)
            color = (root/'color').read_bytes()
            self.assertEqual(struct.unpack_from('<f', color)[0], meta['exposure_response'][60])
            self.assertEqual(struct.unpack_from('<f', color, 60)[0], 4095)
            (root/'lut_out').write_bytes(bytes(jobs[-1]['outputBytes']))
            return 'test'

        developer = Developer(registry=self.models)
        with patch.object(developer, '_runner', return_value='test'), patch.object(backend, '_run_jobs', inspect_jobs):
            report = developer.develop_frame(frame, self.root/'image.jpg', RenderOptions(jpeg_quality=85))
        self.assertEqual((report['photo_style'], report['style_high_weight']), ('neutral', .25))
        self.assertEqual(frame.mosaic[0, 0], 337)
        frame.mosaic[0, 1], frame.mosaic[1, 0] = 3, 43
        quads, _ = engine._prepare_quads(frame)
        self.assertEqual(quads[0, 0, 1], 10)
        with self.assertRaisesRegex(ValueError, 'black level'):
            engine.preview_from_frame(replace(frame, metadata=replace(frame.metadata, black_level=(0, 0, 4095))))
        self.assertFalse(backend._subtract_black(np.zeros((2, 2), 'u2'), (11, 23, 37), 'BGGR').any())

    def test_invalid_lens_tables_are_rejected_before_gpu_submission(self):
        frame = self.frame()
        self.camera.lens_correction_supported = True
        self.camera.lens_tables = lambda meta: (None, ([0.], [0.]))
        with self.assertRaisesRegex(ValueError, 'aberration tables'):
            self.flow.preview.preview_from_frame(frame)
        with patch.object(Developer, '_runner', return_value='test'), patch.object(backend, '_run_jobs') as submit:
            with self.assertRaisesRegex(ValueError, 'aberration tables'):
                Developer(registry=self.models).preview_pixels(frame, RenderOptions())
            submit.assert_not_called()

    def test_template_mapping_and_plain_encoder(self):
        (self.root/'lab.prefix.z').write_bytes(zlib.compress(raw_header()))
        (self.root/'lab.exif.z').write_bytes(zlib.compress(b''))
        layout = rc.TemplateTagLayout(self.camera.rw2_layout.maxima)
        provider = rc.SingleShellTemplateProvider(self.root, layout=layout)
        self.writer.read_render_tags = provider.read_render_tags
        self.writer.select_template = provider.select_template_id
        self.assertEqual(provider.read_render_tags('lab'), rc.TemplateRenderTags(None, (4095, 4080, 4090), None))
        alternate = rc.SingleShellTemplateProvider(self.root, layout=rc.TemplateTagLayout(self.camera.rw2_layout.black))
        self.assertEqual(alternate.read_render_tags('lab').maxima, (11, 23, 37))
        data = np.full((24, 24), 350, dtype=np.uint16)
        info = rc.SourceRawInfo(np.zeros(4), 4095, 1., 4095., 'BGGR', data.shape, [2., 1., 1.5], xyz_to_cam=np.eye(3))
        path = self.root/'source.arw'
        path.write_bytes(b'input')
        raw = SimpleNamespace(raw_image_visible=data, sizes=None)
        with patch('raw_converter.pipeline.rawpy.imread', return_value=nullcontext(raw)), \
                patch.object(self.source, 'read_raw_info', return_value=info):
            frame = rc.convert_to_frame(path, registry=self.converter, home=self.root)
        self.assertEqual(frame.metadata.camera_model, 'LAB12')
        self.assertEqual(frame.metadata.wb_levels, (2048, 1024, 1536))
        self.assertEqual(frame.metadata.source_style, 11)
        self.assertEqual(frame.metadata.black_level, 23)
        self.assertIsNone(frame.metadata.digital_gains)
        pair = self.converter.get_pair(self.source.source_id, 'LAB12')
        plan = self.mapper.resolve_plan(dict(ISO=50), info, pair, self.writer, 'auto')
        geometry = self.source.compute_crop_geometry(None, data.shape, self.writer.spec)

        class PlainEncoder:
            def encode(self, mosaic, work_dir, *, home):
                return [mosaic.tobytes()]

        mapped, chunks = self.mapper.map_and_encode_rw2(data, info, geometry, self.writer.spec, plan,
                                                         PlainEncoder(), work_dir=self.root, home=self.root)
        self.assertEqual(chunks, [frame.mosaic.tobytes()])
        self.assertTrue(np.all(mapped.mosaic == 373))

    def test_capabilities_and_model_mismatch_before_decode(self):
        caps = self.flow.capabilities()
        self.assertEqual(caps['default_target_model'], 'LAB12')
        self.assertEqual(caps['target_models'][0]['output_modes'], ['rw2_only', 'jpg_only', 'rw2_and_jpg'])
        self.assertEqual(caps['developer_models']['LAB12']['default_photo_style'], 'neutral')
        recipe = validate_recipe({}, converter_registry=self.converter, developer_registry=self.models)
        self.assertEqual((recipe['target_model'], recipe['photo_style']), ('LAB12', 'neutral'))
        self.camera.rw2_layout = None
        self.assertEqual(self.flow.capabilities()['target_models'][0]['output_modes'], ['rw2_only', 'jpg_only'])
        self.writer.spec = replace(self.writer.spec, wb_unit=256)
        with self.assertRaisesRegex(ValueError, '白平衡单位'):
            self.flow.require_target('LAB12', 'jpg_only')
        self.writer.spec = replace(self.writer.spec, raw_max=16383, wb_unit=1024)
        self.assertEqual(self.flow.capabilities()['target_models'][0]['output_modes'], ['rw2_only'])
        with self.assertRaisesRegex(ValueError, 'LAB12.*Bayer'):
            self.flow.process_file(self.root/'missing.arw', self.root, output_mode='jpg_only')

    def test_writer_only_never_borrows_other_models_styles(self):
        models = LumixModelRegistry()
        kwargs = dict(converter_registry=self.converter, developer_registry=models)
        self.assertEqual(validate_recipe({'wb_temp': 5}, **kwargs)['target_model'], 'LAB12')
        self.assertFalse(PhotoWorkflow(**kwargs).bundle_status()['available'])
        models.register(S5M2CameraProfile())
        flow = PhotoWorkflow(**kwargs)
        self.assertFalse(flow.capabilities()['target_models'][0]['can_preview'])
        self.assertEqual(flow.bundle_status()['model_id'], 'LAB12')
        self.assertFalse(flow.bundle_status()['available'])
        with self.assertRaisesRegex(ValueError, 'photo style'):
            validate_recipe({'target_model': 'LAB12', 'photo_style': 'vivid'}, **kwargs)

    @unittest.skipUnless(shutil.which('node'), 'Node required for Studio controls')
    def test_webgl_exposure_follows_each_camera_at_all_slider_stops(self):
        script = """
            import {readFileSync} from 'node:fs';
            import {displayBrightness} from './web/webgl_renderer.js';
            const responses=JSON.parse(readFileSync(0,'utf8'));
            console.log(JSON.stringify(responses.map(r=>Array.from({length:121},
                (_,i)=>displayBrightness(2**((i-60)/20),r)))));
        """
        policies = [camera.cnv2_brightness for camera in (S5M2CameraProfile(), self.camera)]
        responses = [preview_exposure(policy, 1.25) for policy in policies]
        self.assertEqual(list(map(len, responses)), [1, 121])
        result = subprocess.run(['node', '--input-type=module', '-e', script], cwd=rc.HOME,
                                input=json.dumps(responses), text=True, capture_output=True, check=True)
        for actual, policy in zip(json.loads(result.stdout), policies, strict=True):
            self.assertEqual(actual, [f32(policy(2**(step/20), 1.25)) for step in range(-60, 61)])
