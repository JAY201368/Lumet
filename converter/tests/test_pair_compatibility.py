from dataclasses import replace
import unittest
from unittest.mock import patch

import numpy as np

import raw_converter as rc
from raw_converter.targets.s5m2 import S5M2Rw2Writer
from test_raw_converter import MockSony


class PairCompatibilityTests(unittest.TestCase):
    def setUp(self):
        self.reg = rc.default_registry()
        self.base = self.reg.get_pair('nikon_zf', 'DC-S5M2')

    def target(self, model, **fields):
        writer = S5M2Rw2Writer()
        writer.spec = replace(writer.spec, model_id=model, **fields)
        self.reg.register_target(writer)
        return writer

    def test_signal_mismatch_and_explicit_allowlist(self):
        for key, value in (('bit_depth', 12), ('pedestal', 64), ('raw_max', 4095),
                           ('target_ceiling', 4095), ('bayer_pattern', 'BGGR')):
            with self.subTest(key=key):
                self.target('other', **{key: value})
                self.assertEqual(self.reg.get_pair('nikon_zf', 'other').tier, 'pcs')
        self.target('other')
        self.reg.register_pair(replace(self.base, family_targets=()))
        self.assertEqual(self.reg.get_pair('nikon_zf', 'other').tier, 'pcs')
        self.reg.register_pair(replace(self.base, family_targets=('other',)))
        inherited = self.reg.get_pair('nikon_zf', 'other')
        self.assertEqual(inherited.tier, 'sensor_family_pair')
        self.assertIsNone(inherited.match_path)

    def test_tie_is_order_independent_and_priority_resolves_it(self):
        self.target('donor2')
        self.target('new')
        peer = replace(self.base, pair_id='second', target_model_id='donor2')
        for order in ((peer, self.base), (self.base, peer)):
            self.reg.pairs.clear()
            for pair in order:
                self.reg.register_pair(pair)
            self.assertEqual(self.reg.get_pair('nikon_zf', 'new').tier, 'pcs')
            with self.assertRaises(ValueError):
                self.reg.resolve_pair('nikon_zf', 'new', strategy_id=self.base.strategy_id)
            self.reg.register_pair(replace(peer, family_priority=1))
            self.assertEqual(self.reg.get_pair('nikon_zf', 'new').pair_id, 'nikon_zf_to_new_via_second')
            self.assertIs(self.reg.get_pair('nikon_zf', 'DC-S5M2'), self.base)

    def test_missing_target_matrix_requires_a_usable_calibration(self):
        writer = self.target('invalid', sensor_family=None, xyz_to_cam=np.zeros((3, 3)))
        self.assertEqual(self.reg.pairs_for_source('nikon_zf'), [self.base])
        with self.assertRaisesRegex(ValueError, 'No conversion pair'):
            self.reg.get_pair('nikon_zf', 'invalid')
        writer.pcs_calibration = rc.CameraPcsCalibration.from_single_matrix(np.eye(3), calibration_source='test')
        self.assertEqual(self.reg.get_pair('nikon_zf', 'invalid').tier, 'pcs')

    def test_source_lookup_skips_unrelated_sources(self):
        self.reg.register_source(MockSony())
        self.target('new')
        with patch.object(self.reg, 'resolve_pair', wraps=self.reg.resolve_pair) as resolve:
            self.assertEqual(len(self.reg.pairs_for_source('nikon_zf')), 2)
            resolve.assert_called_once_with('nikon_zf', 'new')
