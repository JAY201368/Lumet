"""Validate independent PCS profiles, mapping modes and registry precedence."""
from contextlib import redirect_stdout
from dataclasses import replace
from io import StringIO
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np

import raw_converter as rc
from raw_converter.__main__ import cli
from raw_converter.mappers.pcs_matrix import D65_KELVIN, D65_XYZ, PCS_VERSION, STDA_KELVIN, STDA_XYZ
from raw_converter.targets.s5m2 import S5M2Rw2Writer
from test_raw_converter import GainMapper, MockSony

SRC = np.array([[.9, .1, .02], [.03, 1.1, .05], [.01, .12, .8]])
DST = np.array([[.8, .07, .04], [.05, 1.3, .03], [.06, .04, .93]])
SRC_WARM = np.diag([1.15, 1., .9]) @ SRC
DST_WARM = np.diag([.9, 1., 1.1]) @ DST
HYBRID_WARNING = '当前机型组合部分使用通用 PCS (XYZ) 矩阵中转，色彩精度可能略低于机型对实测校准。'
FALLBACK_WARNING = '当前机型组合使用通用 PCS (XYZ) 矩阵中转，色彩精度低于针对机型对的实测校准。'
CLAMP_WARNING = 'ISO 超出 PCS 校准范围，使用最近边界的转换参数。'


def matrix_fields(matrix, **fields):
    return dict(xyz_to_cam=matrix.tolist(), **fields)


class CalibrationTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = self.home/'pcs.json'

    def write_profile(self, **illuminants):
        self.path.write_text(json.dumps(dict(version=PCS_VERSION, calibration_source='measured_colorchecker',
                                             illuminants=illuminants)), encoding='utf-8')
        return rc.load_pcs_calibration(self.path)

    def test_row_orientation_and_scalar_invariance(self):
        def compose(source, target):
            return rc.compose_pcs_matrix(rc.PcsAnchor.from_matrices(xyz_to_cam=source),
                                         rc.PcsAnchor.from_matrices(xyz_to_cam=target))

        transform = DST @ np.linalg.inv(SRC)
        src_white = SRC @ D65_XYZ
        neutral = src_white / src_white[1]
        expected = transform / (transform @ neutral)[1]
        result = compose(SRC, DST)
        self.assertEqual(result.dtype, np.float32)
        for rgb in (np.array([.7, .1, .3]), neutral):
            np.testing.assert_allclose(rgb @ result, expected @ rgb, rtol=1e-7)
        self.assertAlmostEqual((neutral @ result)[1], 1.0)
        np.testing.assert_array_equal(compose(.37*SRC, 2.41*DST), result)

    def test_measured_directions_preserved_without_inverse(self):
        reverse = np.array([[1.3, -.06, .03], [-.07, .94, .01], [.05, -.03, 1.1]])
        with patch.object(np.linalg, 'inv', side_effect=AssertionError('unexpected inversion')):
            calibration = self.write_profile(daylight=matrix_fields(SRC, cam_to_xyz=reverse.tolist(),
                                                                    source_wb=[4., 2., 3.]))
            anchor, clamped = calibration.anchor('daylight', 800)
            matrix = rc.compose_pcs_matrix(anchor, anchor)
        self.assertFalse(clamped)
        self.assertEqual(anchor.illuminant_kelvin, D65_KELVIN)
        np.testing.assert_array_equal(anchor.reference_xyz, D65_XYZ)
        np.testing.assert_array_equal(anchor.cam_to_xyz, reverse)
        np.testing.assert_array_equal(anchor.xyz_to_cam, SRC)
        np.testing.assert_array_equal(anchor.source_wb, [2., 1., 1.5])
        wb = anchor.effective_wb()
        wb[0] = 1
        self.assertEqual(anchor.source_wb[0], 2.)
        white = SRC @ STDA_XYZ
        np.testing.assert_allclose(anchor.effective_wb(STDA_XYZ), white[1] / white)
        expected = (SRC @ reverse).T
        expected /= (np.array([.5, 1., 2/3]) @ expected)[1]
        np.testing.assert_array_equal(matrix, expected.astype(np.float32))
        self.assertIs(calibration.anchor('lowlight', 800)[0], anchor)

    def test_iso_interpolation_one_or_both_directions(self):
        reverse = np.linalg.inv(DST)
        reverse_warm = reverse + np.diag([.05, -.01, .08])
        for first, second, expected_forward, expected_reverse in (
            (matrix_fields(DST), matrix_fields(DST_WARM), (DST + DST_WARM)/2, None),
            (dict(cam_to_xyz=reverse.tolist()), dict(cam_to_xyz=reverse_warm.tolist()),
             None, (reverse + reverse_warm)/2),
            (matrix_fields(DST), dict(cam_to_xyz=reverse_warm.tolist()),
             (DST + np.linalg.inv(reverse_warm))/2, None),
            (matrix_fields(DST, cam_to_xyz=reverse.tolist()),
             matrix_fields(DST_WARM, cam_to_xyz=reverse_warm.tolist()),
             (DST + DST_WARM)/2, (reverse + reverse_warm)/2),
        ):
            with self.subTest(first=first.keys(), second=second.keys()):
                calibration = self.write_profile(daylight=matrix_fields(SRC), lowlight=dict(by_iso={
                    '1600': dict(second, source_wb=[1., 1., 4.]),
                    '100': dict(first, source_wb=[2., 1., 2.]),
                }))
                illum = calibration.illuminants['lowlight']
                self.assertEqual(illum.iso_anchors, (100, 1600))
                anchor, clamped = illum.resolve_anchor(400)
                self.assertFalse(clamped)
                self.assertEqual(anchor.illuminant_kelvin, STDA_KELVIN)
                np.testing.assert_array_equal(anchor.reference_xyz, STDA_XYZ)
                forward = expected_forward if expected_forward is not None else np.linalg.inv(expected_reverse)
                reverse_expected = expected_reverse if expected_reverse is not None else np.linalg.inv(expected_forward)
                np.testing.assert_allclose(anchor.xyz_to_cam, forward)
                np.testing.assert_allclose(anchor.cam_to_xyz, reverse_expected)
                np.testing.assert_allclose(anchor.source_wb, np.sqrt([2, 1, 8]))
                for iso, expected, is_clamped in ((50, 100, True), (100, 100, False), (1600, 1600, False),
                                                  (3200, 1600, True)):
                    picked, clamped = illum.resolve_anchor(iso)
                    self.assertIs(picked, illum.by_iso[expected])
                    self.assertIs(clamped, is_clamped)

    def test_cache_tracks_edits_and_default_measurement_status(self):
        initial = self.write_profile(daylight=matrix_fields(SRC))
        self.assertTrue(initial.is_measured)
        self.assertIs(rc.load_pcs_calibration(self.path), initial)
        for provenance in ('dng_color_matrix', 'libraw_rgb_xyz'):
            replacement = self.path.with_suffix('.tmp')
            replacement.write_text(json.dumps(dict(version='2.0.0', calibration_source=provenance,
                                                   illuminants=dict(daylight=matrix_fields(DST)))))
            replacement.replace(self.path)
            calibration = rc.load_pcs_calibration(self.path)
            self.assertEqual(calibration.version, '2.0.0')
            self.assertEqual(calibration.calibration_source, provenance)
            self.assertFalse(calibration.is_measured)
            self.assertIsNot(calibration, initial)
            np.testing.assert_array_equal(calibration.anchor('daylight', 800)[0].xyz_to_cam, DST)

    def test_invalid_profiles_report_location(self):
        for fields, error in (
            (dict(lowlight=matrix_fields(SRC)), 'daylight'),
            (dict(daylight=matrix_fields(np.eye(2))), r'shape \(3, 3\)'),
            (dict(daylight=matrix_fields(np.zeros((3, 3)))), 'singular'),
            (dict(daylight=matrix_fields(SRC, cam_to_xyz=np.ones((3, 3)).tolist())), 'cam_to_xyz is singular'),
            (dict(daylight=dict(kelvin=0, xyz_to_cam=SRC.tolist())), 'illuminant_kelvin'),
            (dict(daylight=matrix_fields(SRC, kelvin=float('inf'))), 'illuminant_kelvin'),
            (dict(daylight=matrix_fields(SRC, reference_xyz=[1., 1., 0.])), 'reference_xyz'),
            (dict(daylight=matrix_fields(SRC, source_wb=[1., -1., 1.])), 'source_wb'),
            (dict(daylight=dict(by_iso={'0': matrix_fields(SRC)})), 'positive integer ISO'),
            (dict(daylight=dict(by_iso={})), 'at least one ISO'),
            (dict(daylight=matrix_fields(SRC, by_iso={'100': matrix_fields(SRC)})), 'single matrix anchor or by_iso'),
            (dict(daylight={}), 'requires xyz_to_cam or cam_to_xyz'),
        ):
            with self.subTest(error=error), self.assertRaisesRegex(ValueError, 'pcs.json.*' + error):
                self.write_profile(**fields)

    def test_extract_libraw_primary_rows(self):
        libraw = np.vstack((SRC, [np.nan, np.nan, np.nan]))
        extracted = rc.extract_libraw_xyz_to_cam(SimpleNamespace(rgb_xyz_matrix=libraw))
        self.assertEqual(extracted.dtype, np.float64)
        np.testing.assert_array_equal(extracted, SRC)
        libraw[0] = 0
        np.testing.assert_array_equal(extracted, SRC)
        self.assertIsNone(rc.extract_libraw_xyz_to_cam(SimpleNamespace()))
        for matrix in (libraw, np.nan*SRC, np.zeros((3, 3)), np.eye(2), 'invalid'):
            self.assertIsNone(rc.extract_libraw_xyz_to_cam(SimpleNamespace(rgb_xyz_matrix=matrix)))


class MapperTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.mapper = rc.PcsMatrixMapper(home=self.home)
        self.writer = S5M2Rw2Writer()
        self.writer.spec = replace(self.writer.spec, xyz_to_cam=DST)
        self.info = SimpleNamespace(xyz_to_cam=SRC, camera_whitebalance=[1.5, 1., 1.9, 1.])
        self.pair = rc.ConversionPairSpec('test_pcs', 'test_source', 'DC-S5M2', 'pcs_matrix', tier='pcs')

    def profile(self, side, daylight, lowlight=None):
        model = self.pair.source_id if side == 'sources' else self.pair.target_model_id
        path = self.home/'assets'/side/model/'pcs.json'
        path.parent.mkdir(parents=True, exist_ok=True)
        illuminants = dict(daylight=daylight)
        if lowlight is not None:
            illuminants['lowlight'] = lowlight
        path.write_text(json.dumps(dict(version=PCS_VERSION, calibration_source='measured_colorchecker',
                                        illuminants=illuminants)), encoding='utf-8')
        return path

    def check_dual_modes(self, weight, tier, source_origin, target_origin, iso=400):
        daylight, auto, lowlight = [
            self.mapper.resolve_plan({'ISO': iso}, self.info, self.pair, self.writer, mode)
            for mode in ('daylight', 'auto', 'lowlight')]
        day_matrix, matrix, warm_matrix = (p.strategy_data['matrix'] for p in (daylight, auto, lowlight))
        self.assertFalse(np.allclose(day_matrix, warm_matrix))
        np.testing.assert_allclose(matrix, (1-weight)*day_matrix + weight*warm_matrix, atol=1e-7)
        for plan, expected in zip((daylight, auto, lowlight), (0., weight, 1.)):
            audit = plan.audit_fields
            self.assertEqual(audit['pcs_version'], PCS_VERSION)
            self.assertEqual(audit['calibration_tier'], tier)
            self.assertEqual((audit['source_pcs_origin'], audit['target_pcs_origin']), (source_origin, target_origin))
            self.assertFalse(audit['single_illuminant_pcs'])
            self.assertAlmostEqual(audit['unclamped_wb_projection'], weight)
            self.assertAlmostEqual(audit['warm_light_weight'], expected)
            self.assertAlmostEqual(plan.warm_light_weight, expected)
            self.assertEqual(audit['matrix_row_rgb'], plan.strategy_data['matrix'].tolist())
            neutral = (1 / np.array(self.info.camera_whitebalance[:3])) @ plan.strategy_data['matrix'].astype(float)
            np.testing.assert_array_equal(plan.target_wb_levels, np.rint(256 * neutral[1]/neutral).astype(int))
            self.assertEqual(plan.ctemp_position, self.writer.estimate_ctemp_position(plan.target_wb_levels))
            self.assertEqual(plan.warnings, () if tier == 'pcs_measured' else (HYBRID_WARNING,))
        return daylight, auto, lowlight

    def test_measured_files_dual_iso_and_clamp(self):
        day_wb = [1.6, 1., 1.8]
        warm_wb_low, warm_wb_high = [1.2, 1., 3.], [1.1, 1., 4.]
        src_warm_high = np.diag([.94, 1.02, 1.1]) @ SRC_WARM
        source_file = self.profile('sources', matrix_fields(SRC, source_wb=day_wb), dict(by_iso={
            '100': matrix_fields(SRC_WARM, source_wb=warm_wb_low),
            '1600': matrix_fields(src_warm_high, source_wb=warm_wb_high),
        }))
        target_file = self.profile('targets', matrix_fields(DST), dict(by_iso={
            '100': matrix_fields(DST_WARM), '1600': matrix_fields(DST_WARM*1.1),
        }))
        warm_wb = np.sqrt(np.array(warm_wb_low)*warm_wb_high)
        self.info.camera_whitebalance = (np.array(day_wb)**.65 * warm_wb**.35).tolist()
        day, _, warm = self.check_dual_modes(.35, 'pcs_measured', 'measured_file', 'measured_file')
        for scene, plan in (('daylight', day), ('lowlight', warm)):
            src = rc.load_pcs_calibration(source_file).anchor(scene, 400)[0]
            dst = rc.load_pcs_calibration(target_file).anchor(scene, 400)[0]
            np.testing.assert_array_equal(plan.strategy_data['matrix'], rc.compose_pcs_matrix(src, dst))

        for iso, endpoint in ((50, 100), (6400, 1600)):
            with self.subTest(iso=iso):
                out = self.mapper.resolve_plan({'ISO': iso}, self.info, self.pair, self.writer, 'lowlight')
                edge = self.mapper.resolve_plan({'ISO': endpoint}, self.info, self.pair, self.writer, 'lowlight')
                np.testing.assert_array_equal(out.strategy_data['matrix'], edge.strategy_data['matrix'])
                self.assertIn(CLAMP_WARNING, out.warnings)
                self.assertNotIn(CLAMP_WARNING, edge.warnings)
                self.assertEqual(any('EXIF 保留拍摄 ISO' in w for w in out.warnings), iso == 50)

    def test_hybrid_dual_source(self):
        day_wb, warm_wb = np.array([1.6, 1., 1.8]), np.array([1.2, 1., 3.])
        self.profile('sources', matrix_fields(SRC, source_wb=day_wb.tolist()),
                     matrix_fields(SRC_WARM, source_wb=warm_wb.tolist()))
        self.info.camera_whitebalance = (day_wb**.7 * warm_wb**.3).tolist()
        self.check_dual_modes(.3, 'pcs_hybrid', 'measured_file', 'target_spec_xyz_to_cam')

    def test_hybrid_dual_target_projects_warm_white(self):
        self.profile('targets', matrix_fields(DST), matrix_fields(DST_WARM))
        day_white, warm_white = SRC @ D65_XYZ, SRC @ STDA_XYZ
        day_wb, warm_wb = day_white[1] / day_white, warm_white[1] / warm_white
        self.info.camera_whitebalance = (day_wb**.35 * warm_wb**.65).tolist()
        _, auto, _ = self.check_dual_modes(.65, 'pcs_hybrid', 'libraw_rgb_xyz', 'measured_file')
        self.assertEqual(self.writer.select_template(rc.TemplateContext(400, auto.ctemp_position,
                                                                         auto.warm_light_weight)), 'lowlight_400')

    def test_shared_pcs_reference_recovers_old_light_and_preserves_color(self):
        # Identical cameras, with only the target using a chart fit adapted to D65.
        from raw_converter.mappers.pcs_matrix import BRADFORD
        self.info.xyz_to_cam = DST
        adapt = np.linalg.solve(BRADFORD, np.diag((BRADFORD @ STDA_XYZ)/(BRADFORD @ D65_XYZ)) @ BRADFORD)
        def wb(light):
            signal = DST @ light
            return (signal[1]/signal).tolist()
        self.profile('targets', matrix_fields(DST, source_wb=wb(D65_XYZ)),
                     matrix_fields(3*DST @ adapt, source_wb=wb(STDA_XYZ), reference_xyz=D65_XYZ.tolist()))
        self.info.camera_whitebalance = wb(STDA_XYZ)
        plan = self.mapper.resolve_plan({'ISO': 800}, self.info, self.pair, self.writer, 'auto')
        self.assertAlmostEqual(plan.warm_light_weight, 1.)
        np.testing.assert_allclose(plan.strategy_data['matrix'], np.eye(3), atol=1e-6)
        self.assertEqual(plan.audit_fields['projected_illuminant_side'], 'source')

    def test_mixed_pcs_transfers_chart_residual_without_biasing_wb(self):
        # A common fitting residual must not create a color shift between identical sensors.
        from raw_converter.mappers.pcs_matrix import _estimate_warm
        day = rc.PcsAnchor.from_matrices(xyz_to_cam=SRC * 2)
        measured = rc.PcsAnchor.from_matrices(xyz_to_cam=SRC_WARM * 5, source_wb=[1.2, 1., 2.5],
                                              illuminant_xyz=STDA_XYZ)
        missing = _estimate_warm(day, day, measured, SRC * 7)
        np.testing.assert_allclose(missing.effective_wb(), day.effective_wb(STDA_XYZ))
        np.testing.assert_allclose(rc.compose_pcs_matrix(missing, measured), np.eye(3), atol=1e-6)
        fallback = _estimate_warm(day, day, measured, np.zeros((3, 3)))
        np.testing.assert_allclose(fallback.effective_wb(), day.effective_wb(STDA_XYZ))

    def test_adapter_and_writer_profiles_take_precedence(self):
        source_file = self.profile('sources', matrix_fields(DST))
        self.info.pcs_calibration = rc.load_pcs_calibration(source_file)
        source_file.write_text('invalid')
        target_file = self.profile('targets', matrix_fields(SRC))
        spec = target_file.with_name('spec.json')
        spec.write_bytes((rc.HOME/'assets/targets/DC-S5M2/spec.json').read_bytes())
        self.writer = S5M2Rw2Writer(spec_path=spec)
        self.assertIs(self.writer.pcs_calibration, rc.load_pcs_calibration(target_file))
        target_file.write_text('invalid')
        plan = self.mapper.resolve_plan({'ISO': 800}, self.info, self.pair, self.writer, 'auto')
        self.assertEqual(plan.audit_fields['calibration_tier'], 'pcs_measured')
        self.assertEqual(plan.audit_fields['source_pcs_origin'], 'adapter_profile')
        self.assertEqual(plan.audit_fields['target_pcs_origin'], 'measured_file')
        supplied = self.info.pcs_calibration
        self.assertIs(S5M2Rw2Writer(spec_path=spec, pcs_calibration=supplied).pcs_calibration, supplied)

    def test_fallback_modes_delegate_auto_template_to_ctemp(self):
        for mode, weight in (('auto', None), ('daylight', 0.0), ('lowlight', 1.0)):
            with self.subTest(mode=mode), patch.object(self.writer, 'estimate_ctemp_position', return_value=300):
                plan = self.mapper.resolve_plan({'ISO': 800}, self.info, self.pair, self.writer, mode)
                audit = plan.audit_fields
                self.assertEqual(audit['calibration_tier'], 'pcs_libraw_fallback')
                self.assertEqual(audit['source_pcs_origin'], 'libraw_rgb_xyz')
                self.assertEqual(audit['target_pcs_origin'], 'target_spec_xyz_to_cam')
                self.assertTrue(audit['single_illuminant_pcs'])
                self.assertIsNone(audit['unclamped_wb_projection'])
                self.assertEqual(plan.warm_light_weight, weight)
                self.assertEqual(audit['warm_light_weight'], weight)
                self.assertEqual(plan.warnings, (FALLBACK_WARNING,))
                src, dst = (rc.PcsAnchor.from_matrices(xyz_to_cam=m) for m in (SRC, DST))
                np.testing.assert_array_equal(plan.strategy_data['matrix'], rc.compose_pcs_matrix(src, dst))
                ctx = rc.TemplateContext(800, plan.ctemp_position, plan.warm_light_weight)
                self.assertEqual(self.writer.select_template(ctx), 'daylight_800' if mode == 'daylight' else 'lowlight_800')

    def test_degenerate_dual_wb_and_manual_mode(self):
        wb = [1.5, 1., 1.9]
        self.profile('sources', matrix_fields(SRC, source_wb=wb), matrix_fields(SRC_WARM, source_wb=wb))
        for mode, expected in (('auto', 0.), ('daylight', 0.), ('lowlight', 1.)):
            plan = self.mapper.resolve_plan({'ISO': 800}, self.info, self.pair, self.writer, mode)
            self.assertEqual(plan.audit_fields['unclamped_wb_projection'], 0.)
            self.assertEqual(plan.warm_light_weight, expected)

    def test_invalid_mapping_inputs(self):
        fixtures = (
            (SimpleNamespace(camera_whitebalance=[1., 1., 1.]), 'auto', '缺少 PCS 色彩矩阵'),
            (SimpleNamespace(camera_whitebalance=[1., 1., 1.], xyz_to_cam=np.zeros((3, 3))), 'auto', 'singular'),
            (SimpleNamespace(camera_whitebalance=[1., 1.]), 'auto', '白平衡无效'),
            (SimpleNamespace(camera_whitebalance=None), 'auto', '白平衡无效'),
            (SimpleNamespace(camera_whitebalance=[1., float('nan'), 1.]), 'auto', '白平衡无效'),
            (SimpleNamespace(camera_whitebalance=[1., 1., -1.]), 'auto', '白平衡无效'),
            (SimpleNamespace(camera_whitebalance=[1., 1., 1.], xyz_to_cam=-np.eye(3)), 'auto', 'invalid green'),
            (self.info, 'bogus', '无效的转换选项'),
        )
        for info, mode, message in fixtures:
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                self.mapper.resolve_plan({'ISO': 800}, info, self.pair, self.writer, mode)

    def test_invalid_target_wb_levels(self):
        info = SimpleNamespace(xyz_to_cam=np.eye(3), camera_whitebalance=[3., 1., 1.])
        dst = np.array([[1., -.8, 0.], [0., 1., 0.], [0., 0., 1.]])
        self.writer.spec = replace(self.writer.spec, xyz_to_cam=dst)
        with self.assertRaisesRegex(ValueError, '当前白平衡超出可计算范围'):
            self.mapper.resolve_plan({'ISO': 800}, info, self.pair, self.writer, 'auto')
        info.camera_whitebalance = [1024., 1., 1.]
        self.writer.spec = replace(self.writer.spec, xyz_to_cam=np.eye(3))
        with self.assertRaisesRegex(ValueError, '目标白平衡系数超出 RW2 范围'):
            self.mapper.resolve_plan({'ISO': 800}, info, self.pair, self.writer, 'auto')


class TierRegistryTests(unittest.TestCase):
    def test_resolution_precedence_and_pair_listing(self):
        reg = rc.default_registry()
        zf, s5m2, s9, other = 'nikon_zf', 'DC-S5M2', 'DC-S9-MOCK', 'DC-OTHER-MOCK'
        explicit = reg.get_pair(zf, s5m2)
        for model, family in ((s9, 'lumix_imx410_24mp'), (other, 'different')):
            writer = S5M2Rw2Writer()
            writer.spec = replace(writer.spec, model_id=model, sensor_family=family)
            reg.register_target(writer)

        class UnpairedSony(MockSony):
            def read_raw_info(self, raw):
                return replace(super().read_raw_info(raw), xyz_to_cam=SRC)

        sony = UnpairedSony()
        reg.register_source(sony)
        sony_id = sony.source_id
        self.assertEqual(reg.list_explicit_pairs(), [explicit])
        self.assertIs(reg.resolve_pair(zf, s5m2), explicit)
        self.assertEqual(explicit.tier, 'direct_pair')
        inherited = reg.get_pair(zf, s9)
        self.assertEqual(inherited.pair_id, f'{zf}_to_{s9}_via_{explicit.pair_id}')
        self.assertEqual((inherited.tier, inherited.strategy_id, inherited.profile_path, inherited.version),
                         ('sensor_family_pair', explicit.strategy_id, explicit.profile_path, explicit.version))
        info = SimpleNamespace(camera_whitebalance=[2., 1., 1.1])
        mapper = reg.mappers[explicit.strategy_id]
        base, shared = (mapper.resolve_plan({'ISO': 800}, info, pair, reg.get_target(pair.target_model_id), 'auto')
                        for pair in (explicit, inherited))
        np.testing.assert_array_equal(base.strategy_data['matrix'], shared.strategy_data['matrix'])
        np.testing.assert_array_equal(base.target_wb_levels, shared.target_wb_levels)
        self.assertEqual(shared.audit_fields['calibration_tier'], 'sensor_family_pair')

        listed = reg.list_pairs()
        self.assertEqual(len(listed), 6)
        self.assertIs(listed[0], explicit)
        for source_id, target_id in ((zf, other), *((sony_id, model) for model in reg.targets)):
            pair = reg.get_pair(source_id, target_id)
            self.assertIn(pair, listed)
            self.assertEqual(pair.pair_id, f'{source_id}_to_{target_id}_pcs')
            self.assertEqual((pair.tier, pair.strategy_id, pair.profile_path, pair.version),
                             ('pcs', 'pcs_matrix', None, PCS_VERSION))
        self.assertEqual(len(reg.pairs_for_source(sony_id)), 3)

        for target in (s5m2, s9):
            self.assertEqual(reg.resolve_pair(zf, target, strategy_id='pcs_matrix').tier, 'pcs')
        with self.assertRaisesRegex(ValueError, 'Unknown mapping strategy'):
            reg.resolve_pair(zf, s5m2, strategy_id='missing')
        with self.assertRaisesRegex(ValueError, "No 'dual_illuminant_matrix' conversion pair"):
            reg.resolve_pair(zf, other, strategy_id='dual_illuminant_matrix')

        reg.register_mapper(GainMapper())
        override = rc.ConversionPairSpec('s9_override', zf, s9, 'gain')
        reg.register_pair(override)
        self.assertIs(reg.resolve_pair(zf, s9), override)
        self.assertEqual(reg.resolve_pair(zf, s9, strategy_id=explicit.strategy_id), inherited)
        self.assertEqual(reg.list_explicit_pairs(), [explicit, override])

    def test_opt_out_and_disabled_pcs(self):
        reg = rc.default_registry()
        src = MockSony()
        src.supports_pcs = False
        reg.register_source(src)
        self.assertEqual(reg.pairs_for_source(src.source_id), [])
        with self.assertRaisesRegex(ValueError, 'No conversion pair'):
            reg.resolve_pair(src.source_id, 'DC-S5M2')
        disabled = rc.ConverterRegistry(pcs_strategy_id=None)
        disabled.register_source(MockSony())
        disabled.register_target(S5M2Rw2Writer())
        disabled.register_mapper(rc.PcsMatrixMapper())
        self.assertEqual(disabled.list_pairs(), [])

    def test_cli_forwards_strategy(self):
        photo = Path('test.NEF')
        with patch('raw_converter.__main__.collect_sources', return_value=[photo]), \
             patch('raw_converter.__main__.convert_to_rw2', return_value=(Path('test.RW2'), {'warnings': []})) as run, \
             redirect_stdout(StringIO()):
            self.assertEqual(cli([str(photo), '-o', '.', '--strategy', 'pcs_matrix']), 0)
        self.assertEqual(run.call_args.args[2].strategy, 'pcs_matrix')
