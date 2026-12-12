"""Verify color math, RAW sampling on several CFAs and real PCS mapper compatibility."""

from contextlib import redirect_stderr, redirect_stdout
import hashlib
from io import StringIO
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import cv2
import numpy as np
from PIL import Image
import rawpy

import calibrate_pcs as pcs
from raw_converter import ConversionPairSpec, PcsMatrixMapper, load_pcs_calibration
from raw_converter.targets.s5m2 import S5M2Rw2Writer


ROOT = Path(__file__).resolve().parents[2]
ZF_DAY = ROOT / 'Samples/nef/daylight/iso800.nef'
ZF_WARM = ROOT / 'Samples/nef/lowlight/iso800.nef'
S5M2_DAY = ROOT / 'Samples/rw2/daylight/iso800.rw2'
S5M2_WARM = ROOT / 'Samples/rw2/lowlight/iso800.rw2'
PAIR = ConversionPairSpec('test_pcs', 'nikon_zf', 'DC-S5M2', 'pcs_matrix', tier='pcs')
CORNERS = np.array([[20, 15], [320, 15], [320, 215], [20, 215]])
BAYER_PATTERNS = {
    'RGGB': [[0, 1], [3, 2]], 'BGGR': [[2, 1], [3, 0]],
    'GRBG': [[1, 0], [2, 3]], 'GBRG': [[1, 2], [0, 3]],
}
XTRANS_PATTERN = [
    [1, 2, 1, 1, 0, 1], [0, 1, 0, 2, 1, 2], [1, 2, 1, 1, 0, 1],
    [1, 0, 1, 1, 2, 1], [2, 1, 2, 0, 1, 0], [1, 0, 1, 1, 2, 1],
]
MATRIX = np.array([[.6, .04, .02], [.06, .75, .04], [.05, .08, .62]])


class SyntheticRaw:
    """Flat patch pixels with distinct green site signals and black offsets."""

    def __init__(self, pattern, bit_depth=14, *, warm=False, gain=1.0):
        self.color_desc = b'RGBG' if np.max(pattern) == 3 else b'RGB'
        self.raw_pattern = np.array(pattern, dtype=np.uint8)
        self.black_level_per_channel = np.array([33, 71, 53, 117])
        self.white_level = (1 << bit_depth) - 1
        self.camera_white_level_per_channel = [self.white_level - 8, 0, 0, 0]
        self.camera_whitebalance = [1.2, 1.0, 1.1, 1.0]
        self.rgb_xyz_matrix = np.vstack((MATRIX, [0, 0, 0]))

        y, x = np.indices((230, 340))
        patches = np.clip((y - 15) // 50, 0, 3) * 6 + np.clip((x - 20) // 50, 0, 5)
        colors = self.raw_pattern[y % self.raw_pattern.shape[0], x % self.raw_pattern.shape[1]]
        self.raw_colors_visible = colors
        matrix = np.diag([1.15, 1., .73]) @ MATRIX if warm else MATRIX
        bit_scale = 4.0 if bit_depth == 12 else min(1.0, 16383.0 / self.white_level)
        rgb = np.rint((pcs.REFERENCE_XYZ @ matrix.T) * (0.55 * gain * 16384 / bit_scale)).astype(int)
        signals = np.column_stack((rgb, rgb[:, 1] + 17))
        if self.color_desc == b'RGBG':
            signals[:, 1] -= 17
        self.expected_rgb = rgb * bit_scale / 16384
        self.raw_image_visible = (signals[patches, colors] + self.black_level_per_channel[colors]).astype(np.uint16)

        preview = np.full((24, 3), 125, dtype=np.uint8)
        preview[12:15] = [[42, 64, 155], [42, 155, 64], [155, 42, 64]]
        preview[18:] = np.array([225, 193, 161, 129, 97, 65])[:, None]
        self.preview = preview[patches].copy()
        self.postprocess_args = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        pass

    def postprocess(self, **kwargs):
        self.postprocess_args = kwargs
        # Model LibRaw's green-site collapse and invalidate the live buffers and metadata.
        self.raw_pattern[self.raw_pattern == 3] = 1
        self.raw_colors_visible[self.raw_colors_visible == 3] = 1
        self.raw_image_visible.fill(0)
        self.black_level_per_channel.fill(255)
        self.camera_white_level_per_channel[:] = [1, 1, 1, 1]
        self.white_level = 1
        self.camera_whitebalance[:] = [1.0] * 4
        self.rgb_xyz_matrix.fill(0)
        return self.preview.copy()


def run_cli(*args):
    stdout, stderr = StringIO(), StringIO()
    with redirect_stdout(stdout), redirect_stderr(stderr):
        status = pcs.cli([str(arg) for arg in args])
    return status, stdout.getvalue(), stderr.getvalue()


def resolve(home, camera_wb, iso=800, mode='auto', writer=None):
    info = SimpleNamespace(camera_whitebalance=camera_wb)
    return PcsMatrixMapper(home=home).resolve_plan({'ISO': iso}, info, PAIR,
                                                  writer or S5M2Rw2Writer(), mode)


class ColorMathTests(unittest.TestCase):
    def test_reference_xyz(self):
        xyz = pcs.reference_xyz_d65()
        self.assertEqual(xyz.shape, (24, 3))
        self.assertTrue(np.all(np.isfinite(xyz) & (xyz > 0)))
        self.assertTrue(np.all(np.diff(xyz[18:, 1]) < 0))
        np.testing.assert_allclose(xyz[18], [.86, .90, .96], atol=.013, rtol=0)
        np.testing.assert_allclose(xyz[23], .03, atol=.006, rtol=0)

    def test_fit_column_convention_and_rank(self):
        xyz = pcs.reference_xyz_d65()
        matrix, diagnostics = pcs.fit_weighted_matrix(xyz, xyz @ MATRIX.T)
        np.testing.assert_allclose(matrix, MATRIX, atol=1e-12, rtol=0)
        self.assertEqual(diagnostics['rank'], 3)
        self.assertLess(max(diagnostics['rmse_by_channel']), 1e-12)
        with self.assertRaisesRegex(ValueError, 'Rank-deficient'):
            pcs.fit_weighted_matrix(np.ones((24, 3)), xyz)
        with self.assertRaisesRegex(ValueError, 'Singular PCS matrix'):
            pcs.fit_weighted_matrix(xyz, np.ones((24, 3)))

    def test_projection_of_tilted_chart(self):
        corners = np.array([[220, 27], [405, 167], [260, 316], [57, 173]])
        quads = pcs.project_corners_to_quads(corners)
        self.assertEqual(quads.shape, (24, 4, 2))
        np.testing.assert_allclose(quads[[0, 5, 23, 18], [0, 1, 2, 3]], corners, atol=1e-9)
        for quad in quads:
            self.assertTrue(cv2.isContourConvex(quad.astype(np.float32)))
        row_grid = quads.reshape(4, 6, 4, 2)
        np.testing.assert_array_equal(row_grid[:, :-1, 1], row_grid[:, 1:, 0])
        np.testing.assert_array_equal(row_grid[:-1, :, 3], row_grid[1:, :, 0])
        with self.assertRaisesRegex(ValueError, 'convex'):
            pcs.project_corners_to_quads(corners[[0, 2, 1, 3]])


class ExtractionTests(unittest.TestCase):
    def extract(self, raw, **kwargs):
        with patch.object(pcs.rawpy, 'imread', return_value=raw):
            return pcs.extract_raw_chart_samples(Path('synthetic.raw'), corners=CORNERS, **kwargs)

    def test_all_bayer_patterns_in_both_bit_depths(self):
        for name, pattern in BAYER_PATTERNS.items():
            for bits in (12, 14):
                with self.subTest(pattern=name, bits=bits):
                    raw = SyntheticRaw(pattern, bit_depth=bits)
                    samples = self.extract(raw, inner_scale=0.48)
                    np.testing.assert_array_equal(samples['cam_rgb_norm'], raw.expected_rgb)
                    expected_wb = np.median(raw.expected_rgb[18:22, 1:2] / raw.expected_rgb[18:22], axis=0)
                    np.testing.assert_array_equal(samples['source_wb'], expected_wb)
                    self.assertEqual(samples['raw_pattern'], pattern)
                    self.assertEqual(samples['camera_whitebalance'], [1.2, 1.0, 1.1])
                    self.assertEqual(samples['camera_white_level_per_channel'], [(1 << bits) - 9, 0, 0, 0])
                    np.testing.assert_array_equal(samples['libraw_xyz_to_cam'], MATRIX)
                    np.testing.assert_array_equal(samples['rgb_xyz_matrix'], np.vstack((MATRIX, [0, 0, 0])))
                    self.assertEqual(samples['clipped_pixels'], 0)
                    self.assertNotIn(3, raw.raw_colors_visible)
                    self.assertEqual(raw.postprocess_args, dict(use_camera_wb=True, no_auto_bright=False,
                                                               output_bps=8, half_size=False, user_flip=0))
                    if name == 'RGGB':
                        self.assertTrue(any(row[1] != row[3] for row in samples['pixel_counts']))

    def test_three_channel_xtrans_and_high_white_level(self):
        raw = SyntheticRaw(XTRANS_PATTERN, bit_depth=16)
        samples = self.extract(raw)
        self.assertEqual(samples['channel_indices'], [0, 1, 2])
        self.assertEqual(samples['bit_scale_to_14bit'], 16383 / 65535)
        np.testing.assert_array_equal(samples['cam_rgb_norm'], raw.expected_rgb)

    def test_per_channel_clipping_and_override(self):
        for allow in (False, True):
            raw = SyntheticRaw(BAYER_PATTERNS['RGGB'], bit_depth=12)
            raw.raw_image_visible[40, 44] = raw.camera_white_level_per_channel[0]
            raw.raw_image_visible[41, 45] = raw.white_level
            if allow:
                samples = self.extract(raw, allow_clipped=True)
                self.assertEqual(samples['clipped_counts'][0], [1, 0, 1, 0])
                self.assertEqual(samples['clipped_pixels'], 2)
                self.assertIn('#1 Dark Skin (2 clipped pixels)', samples['warnings'][0])
            else:
                with self.assertRaisesRegex(ValueError, r'#1 Dark Skin \(2 clipped pixels\).*--allow-clipped'):
                    self.extract(raw)

    def test_rejects_unordered_neutrals_and_wrong_primaries(self):
        for issue, message in (('raw', 'RAW neutral green ramp'), ('preview', 'Preview neutral luminance'),
                               ('primary', 'Blue.*Green.*Red')):
            with self.subTest(issue=issue):
                raw = SyntheticRaw(BAYER_PATTERNS['RGGB'])
                if issue == 'raw':
                    raw.raw_image_visible[165:215, 70:120] = raw.raw_image_visible[165:215, 20:70]
                elif issue == 'preview':
                    raw.preview[165:215, 70:120] = raw.preview[165:215, 20:70]
                else:
                    raw.preview[115:165, 20:70] = [160, 40, 40]
                with self.assertRaisesRegex(ValueError, message):
                    self.extract(raw)

    def test_rejects_invalid_patch_area_and_bounds(self):
        raw = SyntheticRaw(BAYER_PATTERNS['RGGB'])
        with patch.object(pcs.rawpy, 'imread', return_value=raw):
            with self.assertRaisesRegex(ValueError, 'below 100 pixels'):
                pcs.extract_raw_chart_samples(Path('tiny.raw'), corners=CORNERS / 5)
        raw = SyntheticRaw(BAYER_PATTERNS['RGGB'])
        with patch.object(pcs.rawpy, 'imread', return_value=raw):
            with self.assertRaisesRegex(ValueError, 'inside the visible RAW'):
                pcs.extract_raw_chart_samples(Path('outside.raw'), corners=CORNERS + [25, 0])


class CliTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.output = self.home / 'assets/sources/nikon_zf/pcs.json'
        self.day = self.home / 'day.nef'
        self.day_400 = self.home / 'day400.nef'
        self.warm = self.home / 'warm.nef'
        for path in (self.day, self.day_400, self.warm):
            path.write_bytes(path.name.encode())
        self.corners = self.home / 'corners.json'
        self.corners.write_text(json.dumps({
            self.day.name: CORNERS.tolist(), str(self.warm): CORNERS.tolist(),
            'daylight:400': CORNERS.tolist(), 'lowlight': (CORNERS + [40, 0]).tolist(),
            'daylight': (CORNERS + [40, 0]).tolist(),
        }))
        self.enterContext(patch.object(pcs.rawpy, 'imread', side_effect=self.mock_raw))

    def mock_raw(self, path):
        raw = SyntheticRaw(BAYER_PATTERNS['GBRG'], warm=Path(path) == self.warm,
                           gain=0.9 if Path(path) == self.day_400 else 1.0)
        raw.rgb_xyz_matrix[3] = np.nan
        return raw

    def check_pcs(self, args, scenes, iso_anchors=(), *, both=False):
        status, stdout, stderr = run_cli(*args, '-o', self.output, '--corners-json', self.corners)
        self.assertEqual(status, 0, stderr)
        self.assertIn('Verified measured PCS', stdout)
        data = json.loads(self.output.read_text())
        calibration = load_pcs_calibration(self.output)
        self.assertTrue(calibration.is_measured)
        self.assertEqual(tuple(calibration.illuminants), scenes)
        for scene in scenes:
            illuminant = calibration.illuminants[scene]
            self.assertEqual(illuminant.iso_anchors, iso_anchors if scene == 'daylight' else ())
            fields = data['illuminants'][scene]
            anchors = fields['by_iso'].values() if 'by_iso' in fields else [fields]
            for anchor in anchors:
                self.assertEqual('cam_to_xyz' in anchor, both)
                np.testing.assert_array_equal(anchor['reference_xyz'], pcs.WHITE_D65)
                self.assertEqual(anchor['illuminant_xyz'][1], 1.)
                self.assertTrue(np.all(np.array(anchor['illuminant_xyz']) > 0))
            for iso in iso_anchors or (800,):
                anchor, clamped = calibration.anchor(scene, iso)
                self.assertFalse(clamped)
                self.assertEqual(resolve(self.home, anchor.source_wb, iso, scene).audit_fields['calibration_tier'],
                                 'pcs_hybrid')
        return calibration

    def test_flat_daylight_only(self):
        self.check_pcs(['--daylight', self.day], ('daylight',))

    def test_flat_dual_both_report_and_overlays(self):
        report_path, overlay = self.home / 'report.json', self.home / 'overlay'
        calibration = self.check_pcs(['--daylight', self.day, '--lowlight', self.warm, '--fit-direction', 'both',
                                      '--daylight-kelvin', '6000', '--lowlight-kelvin', '3000',
                                      '--calibration-source', 'test_chart', '--report', report_path,
                                      '--debug-overlay', overlay], ('daylight', 'lowlight'), both=True)
        self.assertEqual(calibration.calibration_source, 'test_chart')
        self.assertEqual(calibration.anchor('daylight', 800)[0].illuminant_kelvin, 6000)
        self.assertEqual(calibration.anchor('lowlight', 800)[0].illuminant_kelvin, 3000)
        report = json.loads(report_path.read_text())
        self.assertEqual(report['fit_direction'], 'both')
        self.assertEqual(len(report['reference_xyz']), 24)
        for entry, path in zip(report['inputs'], (self.day, self.warm), strict=True):
            self.assertEqual(entry['path'], str(path.resolve()))
            self.assertEqual(entry['sha256'], hashlib.sha256(path.read_bytes()).hexdigest())
            self.assertEqual(entry['detection']['method'], 'manual_corners')
            self.assertEqual(entry['rgb_xyz_matrix'][3], [None, None, None])
            self.assertEqual(len(entry['pixel_counts']), 24)
            self.assertEqual(len(entry['clipped_counts']), 24)
            self.assertEqual(entry['clipped_pixels'], 0)
            self.assertEqual(len(entry['fits']['cam_to_xyz']['rmse_by_channel']), 3)
            with Image.open(entry['overlay_path']) as png:
                self.assertEqual((png.format, png.size), ('PNG', (340, 230)))
                png.verify()
        self.assertEqual(len(list(overlay.glob('*.png'))), 2)

    def test_multi_iso_anchors_and_interpolation(self):
        calibration = self.check_pcs(['--daylight', f'800={self.day}', '--daylight', f'400={self.day_400}',
                                      '--lowlight', self.warm], ('daylight', 'lowlight'), (400, 800))
        mid, clamped = calibration.anchor('daylight', 600)
        self.assertFalse(clamped)
        self.assertEqual(resolve(self.home, mid.source_wb, 600).audit_fields['calibration_tier'], 'pcs_hybrid')
        self.assertTrue(calibration.anchor('daylight', 1600)[1])

    def test_invalid_arguments_leave_existing_calibration(self):
        self.output.parent.mkdir(parents=True)
        self.output.write_text('previous calibration')
        for args, message in (
            (['--daylight', self.day, '--daylight', f'800={self.day}'], 'cannot mix'),
            (['--daylight', f'800={self.day}', '--daylight', f'0800={self.day}'], 'duplicate ISO 800'),
            (['--daylight', f'0={self.day}'], 'positive integer'),
            (['--daylight', self.day, '--daylight', self.day], 'multiple bare paths'),
            (['--daylight', self.day, '--inner-scale', '.1'], '--inner-scale'),
            (['--daylight', self.day, '--inner-scale', 'nan'], '--inner-scale'),
        ):
            with self.subTest(args=args):
                status, _, stderr = run_cli(*args, '-o', self.output)
                self.assertEqual(status, 2)
                self.assertIn(message, stderr)
                self.assertEqual(self.output.read_text(), 'previous calibration')

    def test_condition_warning_and_post_write_reload(self):
        real_fit = pcs.fit_weighted_matrix

        def fit(source, target):
            matrix, diagnostics = real_fit(source, target)
            return matrix, dict(diagnostics, condition_number=21.0)

        report = self.home / 'report.json'
        with patch.object(pcs, 'fit_weighted_matrix', side_effect=fit), \
                patch.object(pcs, 'load_pcs_calibration', wraps=load_pcs_calibration) as load:
            status, _, stderr = run_cli('--daylight', self.day, '--corners-json', self.corners,
                                        '-o', self.output, '--report', report)
            self.assertEqual(status, 0, stderr)
            self.assertEqual(load.call_args.args, (self.output,))
        self.assertIn('condition number 21.00 exceeds 20', stderr)
        self.assertEqual(len(json.loads(report.read_text())['warnings']), 1)
        anchor, _ = load_pcs_calibration(self.output).anchor('daylight', 800)
        self.assertEqual(resolve(self.home, anchor.source_wb).audit_fields['calibration_tier'], 'pcs_hybrid')


@unittest.skipUnless(ZF_DAY.is_file() and ZF_WARM.is_file(), 'Zf ISO 800 daylight and lowlight NEFs are unavailable')
class RealSampleTests(unittest.TestCase):
    def test_zf_real_nefs_and_pcs_tiers(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            output = home / 'assets/sources/nikon_zf/pcs.json'
            overlay, report = home / 'overlay', home / 'report.json'
            status, _, stderr = run_cli('--daylight', ZF_DAY, '--lowlight', ZF_WARM, '-o', output,
                                        '--debug-overlay', overlay, '--report', report)
            self.assertEqual(status, 0, stderr)
            measured = load_pcs_calibration(output)
            self.assertTrue(measured.is_measured)
            self.assertEqual(set(measured.illuminants), {'daylight', 'lowlight'})
            diagnostics = json.loads(report.read_text())
            self.assertEqual(len(diagnostics['inputs']), 2)
            for entry in diagnostics['inputs']:
                self.assertEqual(entry['clipped_pixels'], 0)
                self.assertLess(entry['fits']['xyz_to_cam']['condition_number'], 20)
                self.assertEqual(entry['detection']['method'], 'opencv_mcc')
                with Image.open(entry['overlay_path']) as png:
                    self.assertEqual(png.format, 'PNG')
                    png.load()
            self.assertEqual(len(list(overlay.glob('*.png'))), 2)
            writer = S5M2Rw2Writer()
            writer.pcs_calibration = None
            wbs = {entry['illuminant']: entry['camera_whitebalance'] for entry in diagnostics['inputs']}
            for scene, wb in wbs.items():
                plan = resolve(home, wb, writer=writer)
                self.assertEqual(plan.audit_fields['calibration_tier'], 'pcs_hybrid')
                self.assertEqual(plan.audit_fields['projected_illuminant_side'], 'target')
                self.assertAlmostEqual(plan.warm_light_weight, 0. if scene == 'daylight' else .74, delta=.04)

            target = home / 'assets/targets/DC-S5M2/pcs.json'
            if S5M2_DAY.is_file() and S5M2_WARM.is_file():
                status, _, stderr = run_cli('--daylight', S5M2_DAY, '--lowlight', S5M2_WARM, '-o', target)
                self.assertEqual(status, 0, stderr)
            else:
                target.parent.mkdir(parents=True)
                target.write_text(json.dumps({
                    'version': '1.0.0', 'calibration_source': 'test_fixture_from_s5m2_spec', 'is_measured': True,
                    'illuminants': {'daylight': {'xyz_to_cam': writer.spec.xyz_to_cam.tolist()}},
                }))
            self.assertTrue(load_pcs_calibration(target).is_measured)
            for wb in wbs.values():
                self.assertEqual(resolve(home, wb, writer=writer).audit_fields['calibration_tier'], 'pcs_measured')

            with rawpy.imread(str(ZF_DAY)) as raw:
                np.testing.assert_array_equal(diagnostics['inputs'][0]['rgb_xyz_matrix'], raw.rgb_xyz_matrix)
                xyz = raw.rgb_xyz_matrix[:3].copy()
            if S5M2_DAY.is_file() and S5M2_WARM.is_file():
                output.unlink()
                for scene, wb in wbs.items():
                    info = SimpleNamespace(camera_whitebalance=wb, xyz_to_cam=xyz)
                    plan = PcsMatrixMapper(home=home).resolve_plan({'ISO': 800}, info, PAIR, writer, 'auto')
                    self.assertEqual(plan.audit_fields['projected_illuminant_side'], 'source')
                    self.assertAlmostEqual(plan.warm_light_weight, 0. if scene == 'daylight' else .74, delta=.04)
                    if scene == 'lowlight':
                        np.testing.assert_allclose(plan.target_wb_levels, [348, 256, 593], atol=12)
