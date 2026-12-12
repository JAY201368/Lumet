"""Full-field geometry and subpixel alignment for a downsampling source adapter."""
from dataclasses import replace
from pathlib import Path
import tempfile
import unittest

import numpy as np

import raw_converter as rc
from raw_converter.mappers.dual_illuminant_matrix import DualIlluminantMatrixMapper
from raw_converter.sources.bayer_fit import BAYER_FIT, fit_bayer_geometry, prepare_bayer


class BayerFitTests(unittest.TestCase):
    def setUp(self):
        self.spec = rc.default_registry().get_target('DC-S5M2').spec
        self.small = replace(self.spec, active_max_size=(80, 60), active_inset=(4, 4), coded_size=(88, 68))

    def test_geometry_keeps_the_effective_field_and_even_grid(self):
        for w, h, expected in ((8256, 5504, (6000, 4000)), (9504, 6336, (6000, 4000)),
                               (8000, 6000, (5334, 4000)), (8000, 8000, (4000, 4000))):
            crop = rc.SensorCrop(6, 4, w, h)
            geom = fit_bayer_geometry((h+8, w+12), replace(crop, left=12), crop, self.spec)
            self.assertEqual(geom.source_effective_crop, crop)
            dst = geom.output_crop
            self.assertEqual((dst.width, dst.height), expected)
            self.assertEqual((dst.left % 2, dst.top % 2), (0, 0))
            self.assertEqual(geom.resampling, BAYER_FIT)
        native = rc.SensorCrop(0, 0, 16, 10)
        geom = fit_bayer_geometry((10, 16), native, native, self.small)
        mosaic = np.zeros((10, 16), np.uint16)
        self.assertIs(prepare_bayer(mosaic, geom, 4095)[0], mosaic)
        for bad in (replace(native, left=1), replace(native, top=1), replace(native, width=20)):
            with self.assertRaises(ValueError):
                fit_bayer_geometry((10, 16), bad, bad, self.small)

    def test_site_offsets_and_subpixel_alignment(self):
        # A centered resize of each half-resolution plane would shift alternating
        # columns in opposite directions by 15 codes on this horizontal ramp.
        crop = rc.SensorCrop(4, 2, 120, 90)
        data = np.full((96, 128), 65535, np.uint16)
        offsets = np.array([[1000, 2100], [2500, 3500]])
        data[2:92, 4:124] = np.arange(120)*60 + np.tile(offsets, (45, 60))
        geom = fit_bayer_geometry(data.shape, crop, crop, self.small)
        out, grid = prepare_bayer(data, geom, 16383)
        self.assertEqual(grid.source_visible_shape, (60, 80))
        expected = ((np.arange(80)+.5)*1.5-.5)*60 + np.tile(offsets, (30, 40))
        np.testing.assert_allclose(out[:, 8:-8], expected[:, 8:-8], atol=1)
        np.testing.assert_allclose(out[:, [0, -1]], expected[:, [0, -1]], atol=12)
        self.assertEqual(geom.source_effective_crop, crop)

    def test_numpy_native_and_fused_encoding_agree(self):
        data = np.random.default_rng(5).integers(80, 2800, (90, 120), np.uint16)
        crop = rc.SensorCrop(0, 0, 120, 90)
        geom = fit_bayer_geometry(data.shape, crop, crop, self.small)
        target = replace(self.small, pedestal=0, target_ceiling=4095, raw_max=4095, bit_depth=12)
        info = rc.SourceRawInfo(np.zeros(4), 4095, 1., 4095., 'RGGB', data.shape, [1.]*4)
        plan = rc.MappingPlan(np.full(3, 256), 512, (), dict(matrix=np.eye(3, dtype=np.float32)), {})
        mapper = DualIlluminantMatrixMapper()
        codec = rc.CodecParameters([88], [0], [5 | (i << 16) for i in range(17)])
        with tempfile.TemporaryDirectory() as root:
            work = Path(root)
            fused, stripes = mapper.map_and_encode_rw2(data, info, geom, target, plan, codec,
                                                        work_dir=work, home=rc.HOME)
            self.assertTrue(stripes[0])
            expected = prepare_bayer(data, geom, 4095)[0]
            np.testing.assert_array_equal(fused.mosaic[4:-4, 4:-4], expected)
            for home in (work, rc.HOME):
                mapped = mapper.map_mosaic(data, info, geom, target, plan, work_dir=work, home=home,
                                           region='full_shell')
                np.testing.assert_array_equal(mapped.mosaic, fused.mosaic)
                active = mapper.map_mosaic(data, info, geom, target, plan, work_dir=work, home=home,
                                           region='active_crop')
                np.testing.assert_array_equal(active.mosaic, expected)
