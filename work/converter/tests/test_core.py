import sys,unittest,json,zlib,struct,tempfile
from pathlib import Path
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from converter import HOME,PROFILES,choose_profile,collect,publish
from rw2 import root,IFD,prepare_metadata

class ConverterTests(unittest.TestCase):
 def test_calibration_anchors(self):
  for scene in ['daylight','lowlight']:
   for iso,item in PROFILES['scenes'][scene].items():
    matrix,wb,key,t,_=choose_profile(int(iso),item['source_wb'])
    self.assertTrue(np.allclose(matrix,item['matrix']))
    self.assertTrue(np.array_equal(wb,np.rint(np.array(item['target_wb'])/item['target_wb'][1]*256)))
    self.assertEqual(t,0 if scene=='daylight' else 1)
 def test_interpolated_wb_and_iso(self):
  a=PROFILES['scenes']['daylight']['800']['source_wb'];b=PROFILES['scenes']['lowlight']['800']['source_wb']
  m,wb,key,t,_=choose_profile(800,np.sqrt(np.array(a)*b))
  self.assertAlmostEqual(t,.5,places=10);self.assertTrue(np.isfinite(m).all());self.assertTrue((wb>0).all())
  for iso in [50,640,102400]:
   m,wb,*_=choose_profile(iso,a);self.assertTrue(np.isfinite(m).all())
 def test_orientation_exposure_and_maker_wb(self):
  p=bytearray(zlib.decompress((HOME/'assets/templates/daylight_800.prefix.z').read_bytes()))
  a=bytearray(zlib.decompress((HOME/'assets/templates/daylight_800.exif.z').read_bytes()))
  meta={'ISO':102400,'Orientation':6,'ExposureTime':.025,'DateTimeOriginal':'2026:10:16 12:34:56'}
  prepare_metadata(p,a,meta,[700,256,420],'neutral')
  d=root(p);self.assertEqual(d.get(0x112),6);self.assertEqual(d.get(0x37),102400)
  ex=IFD(p,d.get(0x8769));self.assertEqual(ex.get(0x8827),65535);self.assertEqual(ex.get(0x8831),102400)
  aj=root(a,6);ex=IFD(a,6+aj.get(0x8769),6);maker=IFD(a,ex.tags[0x927c][3]+12,6)
  self.assertEqual(maker.get(0xd1),102400);self.assertEqual(maker.get(0x30),6);self.assertEqual(maker.get(0x8004),2800)
  self.assertEqual(maker.get(0x8a),0)
 def test_publish_never_overwrites(self):
  with tempfile.TemporaryDirectory() as td:
   td=Path(td);tmp=td/'test.tmp';tmp.write_bytes(b'rawpayload')
   first=td/'test_S5M2.RW2';first.write_bytes(b'existing')
   out=publish(tmp,td,'test',{})
   self.assertEqual(out.name,'test_S5M2_2.RW2');self.assertEqual(first.read_bytes(),b'existing')
   self.assertEqual(out.read_bytes(),b'rawpayload')
 def test_discovery_case_and_dedup(self):
  with tempfile.TemporaryDirectory() as td:
   p=Path(td);(p/'a.NEF').touch();(p/'b.nef').touch();(p/'c.jpg').touch()
   self.assertEqual(len(collect([p,p/'a.NEF'])),2)
if __name__=='__main__':unittest.main()
