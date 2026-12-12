"""Camera-pair calibration, rendered color metrics and RAW round-trip checks."""
from dataclasses import replace
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

import numpy as np
import rawpy
from PIL import Image

import raw_converter as rc
from evaluate_color import delta_e_2000, lab_d65, metrics
from raw_converter.mappers.dual_illuminant_matrix import choose_profile
from raw_converter.targets.s5m2 import S5M2Rw2Writer
from workflow import PhotoWorkflow


class ColorMetricsTests(unittest.TestCase):
    def test_ciede2000_reference_values(self):
        # Sharma et al. reference pairs, including achromatic and wraparound hues.
        a = [[50, 2.6772, -79.7751], [50, 3.1571, -77.2803], [50, 0, 0], [50, 2.49, -.001]]
        b = [[50, 0, -82.7485], [50, 0, -82.7485], [50, -1, 2], [50, -2.49, .0011]]
        for left, right in ((a, b), (b, a)):
            np.testing.assert_allclose(delta_e_2000(left, right), [2.0425, 2.8615, 2.3669, 7.2195], atol=.00005)
        np.testing.assert_array_equal(delta_e_2000(a, a), 0.)
        np.testing.assert_allclose(lab_d65(np.array([[1., 1., 1.], [0., 0., 0.]])),
                                   [[100., 0., 0.], [0., 0., 0.]], atol=.0001)

    def test_brightness_and_color_are_reported_separately(self):
        ref = np.full((24, 3), [50., 0., 0.])
        test = ref.copy()
        test[17, 1] += 15
        test[18:, 0] -= 3
        scores = metrics({'lab': test}, {'lab': ref})
        self.assertEqual(scores['worst'], 'Cyan')
        self.assertEqual(scores['skin_mean'], 0.)
        self.assertEqual(scores['gray_delta_l'], -3.)


class CameraMatchTests(unittest.TestCase):
    def setUp(self):
        self.registry = rc.default_registry()
        self.pair = self.registry.get_pair('nikon_zf', 'DC-S5M2')
        self.mapper = self.registry.mappers[self.pair.strategy_id]
        self.writer = self.registry.get_target('DC-S5M2')

    def plan(self, wb, mode='match', iso=800, pair=None):
        info = SimpleNamespace(camera_whitebalance=wb)
        return self.mapper.resolve_plan({'ISO': iso}, info, pair or self.pair, self.writer, mode)

    def test_warm_correction_preserves_projection_and_clamps_iso(self):
        wb = [1.173828125, 1., 1.876953125]
        base, adjusted = self.plan(wb, 'auto'), self.plan(wb)
        np.testing.assert_array_equal(base.target_wb_levels, [347, 256, 588])
        np.testing.assert_allclose(adjusted.target_wb_levels, [350, 256, 662], atol=12)
        self.assertEqual(base.warm_light_weight, adjusted.warm_light_weight)
        self.assertEqual(adjusted.ctemp_position, self.writer.estimate_ctemp_position(adjusted.target_wb_levels))
        self.assertAlmostEqual(adjusted.audit_fields['match_exposure_ev'], -.13, delta=.01)
        np.testing.assert_allclose(adjusted.strategy_data['matrix'],
                                   base.strategy_data['matrix'] * 2**adjusted.audit_fields['match_exposure_ev'], rtol=1e-6)
        gain = lambda iso: self.plan(wb, iso=iso).audit_fields['match_exposure_ev']
        self.assertAlmostEqual(gain(800), .5*(gain(400) + gain(1600)))
        self.assertEqual(gain(6400), gain(51200))
        self.assertEqual(gain(100), gain(200))

    def test_unmeasured_wb_fades_to_auto(self):
        for shift, strength in ((.08, 1.), (.165, .5), (.3, 0.)):
            wb = [2.015625 * 2**shift, 1., 1.111328125]
            result = self.plan(wb)
            self.assertAlmostEqual(result.audit_fields['match_strength'], strength)
        base = self.plan(wb, 'auto')
        np.testing.assert_array_equal(result.strategy_data['matrix'], base.strategy_data['matrix'])
        np.testing.assert_array_equal(result.target_wb_levels, base.target_wb_levels)
        self.assertIn('自动映射', result.warnings[0])

    def test_modes_are_scoped_to_a_calibrated_pair(self):
        writer = S5M2Rw2Writer()
        writer.spec = replace(writer.spec, model_id='DC-S9-MOCK')
        self.registry.register_target(writer)
        inherited = self.registry.get_pair('nikon_zf', writer.spec.model_id)
        caps = PhotoWorkflow(converter_registry=self.registry).capabilities()
        modes = {p['target_model_id']: [m['id'] for m in p['modes']] for p in caps['conversion_pairs']}
        self.assertIn('match', modes['DC-S5M2'])
        self.assertNotIn('match', modes[writer.spec.model_id])
        self.assertNotIn('match', [m.id for m in self.registry.modes_for_pair(replace(self.pair, match_path=None))])
        with self.assertRaisesRegex(ValueError, '未标定'):
            self.plan([2., 1., 1.], pair=inherited)

    def test_stale_or_invalid_calibration_leaves_auto_usable(self):
        with TemporaryDirectory() as root:
            path = Path(root)/'match.json'
            pair = replace(self.pair, match_path=path)
            data = json.loads(self.pair.match_path.read_text())
            for fields in (dict(source_id='wrong'), dict(profile_sha256='wrong'), dict(scenes={}), dict(version=42)):
                path.write_text(json.dumps(dict(data, **fields)))
                self.assertEqual([m.id for m in self.registry.modes_for_pair(pair)], ['auto', 'daylight', 'lowlight'])
                with self.assertRaises(ValueError):
                    self.plan([2., 1., 1.], pair=pair)
                self.plan([2., 1., 1.], 'auto', pair=pair)

    def test_coincident_wb_anchors_are_finite_and_manual_mode_still_works(self):
        profile = json.loads(self.pair.profile_path.read_text())
        for iso, anchor in profile['scenes']['lowlight'].items():
            anchor['source_wb'] = profile['scenes']['daylight'][iso]['source_wb']
        for mode, weight in (('auto', 0.), ('daylight', 0.), ('lowlight', 1.)):
            matrix, _, _, t, projection = choose_profile(1250, [1., 1., 1.], mode, profile)
            self.assertTrue(np.isfinite(matrix).all())
            self.assertEqual((t, projection), (weight, 0.))


WARM = rc.HOME.parent/'Samples/nef/lowlight/iso800.nef'


@unittest.skipUnless(WARM.is_file(), 'local Zf lowlight ISO 800 required')
class MatchParityTests(unittest.TestCase):
    def test_switching_preview_does_not_reuse_auto_for_match_export(self):
        flow = PhotoWorkflow()
        _, base = flow.preview_base(WARM)
        meta, matched = flow.preview_base(WARM, profile='match')
        self.assertEqual(meta['profile'], 'match')
        self.assertFalse(base == matched)
        self.assertTrue(flow.preview_base(WARM)[1] == base)
        with TemporaryDirectory() as first, TemporaryDirectory() as second:
            jpg = flow.process_file(WARM, first, profile='match', output_mode='jpg_only')
            both = flow.process_file(WARM, second, profile='match', output_mode='rw2_and_jpg')
            for result in (jpg, both):
                self.assertEqual(result['conversion']['profile_mode'], 'match')
                self.assertGreater(result['conversion']['match_strength'], .99)
            with Image.open(jpg['jpg_output']) as left, Image.open(both['jpg_output']) as right:
                self.assertEqual(left.size, (6000, 4000))
                self.assertTrue(left.tobytes() == right.tobytes())

    def test_rw2_matches_full_frame_and_as_shot_tags(self):
        opts = rc.ConversionOptions(mode='match', include_previews=False)
        frame = rc.convert_to_frame(WARM, opts)
        with TemporaryDirectory() as directory:
            path, report = rc.convert_to_rw2(WARM, directory, opts)
            self.assertEqual(report['raw_roundtrip_mismatch_count'], 0)
            self.assertEqual(report['profile_mode'], 'match')
            self.assertEqual(report['match_exposure_ev'], frame.provenance['match_exposure_ev'])
            with rawpy.imread(str(path)) as decoded:
                np.testing.assert_array_equal(decoded.raw_image, frame.mosaic)
                np.testing.assert_array_equal(decoded.camera_whitebalance[:3], frame.metadata.wb_levels)
