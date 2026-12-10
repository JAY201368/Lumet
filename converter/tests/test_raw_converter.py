"""Producer contract, camera/target/strategy extension points and native pixel parity."""
import ast
from contextlib import nullcontext
from dataclasses import replace
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import zlib

import numpy as np
import rawpy

import lumix_raw_contract as contract
from platform_support import encoder_path, run_tool
import raw_converter as rc
from raw_converter import native_engine
from raw_converter.mappers.dual_illuminant_matrix import DualIlluminantMatrixMapper, choose_profile
from raw_converter.sources.nikon_zf import NikonZfAdapter
from raw_converter.targets.s5m2 import S5M2Rw2Writer
from raw_converter.targets import rw2_container

HOME = rc.HOME
TARGET_ASSETS = HOME/'assets/targets/DC-S5M2'
SAMPLE = HOME.parent/'Samples/nef/daylight/iso800.nef'
DIGEST = 'd4442a2bf65655d2227624d129c7e9426181cddb500376b6291f04084d478a64'


class ContractTests(unittest.TestCase):
    def test_crop_exif_and_temperature(self):
        crop = contract.SensorCrop(2, 4, 16, 12)
        self.assertEqual(crop.as_dict(), dict(left=2, top=4, width=16, height=12))
        self.assertEqual(crop.as_libraw_dict(), dict(crop_left_margin=2, crop_top_margin=4, crop_width=16, crop_height=12))
        fields = dict(camera='Mock', lens=None, iso=64, shutter='1/4 s', aperture='f/2',
                      focal_length='24 mm', focal_length_35mm='24 mm', taken_at=None, orientation=1, source_kind='arw')
        self.assertEqual(contract.PhotoExifSummary(**fields).as_dict(), fields)
        for kelvin, position in ((100, 0), (3000, 256), (4500, 448), (5000, 512),
                                 (6000, 582), (6500, 618), (7500, 725), (1e9, 65535)):
            self.assertEqual(contract.kelvin_position(kelvin), position)
        for invalid in (0, -1, float('nan'), float('inf')):
            with self.assertRaises(ValueError):
                contract.kelvin_position(invalid)

    def test_bayer_validation(self):
        for phase, name in enumerate(('RGGB', 'GRBG', 'GBRG', 'BGGR')):
            pattern = np.array([0, 1, 3, 2])[np.arange(4) ^ phase].reshape(2, 2)
            self.assertEqual(contract.bayer_phase_xor(name.lower()), phase)
            for desc in (b'RGBG', 'RGBG'):
                self.assertEqual(contract.normalize_bayer_pattern(pattern, desc), name)
        for raw in (None, [[0, 1, 2, 3]], [[0, -1], [1, 2]], [[0, 4], [1, 2]], [[0, 0], [1, 2]]):
            with self.assertRaises(ValueError):
                contract.normalize_bayer_pattern(raw, 'RGBG')
        with self.assertRaises(ValueError):
            contract.bayer_phase_xor('RGBW')

    def test_verified_sidecars(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/'raw.RW2'
            side = path.with_suffix('.json')
            check = lambda: contract.verify_neutral_conversion_sidecar(path, 'abc')
            self.assertFalse(check())
            neutral = dict(output_sha256='abc', lens_policy='neutral')
            self.assertEqual(rc.CONVERTER_NAME, 'Lumet')
            for origin in (dict(converter=rc.CONVERTER_NAME), dict(converter='Zf2Lumix'), dict(converter='raw_converter'),
                           dict(schema='lumix-raw-conversion/v1')):
                side.write_text(json.dumps(neutral | origin))
                self.assertTrue(check())
            for bad in ({}, [], None, neutral, neutral | dict(converter='other'),
                        neutral | dict(converter='Zf2Lumix', output_sha256='old'),
                        neutral | dict(converter='raw_converter', lens_policy='template')):
                side.write_text(json.dumps(bad))
                self.assertFalse(check())
            for malformed in (b'bad', b'\xff'):
                side.write_bytes(malformed)
                self.assertFalse(check())


def geometry(width, height, margin=0):
    crop = contract.SensorCrop(margin, margin, width-2*margin, height-2*margin)
    return rc.CropGeometry((height, width), crop, crop, crop, dict(x0=0, y0=0, x1=width-1, y1=height-1), crop)


def mhc_oracle(raw, black, scale, ceiling, src_phase, dst_phase, matrix, target, pedestal, maximum):
    """Apply 5×5 MHC convolution kernels to a same-parity padded source."""
    height, width = raw.shape
    levels = np.tile(np.array(black, np.float32).reshape(2, 2), (height//2, width//2))
    signal = (raw-levels)*scale
    x = np.r_[0, 1, :width, width-2, width-1]
    y = np.r_[0, 1, :height, height-2, height-1]
    windows = np.lib.stride_tricks.sliding_window_view(signal[np.ix_(y, x)], (5, 5))
    def interpolate(kernel):
        return np.einsum('yxij,ij->yx', windows, np.asarray(kernel, np.float32)/8).clip(0, ceiling)
    green = interpolate([[0,0,-1,0,0],[0,0,2,0,0],[-1,2,4,2,-1],[0,0,2,0,0],[0,0,-1,0,0]])
    other = interpolate([[0,0,-1.5,0,0],[0,2,0,2,0],[-1.5,0,6,0,-1.5],[0,2,0,2,0],[0,0,-1.5,0,0]])
    kernel = [[0,0,.5,0,0],[0,-1,0,-1,0],[-1,4,5,4,-1],[0,-1,0,-1,0],[0,0,.5,0,0]]
    horiz, vert = interpolate(kernel), interpolate(np.transpose(kernel))
    channels = [(signal, green, other), (horiz, signal, vert), (vert, signal, horiz), (other, green, signal)]
    output = np.empty_like(raw)
    def smooth(t):
        t = t.clip(0, 1)
        return t*t*(3-2*t)
    for site in range(4):
        sl = np.s_[site//2::2, site%2::2]
        rgb = np.stack([p[sl] for p in channels[src_phase ^ site]])
        col = (0, 1, 1, 2)[dst_phase ^ site]
        mapped = np.sum(rgb * matrix[:, col, None, None], axis=0)
        mapped *= 1 + smooth((rgb.max(axis=0)/ceiling-.94)/.06)*(np.float32(target)/ceiling-1)
        mapped += smooth((rgb[col]/ceiling-.985)/.015)*np.maximum(target-mapped, 0)
        output[sl] = np.rint(mapped+pedestal).clip(0, maximum)
    return output


class NativeTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.work = Path(temporary.name)

    def test_v2_cross_phase_and_signal_ranges(self):
        width, height = 28, 20
        raw = np.random.default_rng(534).integers(0, 1600, (height, width), dtype=np.uint16)
        black, scale, ceiling = [18, 28, 36, 40], 2.5, 3800.
        matrix = np.array([[.75, .0625, -.125], [.25, .875, .25], [-.0625, .125, .75]], np.float32)
        writer = S5M2Rw2Writer()
        mapper = DualIlluminantMatrixMapper()
        plan = rc.MappingPlan(np.full(3, 256), 512, (), dict(matrix=matrix), {})
        for src_phase, source in enumerate(contract.BAYER_PHASE_XOR):
            for dst_phase, dest in enumerate(contract.BAYER_PHASE_XOR):
                with self.subTest(source=source, dest=dest):
                    maximum = (4095, 65535)[dst_phase % 2]
                    target = replace(writer.spec, coded_size=(width, height), bayer_pattern=dest,
                                     raw_max=maximum, pedestal=32, target_ceiling=maximum-32)
                    info = rc.SourceRawInfo(np.array(black), 2047, scale, ceiling, source, raw.shape, [1.]*4)
                    expected = mhc_oracle(raw, black, scale, ceiling, src_phase, dst_phase, matrix,
                                          target.target_ceiling, 32, maximum)
                    for home in (HOME, self.work):  # Native executable and NumPy fallback.
                        result = mapper.map_mosaic(raw, info, geometry(width, height), target, plan,
                                                   region='full_shell', work_dir=self.work, home=home)
                        np.testing.assert_array_equal(result.mosaic, expected)

    def test_general_dimensions_and_pure_encode_bitstream(self):
        width, height = 6100, 8
        raw = np.random.default_rng(68).integers(0, 3500, (height, width), dtype=np.uint16)
        codec = rc.CodecParameters([2, 2048, 4050], [0, 2, 2050], [5 | (i << 16) for i in range(17)])
        matrix = np.eye(3, dtype=np.float32)
        mapped, fused, _, _ = native_engine.convert_and_encode_native(
            raw, geometry(width, height), [0]*4, 1, 4095, matrix, (width, height), (0, 0),
            codec, self.work, home=HOME, target_ceiling=4095, pedestal=0)
        np.testing.assert_array_equal(mapped, raw)
        bits = [p.read_bytes() for p in sorted(self.work.glob('*.bits'))]
        pure = self.work/'pure'
        pure.mkdir()
        self.assertEqual(native_engine.encode_pana8_stripes(mapped, codec, pure, home=HOME), fused)
        self.assertEqual([p.read_bytes() for p in sorted(pure.glob('*.bits'))], bits)
        self.assertFalse((self.work/'params.txt').read_text().startswith('V2'))

    def test_v2_rejects_invalid_parameters_and_v1_keeps_scale_limits(self):
        work = self.work
        raw = np.zeros((4, 4), np.uint16)
        raw.tofile(work/'src')
        native_engine.write_mapping_params(work/'params', geometry(4, 4), [0]*4, 2.5, 1000,
                                           np.eye(3), (4, 4), (0, 0), src_white=1023,
                                           dst_max=4095, pedestal=95, target_ceiling=4000)
        valid = (work/'params').read_text()
        command = [encoder_path(HOME), '--map', work/'src', work/'params', work/'out']
        for invalid in (valid.replace('V2 0 0', 'V2 0 4'), valid.replace('1023 4095', '0 4095'),
                        valid.replace('1023 4095', '1023 65536'), valid.replace('0 0 0 0', '0 1023 0 0'),
                        valid.replace('2.5 1000', '0 1000'), valid.replace('1000 4000', '4100 4000'),
                        valid.replace('4000 95', '4000 96'), valid.split('\n', 1)[1]):
            (work/'params').write_text(invalid)
            self.assertNotEqual(run_tool(command, capture_output=True).returncode, 0, invalid)

    def test_encode_rejects_invalid_inputs(self):
        work = self.work
        data, params, huff = (work/name for name in ('pixels', 'params', 'table'))
        data.write_bytes(bytes(64))
        huff.write_text(''.join(f'5 {i}\n' for i in range(17)))
        command = [encoder_path(HOME), '--encode', data, params, huff, work/'bin', work/'bits']
        for invalid in ('8 4\n1\n2 6', '8 4\n1\n0 6', '8 4\n2\n0 4\n4 4', '8 3\n1\n0 8',
                        '8 6\n1\n0 8', '32768 32768\n1\n0 32768', '32770 2\n1\n0 32770'):
            params.write_text(invalid)
            self.assertNotEqual(run_tool(command, capture_output=True).returncode, 0)
        params.write_text('8 4\n1\n0 8\n')
        self.assertEqual(run_tool(command, capture_output=True, check=True).stdout, 'encoded_samples=32 stripes=1\n')


class MockSony(rc.SourceCameraAdapter):
    source_id, brand, display_name = 'mock_sony_arw', 'Sony', 'Mock Sony'
    extensions, default_lens_name = ('.arw',), 'Sony lens'

    def read_metadata(self, path, *, home):
        return dict(Model=self.display_name, ISO=50, Orientation=6, ExposureTime=.25)

    def matches_metadata(self, exif):
        return exif['Model'] == self.display_name

    def read_raw_info(self, raw):
        return rc.SourceRawInfo(np.zeros(4), 4095, 1., 4095., 'BGGR', raw.raw_image_visible.shape, [1.]*4)

    def compute_crop_geometry(self, sizes, visible_shape, target):
        h, w = visible_shape
        return replace(geometry(w, h), output_crop=contract.SensorCrop(*target.active_inset, w, h))

    def format_exif_summary(self, exif, path):
        return contract.PhotoExifSummary(self.display_name, None, exif['ISO'], '1/4 s', None, None, None,
                                        None, exif['Orientation'], 'arw')


class GainMapper(rc.ColorMapperStrategy):
    strategy_id = 'gain'
    supported_modes = (rc.ModeOption('double', 'Double gain'),)

    def resolve_plan(self, exif, info, pair, writer, mode):
        return rc.MappingPlan(np.full(3, 256), 512, ('mock calibration',),
                              dict(gain=2), dict(calibration='test'))

    def map_mosaic(self, mosaic, info, geometry, target, plan, *, region, work_dir, home):
        # Reverse each BGGR quad onto the target RGGB grid.
        h, w = mosaic.shape
        flipped = mosaic.reshape(h//2, 2, w//2, 2)[:, ::-1, :, ::-1].reshape(h, w)
        active = flipped*plan.strategy_data['gain'] + target.pedestal
        if region == 'active_crop':
            return rc.MappedMosaic(active, contract.SensorCrop(0, 0, w, h))
        output = np.full(target.coded_size[::-1], target.pedestal, np.uint16)
        crop = geometry.output_crop
        output[crop.top:crop.top+h, crop.left:crop.left+w] = active
        return rc.MappedMosaic(output, crop)


class TemplateProviderTests(unittest.TestCase):
    def test_s5m2_selection_matches_legacy_profiles(self):
        profile = json.loads((HOME/'assets/profiles.json').read_text())
        provider = rc.S5M2TemplateProvider()
        anchors = profile['iso_anchors']
        self.assertEqual(provider.available_template_ids(), tuple(sorted(
            item['template'] for scene in profile['scenes'].values() for item in scene.values())))
        for scene, ctemp, opposite_ctemp in (('daylight', 455, 454), ('lowlight', 454, 455)):
            # The legacy function clips out-of-range ISOs before interpolation.
            wb = profile['scenes'][scene]['800']['source_wb']
            choices = [choose_profile(iso, wb, scene, profile)[2:4] for iso in range(anchors[0], anchors[-1]+1)]
            for iso in range(50, 102401):
                clipped = min(max(iso, anchors[0]), anchors[-1])
                expected, weight = choices[clipped - anchors[0]]
                ctx = rc.TemplateContext(iso, opposite_ctemp, warm_light_weight=weight)
                self.assertEqual(provider.select_template_id(ctx), expected, (scene, iso))
                self.assertEqual(provider.select_template_id(rc.TemplateContext(iso, ctemp)), expected, (scene, iso))
        self.assertEqual(provider.select_template_id(rc.TemplateContext(800, 455, .5)), 'lowlight_800')
        self.assertEqual(provider.select_template_id(rc.TemplateContext(800, 0, .5, 'daylight_100')), 'daylight_100')
        self.assertEqual(provider.select_template_id(rc.TemplateContext(800, 455, None, 'missing')), 'daylight_800')

    def test_s5m2_assets_work_without_pair_profile(self):
        home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        assets = home/'assets/targets/DC-S5M2'
        shutil.copytree(TARGET_ASSETS, assets)
        self.assertFalse((home/'assets/profiles.json').exists())
        writer = S5M2Rw2Writer(home=home)
        self.assertEqual(writer.template_provider.template_dir, (assets/'templates').resolve())
        profile = json.loads((HOME/'assets/profiles.json').read_text())
        np.testing.assert_array_equal(writer.spec.xyz_to_cam, profile['s5m2_xyz_to_cam'])
        template_id = writer.select_template(rc.TemplateContext(800, 455))
        first, second = (writer.load_template(template_id) for _ in range(2))
        self.assertEqual(first, second)
        self.assertEqual(first.template_id, 'daylight_800')
        first.prefix.clear()
        first.exif_app.clear()
        self.assertTrue(second.prefix and second.exif_app)
        tags = writer.read_render_tags(template_id)
        other = rc.S5M2TemplateProvider(home=home)
        self.assertIs(tags, other.read_render_tags(template_id))
        self.assertIsInstance(tags.wb_info, bytes)
        (assets/'templates/daylight_800.exif.z').unlink()
        self.assertNotIn(template_id, other.available_template_ids())
        with self.assertRaisesRegex(FileNotFoundError, r'daylight_800\.exif\.z'):
            writer.select_template(rc.TemplateContext(800, 455))

    def test_mapper_uses_calibration_without_template_keys(self):
        home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        profile = json.loads((HOME/'assets/profiles.json').read_text())
        iso, mode = 1132, 'auto'
        wb = profile['scenes']['lowlight']['800']['source_wb']
        matrix, levels, expected_id, weight, projection = choose_profile(iso, wb, mode, profile)
        for scene in profile['scenes'].values():
            for entry in scene.values():
                entry.pop('template')
        path = home/'calibration.json'
        path.write_text(json.dumps(profile))
        pair = rc.ConversionPairSpec('test', 'nikon_zf', 'DC-S5M2', 'dual_illuminant_matrix', path, profile['version'])
        writer = S5M2Rw2Writer()
        plan = DualIlluminantMatrixMapper().resolve_plan({'ISO': iso}, SimpleNamespace(camera_whitebalance=wb),
                                                         pair, writer, mode)
        np.testing.assert_array_equal(plan.strategy_data['matrix'], matrix)
        np.testing.assert_array_equal(plan.target_wb_levels, levels)
        self.assertEqual(plan.warm_light_weight, weight)
        self.assertEqual(plan.audit_fields['unclamped_wb_projection'], projection)
        self.assertIsNone(plan.preferred_template_id)
        self.assertEqual(writer.select_template(rc.TemplateContext(iso, plan.ctemp_position, plan.warm_light_weight)),
                         expected_id)


class RegistryTests(unittest.TestCase):
    def test_in_memory_provider_frame_and_rw2(self):
        class MemoryProvider(rc.Rw2TemplateProvider):
            def __init__(self):
                # Hold a sanitized shell purely in memory (no template files on the test home).
                templates = TARGET_ASSETS/'templates'
                self.prefix = zlib.decompress((templates/'daylight_800.prefix.z').read_bytes())
                self.exif = zlib.decompress((templates/'daylight_800.exif.z').read_bytes())
                self.contexts = []

            def available_template_ids(self):
                return ('memory',)

            def select_template_id(self, ctx):
                self.contexts.append(ctx)
                return 'memory'

            def load_shell(self, template_id):
                return rc.Rw2TemplateShell(template_id, bytearray(self.prefix), bytearray(self.exif))

            def read_render_tags(self, template_id):
                tags = rw2_container.root(self.prefix)
                return rc.TemplateRenderTags(tuple(tags.get(i) for i in (24, 25, 26)),
                                             tuple(tags.get(i) for i in (14, 15, 16)), tags.get(0x27))

        registry = rc.default_registry()
        source = MockSony()
        provider = MemoryProvider()
        writer = S5M2Rw2Writer(template_provider=provider)
        writer.spec = replace(writer.spec, model_id='DC-S9-MOCK', short_name='S9', display_name='Mock S9')
        mapper = GainMapper()
        pair = replace(registry.list_pairs()[0], pair_id='mock_pair', source_id=source.source_id,
                       target_model_id=writer.spec.model_id, strategy_id=mapper.strategy_id)
        registry.register_source(source)
        registry.register_target(writer)
        registry.register_mapper(mapper)
        registry.register_pair(pair)
        self.assertEqual(registry.supported_extensions(), ('.arw', '.nef'))
        self.assertEqual(registry.sources_for_extension('ARW'), [source])
        sony_pairs = {p.target_model_id: p for p in registry.pairs_for_source(source.source_id)}
        self.assertEqual(sony_pairs[writer.spec.model_id], pair)
        self.assertEqual(sony_pairs['DC-S5M2'].tier, 'sensor_family_pair')
        self.assertEqual(sony_pairs['DC-S5M2'].strategy_id, mapper.strategy_id)
        self.assertEqual(registry.get_pair('nikon_zf', writer.spec.model_id).tier, 'sensor_family_pair')
        self.assertEqual(len(registry.list_sources()), 2)
        self.assertEqual(len(registry.list_targets()), 2)
        self.assertEqual(registry.default_target_model(), 'DC-S5M2')
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            path = root/'fixture.ARW'
            path.touch()
            shutil.copy2(encoder_path(HOME), encoder_path(root))
            options = rc.ConversionOptions(target_model='DC-S9-MOCK', mode='double', include_previews=False)
            self.assertEqual(rc.collect_sources([root, path], registry=registry), [path])
            with patch.object(rawpy, 'imread', side_effect=AssertionError('probe decoded RAW pixels')):
                adapter, exif, summary = rc.probe_source(path, registry=registry)
                self.assertIs(adapter, source)
                self.assertEqual(summary.source_kind, 'arw')
            original_read = rawpy.imread
            mosaic = np.arange(256, dtype=np.uint16).reshape(16, 16)
            def open_raw(filename):
                if Path(filename) == path:
                    return nullcontext(SimpleNamespace(raw_image_visible=mosaic, sizes=None))
                return original_read(filename)
            with patch.object(rawpy, 'imread', side_effect=open_raw):
                frame = rc.convert_to_frame(path, options, registry=registry, region='active_crop', home=root)
                self.assertIsInstance(frame, contract.LumixRawFrame)
                expected = np.empty_like(mosaic)
                for y in range(2):
                    for x in range(2):
                        expected[y::2, x::2] = mosaic[1-y::2, 1-x::2]*2 + 512
                np.testing.assert_array_equal(frame.mosaic, expected)
                self.assertEqual(frame.metadata.crop, contract.SensorCrop(0, 0, 16, 16))
                self.assertEqual(frame.metadata.camera_model, 'DC-S9-MOCK')
                self.assertEqual((frame.metadata.iso, frame.metadata.exif.iso), (100, 50))
                self.assertEqual(frame.metadata.orientation, 6)
                self.assertFalse(frame.metadata.lens.correction_allowed)
                self.assertEqual(frame.warnings, ('mock calibration',))
                out, audit = rc.convert_to_rw2(path, root, options, registry=registry, home=root)
            self.assertEqual(out.name, 'fixture_S9.RW2')
            self.assertEqual(provider.contexts, [rc.TemplateContext(50, 512)]*2)
            self.assertEqual(frame.provenance['template_id'], 'memory')
            self.assertEqual(audit['template_id'], 'memory')
            self.assertEqual(frame.metadata.digital_gains, provider.read_render_tags('memory').digital_gains)
            self.assertFalse(list(root.rglob('*.z')))
            self.assertEqual(audit['pair_id'], pair.pair_id)
            self.assertEqual(audit['strategy'], mapper.strategy_id)
            self.assertEqual(audit['source_camera'], source.source_id)
            self.assertEqual(frame.provenance['calibration'], audit['calibration'])
            self.assertTrue(frame.provenance['direct_bypass'])
            self.assertTrue(contract.verify_neutral_conversion_sidecar(out, rc.sha(out)))
            with original_read(str(out)) as raw:
                np.testing.assert_array_equal(raw.raw_image[4:20, 4:20], expected)

    def test_container_target_bounds_iso_and_codec(self):
        writer = S5M2Rw2Writer()
        shell = writer.load_template('daylight_800')
        prefix, app = shell.prefix, shell.exif_app
        params = dict(coded_size=(8000, 5000), active_inset=(2, 6), min_processing_iso=200,
                      default_lens_name='Mock lens')
        crop = contract.SensorCrop(2, 6, 7996, 4988)
        rw2_container.prepare_metadata(prefix, app, {'ISO': 80}, [500, 256, 480], 'neutral', crop, **params)
        root = rw2_container.root(prefix)
        self.assertEqual(root.get(0x37), 200)
        self.assertEqual([root.get(t) for t in (4, 5, 6, 7)], [6, 2, 4994, 7998])
        exif = rw2_container.IFD(app, 6+rw2_container.root(app, 6).get(0x8769), 6)
        maker = rw2_container.IFD(app, exif.tags[0x927c][3]+12, 6)
        self.assertEqual(maker.get(0x51).split(b'\0')[0], b'Mock lens')
        for invalid in (replace(crop, left=0), replace(crop, top=4), replace(crop, width=7998),
                        replace(crop, height=4990)):
            with self.assertRaises(ValueError):
                rw2_container.prepare_metadata(prefix, app, {'ISO': 80}, [500, 256, 480], 'neutral', invalid, **params)
        root.set(0xa, 12)
        with self.assertRaises(ValueError):
            rw2_container.codec_parameters(prefix)
        params12 = rw2_container.codec_parameters(prefix, expected_bits=12)
        self.assertEqual(sum(params12[0]), 6008)
        with self.assertRaises(ValueError):
            rw2_container.codec_parameters(prefix, expected_size=(8000, 5000), expected_bits=12)

    def test_target_geometry_uses_spec(self):
        spec = replace(S5M2Rw2Writer().spec, active_max_size=(40, 32), active_inset=(2, 6))
        sizes = SimpleNamespace(width=80, height=64, crop_left_margin=4, crop_top_margin=4,
                                crop_width=72, crop_height=56, left_margin=0, top_margin=0, pixel_aspect=1)
        result = NikonZfAdapter().compute_crop_geometry(sizes, (64, 80), spec)
        self.assertEqual(result.source_effective_crop, contract.SensorCrop(20, 16, 40, 32))
        self.assertEqual(result.output_crop, contract.SensorCrop(2, 6, 40, 32))
        self.assertEqual(result.source_optical_bounds, dict(x0=18, y0=10, x1=61, y1=53))

    def test_pair_discovery(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            base = home/'assets/pairs/future'
            base.mkdir(parents=True)
            (home/'assets/profiles.json').write_bytes((HOME/'assets/profiles.json').read_bytes())
            assets = home/'assets/targets/DC-S5M2'
            assets.mkdir(parents=True)
            shutil.copyfile(TARGET_ASSETS/'spec.json', assets/'spec.json')
            fields = dict(pair_id='future', source_id='another', target_model_id='DC-S5M2',
                          strategy_id='dual_illuminant_matrix', version='2', profile_path='camera.json',
                          template_dir='templates')
            (base/'pair.json').write_text(json.dumps(fields))
            registry = rc.default_registry(home)
            pair = registry.get_pair('another', 'DC-S5M2')
            self.assertEqual(pair.profile_path, (base/'camera.json').resolve())
            self.assertEqual(pair.tier, 'direct_pair')
            self.assertFalse(hasattr(pair, 'template_dir'))
            self.assertEqual(len(registry.list_pairs()), 2)


@unittest.skipUnless(SAMPLE.is_file(), 'local ISO 800 calibration NEF required')
class RealParityTests(unittest.TestCase):
    def test_full_shell_and_active_crop_match_decoded_rw2(self):
        with tempfile.TemporaryDirectory() as directory:
            out, report = rc.convert_to_rw2(SAMPLE, directory)
            frame = rc.convert_to_frame(SAMPLE, rc.ConversionOptions(source_camera='nikon_zf'))
            self.assertFalse(frame.provenance['source_camera_overridden'])
            active = rc.convert_to_frame(SAMPLE, region='active_crop')
            with rawpy.imread(str(out)) as decoded:
                pixels = decoded.raw_image
                self.assertEqual(pixels.size, 24080064)
                self.assertEqual(sha256(pixels.tobytes()).hexdigest(), DIGEST)
                np.testing.assert_array_equal(frame.mosaic, pixels)
                crop = frame.metadata.crop
                np.testing.assert_array_equal(active.mosaic, pixels[crop.top:crop.top+crop.height,
                                                                   crop.left:crop.left+crop.width])
            self.assertEqual(frame.metadata.source_sha256, report['source_sha256'])
            self.assertEqual(frame.provenance['template_id'], report['template_id'])
            self.assertEqual(report['pair_tier'], 'direct_pair')
            self.assertEqual(report['calibration_tier'], 'direct_pair')
            self.assertEqual(frame.metadata.wb_levels, tuple(report['target_wb_levels']))
            self.assertEqual(frame.metadata.ctemp_tag, report['ctemp_position'])
            self.assertEqual(active.metadata.crop, contract.SensorCrop(0, 0, crop.width, crop.height))
            self.assertIsInstance(frame.metadata.wb_info, bytes)
            self.assertEqual(frame.mosaic.dtype, np.uint16)

    def test_pcs_override_roundtrips_real_sample(self):
        options = rc.ConversionOptions(strategy='pcs_matrix', include_previews=False)
        with tempfile.TemporaryDirectory() as directory:
            frame = rc.convert_to_frame(SAMPLE, options)
            out, report = rc.convert_to_rw2(SAMPLE, directory, options)
            with rawpy.imread(str(out)) as decoded:
                self.assertEqual(decoded.raw_image.size, 24080064)
                np.testing.assert_array_equal(frame.mosaic, decoded.raw_image)
                np.testing.assert_array_equal(decoded.camera_whitebalance[:3], report['target_wb_levels'])
        self.assertEqual(report['decoded_samples'], 24080064)
        self.assertEqual(report['raw_roundtrip_mismatch_count'], 0)
        for audit in (report, frame.provenance):
            self.assertEqual(audit['strategy'], 'pcs_matrix')
            self.assertEqual(audit['pair_tier'], 'pcs')
            self.assertEqual(audit['calibration_tier'], 'pcs_libraw_fallback')
            self.assertEqual(audit['template_id'], 'daylight_800')
            self.assertIsNone(audit['warm_light_weight'])
            self.assertTrue(any('通用 PCS (XYZ)' in warning for warning in audit['warnings']))
        # The native S5M2 ISO 800 daylight control reports R/G/B WB levels of 588/256/353.
        self.assertEqual(frame.metadata.wb_levels, tuple(report['target_wb_levels']))
        self.assertEqual(frame.metadata.wb_levels[1], 256)
        np.testing.assert_allclose(frame.metadata.wb_levels, [588, 256, 353], rtol=.03)


class BoundaryTests(unittest.TestCase):
    def test_import_boundaries(self):
        forbidden = {'raw_developer', 'jpeg_export', 'studio_server', 'studio_store', 'studio_app', 'converter', 'rw2'}
        paths = [HOME/'lumix_raw_contract.py', *(HOME/'raw_converter').rglob('*.py')]
        for path in paths:
            names = []
            for node in ast.walk(ast.parse(path.read_text())):
                if isinstance(node, ast.Import):
                    names.extend(alias.name for alias in node.names)
                elif isinstance(node, ast.ImportFrom) and not node.level:
                    names.append(node.module)
            deps = {n.split('.')[0] for n in names}
            self.assertFalse(deps & forbidden, path)
            if path.name == 'lumix_raw_contract.py':
                self.assertFalse(deps - sys.stdlib_module_names - {'numpy'}, deps)
        env = dict(os.environ, PYTHONPATH=str(HOME))
        subprocess.run([sys.executable, '-S', '-c', 'import lumix_raw_contract'], check=True, env=env)
        subprocess.run([sys.executable, '-c', f'import raw_converter, sys; assert not ({forbidden!r} & sys.modules.keys())'],
                       check=True, env=env)


if __name__ == '__main__':
    unittest.main()
