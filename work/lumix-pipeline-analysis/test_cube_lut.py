import tempfile
import unittest
from pathlib import Path
import numpy as np
from cube_lut import read_cube,apply_layers


class CubeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp=tempfile.TemporaryDirectory();cls.path=Path(cls.temp.name)/'identity.cube'
        cls.body='\n'.join(f'{r/32} {g/32} {b/32}' for b in range(33) for g in range(33) for r in range(33))
        cls.path.write_text('\ufeff# comment\nTITLE "identity # test"\nLUT_3D_SIZE 33\n'+cls.body)
        cls.identity=read_cube(cls.path)
    @classmethod
    def tearDownClass(cls):cls.temp.cleanup()
    def test_order_endpoints_interpolation(self):
        rgb=np.array([[0,0,0],[1,1,1],[.13,.57,.92],[1,0,0],[0,1,0]],dtype=np.float32)
        np.testing.assert_allclose(self.identity.sample(rgb),rgb,atol=1e-7)
        self.assertEqual(self.identity.title,'identity # test')
        self.assertFalse(self.identity.values.flags.writeable)
    def test_domains_and_hdr_output(self):
        path=Path(self.temp.name)/'domain.cube'
        path.write_text('DOMAIN_MIN -1 0 1\nDOMAIN_MAX 1 2 3\nLUT_3D_SIZE 33\n'+self.body)
        lut=read_cube(path)
        np.testing.assert_allclose(lut.sample([[-1,1,3],[0,0,1]]),[[0,.5,1],[.5,0,0]],atol=1e-7)
        path.write_text('LUT_3D_SIZE 33\n'+('\n'.join(['2 -1 .5']*33**3)))
        lut=read_cube(path)
        np.testing.assert_allclose(apply_layers([[.2,.4,.6]],[(lut,.5),(self.identity,1)]),[[1,0,.55]],atol=1e-7)
    def test_layer_validation(self):
        np.testing.assert_array_equal(apply_layers([[.2,.4,.6]],[(self.identity,0)]),np.array([[.2,.4,.6]],dtype=np.float32))
        for strength in [-1,1.1,float('nan')]:
            with self.assertRaises(ValueError):apply_layers([[0,0,0]],[(self.identity,strength)])
        with self.assertRaises(ValueError):apply_layers([[0,0,0]],[(self.identity,1)]*3)
        with self.assertRaises(ValueError):apply_layers([[float('inf'),0,0]],[])
    def test_malformed(self):
        path=Path(self.temp.name)/'bad.cube'
        for text in ('','LUT_3D_SIZE 17\n0 0 0','LUT_3D_SIZE 33\n0 0 0',
                     'LUT_1D_SIZE 33','LUT_3D_SIZE 33\nNaN 0 0',
                     'LUT_3D_SIZE 33\nLUT_3D_SIZE 33',
                     'LUT_3D_SIZE 33\n0 0 0\nTITLE "late"',
                     'DOMAIN_MIN 1 0 0\nDOMAIN_MAX 1 1 1\nLUT_3D_SIZE 33\n'+self.body,
                     'LUT_3D_SIZE 33\n'+self.body+'\n0 0 0'):
            with self.subTest(text=text[:50]):
                path.write_text(text)
                with self.assertRaises(ValueError):read_cube(path)


if __name__=='__main__':unittest.main()
