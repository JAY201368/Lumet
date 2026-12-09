import sys,unittest,json,zlib,struct,tempfile,io
from pathlib import Path
from types import SimpleNamespace
import numpy as np
from PIL import Image
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from converter import HOME,PROFILES,choose_profile,collect,publish,crop_geometry,cropped_preview,verify_crop
from rw2 import root,IFD,prepare_metadata,assemble,thumbnail
from converter import estimate_ctemp_position,apply_highlight_rolloff,source_levels,browsing_preview
from platform_support import encoder_path,run_tool
import cv2

class ConverterTests(unittest.TestCase):
 def test_calibration_anchors(self):
  for scene in ['daylight','lowlight']:
   for iso,item in PROFILES['scenes'][scene].items():
    matrix,wb,key,t,_=choose_profile(int(iso),item['source_wb'])
    self.assertTrue(np.allclose(matrix,item['matrix']))
    self.assertEqual(matrix[1,1],1.)
    neutral=(1/np.array(item['source_wb']))@np.array(item['matrix'])
    np.testing.assert_array_equal(wb,np.rint(256*neutral[1]/neutral))
    self.assertEqual(key,item['template'])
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

 def size(self,width=6064,height=4040,left=8,top=4,w=6048,h=4032,margin_left=0,margin_top=0):
  return SimpleNamespace(width=width,height=height,left_margin=margin_left,top_margin=margin_top,
   crop_left_margin=left,crop_top_margin=top,crop_width=w,crop_height=h,pixel_aspect=1.)

 def test_native_crop_and_parity_bounds(self):
  for size,out,eff,dst,opt in [
    (self.size(),(6000,4000),(32,20),(4,4),(28,16,6035,4023)),
    (self.size(width=4048,w=4032),(4000,4000),(24,20),(1004,4),(24,16,4023,4023)),
    (self.size(height=3408,h=3400),(6000,3400),(32,4),(4,304),(28,4,6035,3403)),
    (self.size(width=3984,height=2656,w=3968,h=2640),(3968,2640),(8,4),(1020,684),(8,4,3975,2643))]:
   with self.subTest(size=size):
    g=crop_geometry(size,(size.height,size.width))
    self.assertEqual(tuple(g['output_crop'].values()),dst+out)
    self.assertEqual(tuple(g['source_effective_crop'].values()),eff+out)
    self.assertEqual(tuple(g['source_optical_bounds'].values()),opt)
    self.assertEqual(g['resampling'],'1:1_native_bayer_malvar_he_cutler')

 def test_crop_absolute_coordinates_and_invalid_bounds(self):
  g=crop_geometry(self.size(left=12,top=8,margin_left=4,margin_top=4),(4040,6064))
  self.assertEqual(g['source_visible_crop'],{'left':8,'top':4,'width':6048,'height':4032})
  for size in [self.size(left=9),self.size(top=5),self.size(left=65535),self.size(w=0),self.size(w=6064),self.size(top=20),
   self.size(left=2,margin_left=4),self.size(width=6063)]:
   with self.subTest(size=size),self.assertRaises(ValueError):crop_geometry(size,(size.height,size.width))

 def test_square_preview_crops_pixels_without_stretching(self):
  # Distinct columns expose the old 3:2 resize and any wrong crop origin.
  a=np.tile(np.arange(12,dtype=np.uint8)[None,:,None],(8,1,3))
  size=SimpleNamespace(height=8,width=12,left_margin=0,top_margin=0)
  crop={'left':4,'top':2,'width':4,'height':4}
  np.testing.assert_array_equal(cropped_preview(a,size,crop),a[2:6,4:8])
  with self.assertRaises(RuntimeError):cropped_preview(a[:3],size,crop)
  verify_crop(self.size(left=1004,top=4,w=4000,h=4000),{'left':1004,'top':4,'width':4000,'height':4000})
  with self.assertRaises(RuntimeError):verify_crop(self.size(),{'left':1004,'top':4,'width':4000,'height':4000})

 def test_crop_metadata_and_all_preview_dimensions(self):
  crop={'left':1004,'top':4,'width':4000,'height':4000}
  for scene in PROFILES['scenes'].values():
   for item in scene.values():
    key=item['template']
    with self.subTest(template=key):
     p=bytearray(zlib.decompress((HOME/f'assets/templates/{key}.prefix.z').read_bytes()))
     a=bytearray(zlib.decompress((HOME/f'assets/templates/{key}.exif.z').read_bytes()))
     prepare_metadata(p,a,{'ISO':100,'Orientation':6},[526,256,415],'neutral',crop)
     self.assertEqual([root(p).get(t) for t in [0x2f,0x30,0x31,0x32]],[4,1004,4004,5004])
     self.assertEqual([root(p).get(t) for t in [0x4,0x5,0x6,0x7]],[4,1004,4004,5004])
     self.assertEqual((root(p).get(0x2),root(p).get(0x3)),(6008,4008))
     ex=IFD(a,6+root(a,6).get(0x8769),6);maker=IFD(a,ex.tags[0x927c][3]+12,6)
     self.assertEqual((maker.get(0x4b),maker.get(0x4c)),(4000,4000))
  # Preview EXIF and actual JPEGs must agree, independently of the sensor size.
  b=assemble(p,a,Image.new('RGB',(400,400)),[b'\0'*8,b'\0'*8]);d=root(b)
  small=d.get(0x2e);full=d.get(0x127)
  with Image.open(io.BytesIO(small)) as image:
   self.assertEqual(image.size,(400,400));ex=image.getexif().get_ifd(0x8769)
   self.assertEqual((ex[0xa002],ex[0xa003]),image.size)
  with Image.open(io.BytesIO(full)) as image:self.assertEqual(image.size,(400,400))

 def test_color_temperature_and_highlight_rolloff(self):
  for wb,position in [([596,256,353],681),([455,256,485],429),([308,256,735],229)]:
   self.assertEqual(estimate_ctemp_position(wb),position)
  for wb in ([0,1,1],[1,float('nan'),2],[1,2]):
   with self.assertRaises(ValueError):estimate_ctemp_position(wb)
  t=np.linspace(0,1,201)[:,None]
  wb=np.exp((1-t)*np.log([596,256,353])+t*np.log([308,256,735]))
  steps=np.diff([estimate_ctemp_position(w) for w in wb])
  self.assertTrue(np.all((steps<=0)&(steps>=-6)))
  ceiling=15375.
  for scene in PROFILES['scenes'].values():
   for item in scene.values():
    mat=np.array(item['matrix'],np.float32)
    rgb=np.array([[1000,-4,100],[ceiling*.94,700,900],[ceiling,ceiling,ceiling],
                  [.97*ceiling,.5*ceiling,.3*ceiling]],np.float32)
    y=apply_highlight_rolloff(rgb,mat)
    np.testing.assert_allclose(y[:2],rgb[:2]@mat,atol=.001)
    np.testing.assert_array_equal(np.clip(np.rint(y[2]+512),0,16383),[16383]*3)
    np.testing.assert_allclose(y[3],(rgb[3]@mat)*(1+.5*(15871/ceiling-1)),rtol=1e-6)

 def test_source_levels_by_color_descriptor(self):
  raw=SimpleNamespace(sizes=self.size(),white_level=4095,black_level_per_channel=[240,250,260,270],
                      raw_pattern=np.array([[0,1],[3,2]]))
  black,scale,ceiling=source_levels(raw)
  np.testing.assert_array_equal(black,[240,250,270,260])
  self.assertEqual((scale,ceiling),(4,(4095-255)*4))
  for invalid in ([0,0,4095,0],[100]*3,[0,-1,0,0],[0,float('nan'),0,0]):
   raw.black_level_per_channel=invalid
   with self.assertRaises(ValueError):source_levels(raw)

 def test_low_iso_lens_checksums_and_ctemp(self):
  for policy in ('neutral','template'):
   p=bytearray(zlib.decompress((HOME/'assets/templates/daylight_800.prefix.z').read_bytes()))
   a=bytearray(zlib.decompress((HOME/'assets/templates/daylight_800.exif.z').read_bytes()))
   original=root(p).get(0x11b)
   prepare_metadata(p,a,{'ISO':64},[455,256,485],policy,ctemp_position=429)
   d=root(p);self.assertEqual(d.get(0x11c),429);self.assertEqual(d.get(0x37),100)
   ex=IFD(a,6+root(a,6).get(0x8769),6);maker=IFD(a,ex.tags[0x927c][3]+12,6)
   self.assertEqual(maker.get(0xd1),100)
   for exif in (ex,IFD(p,d.get(0x8769))):
    self.assertEqual((exif.get(0x8827),exif.get(0x8831)),(64,64))
   if policy=='template':
    self.assertEqual(d.get(0x11b),original)
    continue
   data=d.get(0x11b)
   self.assertFalse(data[29])
   self.assertTrue(all(struct.unpack_from('<h',data,off)[0]==0 for off in (16,20,24,40,46,52,54,58)))
   for tag,sections in [(0x11b,[(2,4,32,1),(60,32,60,1),(0,2,62,2),(62,3,62,2)]),
                        (0x119,[(2,4,16,1),(28,16,28,1),(0,2,30,2),(30,3,30,2)])]:
    blob=d.get(tag)
    for dst,start,stop,step in sections:
     c=0
     for value in blob[start:stop:step]:c=(73*c+value)%0xffef
     self.assertEqual(c,struct.unpack_from('<H',blob,dst)[0])
  with self.assertRaises(ValueError):prepare_metadata(p,a,{'ISO':80},[400,256,550],'neutral',ctemp_position=65536)

 def test_thumbnail_slot_under_noise_and_reduced_budget(self):
  pixels=np.random.default_rng(43).integers(0,256,(120,160,3),dtype=np.uint8)
  for limit in (8216,1600,700):
   app=bytearray(zlib.decompress((HOME/'assets/templates/daylight_800.exif.z').read_bytes()))
   t=IFD(app,6+root(app,6).next,6)
   self.assertGreaterEqual(t.get(0x202),limit)
   t.set(0x202,limit)
   p=6+t.get(0x201);tail=app[p+limit:]
   thumbnail(app,Image.fromarray(pixels))
   self.assertLessEqual(t.get(0x202),limit)
   self.assertEqual(app[p+limit:],tail)
   with Image.open(io.BytesIO(app[p:p+t.get(0x202)])) as image:
    image.load()
    if 0x100 in t.tags:self.assertEqual((t.get(0x100),t.get(0x101)),image.size)

 def test_browsing_preview_srgb_color_and_stride(self):
  from converter import CAM_TO_SRGB
  wb=np.array([530,256,460])
  a=np.random.default_rng(12).integers(0,16384,(40,62),dtype=np.uint16)
  crop=dict(left=4,top=4,width=48,height=32)
  rgb=cv2.cvtColor(a[4:36,4:52].copy(),cv2.COLOR_BayerRGGB2RGB_EA).astype(float)
  linear=np.clip(((rgb-512)*wb/256/15871)@CAM_TO_SRGB.T,0,1)
  encoded=np.rint(255*np.where(linear<=.0031308,12.92*linear,1.055*linear**(1/2.4)-.055))
  np.testing.assert_allclose(np.asarray(browsing_preview(a,crop,wb)),encoded,atol=1,rtol=0)

 @unittest.skipUnless((HOME.parent/'work/mapping/patch_samples.json').is_file(),'local measured charts required')
 def test_measured_profiles_and_colorchecker_accuracy(self):
  from prepare_assets import build_profiles
  self.assertEqual(PROFILES,build_profiles())
  for scene,expected in [('daylight',[2.035,1,1.103]),('lowlight',[1.040,1,2.375])]:
   wb=np.array([item['source_wb'] for item in PROFILES['scenes'][scene].values()])
   np.testing.assert_allclose(np.median(wb,axis=0),expected,rtol=.01)
   self.assertLess(np.abs(wb/np.median(wb,axis=0)-1).max(),.01)
  try:
   from skimage.color import rgb2lab,deltaE_ciede2000
  except ImportError:self.skipTest('optional scikit-image required for chart colorimetry')
  from raw_developer.backend import _style_paths
  from raw_developer.reference_raw_state import style_weight
  from raw_developer.reference_style import apply_style,read_psl1
  bundle=Path('/Applications/LUMIX Lab.app/Wrapper/LUMIXLab.app')
  if not bundle.is_dir():self.skipTest('local S5M2 photo styles required')
  samples=json.loads((HOME.parent/'work/mapping/patch_samples.json').read_text())
  for style in ('standard','natural','vivid','portrait'):
   gamma,low,high=(np.array(read_psl1(p).values) for p in _style_paths(bundle,style))
   def styled(rgb,wb):
    weight=style_weight(ctemp_tag=estimate_ctemp_position(wb))[1]
    cube=(1-weight)*low+weight*high
    return rgb2lab(np.array([apply_style(row,gamma,cube) for row in rgb*wb/wb[1]]))
   for scene,isos in [('daylight',(100,200,400,800,1600)),('lowlight',(100,400,800))]:
    for iso in isos:
     with self.subTest(style=style,scene=scene,iso=iso):
      item=PROFILES['scenes'][scene][str(iso)]
      x,y=(np.array([v['mean'] for v in samples[f'{k}_{scene}_{iso}']['chart']]) for k in ('nef','rw2'))
      matrix,wb,*_=choose_profile(iso,item['source_wb'])
      # Patch means use /16384. Match the measured exposure removed from the matrix.
      prediction=apply_highlight_rolloff(x*16384,matrix)/16383
      reference=y*(16384/16383)/item['measured_green_gain']
      errors=deltaE_ciede2000(styled(prediction,wb),styled(reference,np.array(item['target_wb'])))
      self.assertLess(np.median(errors),.4)
      white=apply_highlight_rolloff(np.full((1,3),15375),matrix).clip(0,15871)
      for exposure in (1.,.5):
       self.assertLess(deltaE_ciede2000(styled(white*exposure/16383,wb),
                       styled(np.full((1,3),15871*exposure/16383),wb)).item(),.5)

 @unittest.skipUnless(encoder_path(HOME).exists(),'compile the native encoder first')
 def test_legacy_bitstream_and_lookahead(self):
  with tempfile.TemporaryDirectory() as directory:
   d=Path(directory)
   # Variable Huffman lengths deliberately exercise non-byte-aligned boundaries.
   lengths=[1+(i*7)%16 for i in range(17)]
   codes=[(173*i+1)%(1<<n) for i,n in enumerate(lengths)]
   tables=list(zip(lengths,codes))
   for smoke in (False,True):
    if smoke:
     a=np.full((2,2),512,np.uint16);tables=[(5,i) for i in range(17)]
    else:
     a=np.random.default_rng(7).integers(0,65536,(12,46),dtype=np.uint16)
     a[:2,:2]=65535;a[2:4,:2]=0
    h,w=a.shape;left=0 if smoke else 2
    a.tofile(d/'测试.u16');(d/'表.txt').write_text(''.join(f'{n} {c}\n' for n,c in tables))
    run_tool([encoder_path(HOME),d/'测试.u16',str(w),str(h),str(left),str(w-left),d/'表.txt',d/'流',d/'bits'],check=True,capture_output=True)
    stream='';first=np.zeros(4,int)
    for y in range(0,h,2):
     pred=first
     for x in range(left,w,2):
      values=a[y:y+2,x:x+2].T.ravel().astype(int)
      for delta in values-pred:
       n=abs(int(delta)).bit_length();length,code=tables[n]
       stream+=format(code,f'0{length}b')
       if n:stream+=format(delta if delta>=0 else delta+(1<<n)-1,f'0{n}b')
      pred=values
      if x==left:first=values
    ref=np.packbits(np.fromiter(stream,np.uint8),bitorder='little').tobytes()
    expected=ref+bytes((-len(ref))%8+8)
    self.assertEqual((d/'流').read_bytes(),expected)
    self.assertEqual(int((d/'bits').read_text()),len(stream))
    if smoke:self.assertEqual((len(stream),len(expected)),(60,16))

 @unittest.skipUnless(encoder_path(HOME).exists(),'compile the native encoder first')
 def test_fused_mhc_stencils_and_native_grid(self):
  with tempfile.TemporaryDirectory() as directory:
   d=Path(directory)
   sw,sh,dw,dh=280,150,272,144
   rng=np.random.default_rng(1234)
   src=rng.integers(0,4096,(sh,sw),dtype=np.uint16)
   src[30:36,30:36]=4095
   black=np.array([246,250,254,258]);ceiling=(4095-black.mean())*4
   (d/'table').write_text(''.join(f'5 {i}\n' for i in range(17)))
   src.tofile(d/'src')
   # Full optical margins on Y, a cropped and padded X axis.
   bounds=dict(x0=8,y0=2,x1=263,y1=145)
   # Independent convolution oracle over the complete shell and a two-site halo.
   yy,xx=np.indices((dh+4,dw+4));xx-=2
   xx=2*np.clip(xx//2,4,131)+xx%2
   yy=2*np.clip(yy//2,1,72)+yy%2
   signal=((src[yy,xx].astype(float)-black[(yy%2)*2+xx%2])*4).astype(np.float32)
   green=[[0,0,-1,0,0],[0,0,2,0,0],[-1,2,4,2,-1],[0,0,2,0,0],[0,0,-1,0,0]]
   opposite=[[0,0,-1.5,0,0],[0,2,0,2,0],[-1.5,0,6,0,-1.5],[0,2,0,2,0],[0,0,-1.5,0,0]]
   horiz=[[0,0,.5,0,0],[0,-1,0,-1,0],[-1,4,5,4,-1],[0,-1,0,-1,0],[0,0,.5,0,0]]
   def interpolate(kernel):
    return cv2.filter2D(signal,-1,np.array(kernel,np.float32)/8)[2:-2,2:-2].clip(0,ceiling)
   g,other,horiz,vert=map(interpolate,(green,opposite,horiz,np.transpose(horiz)))
   own=signal[2:-2,2:-2]
   reconstructed=[(own,g,other),(horiz,own,vert),(vert,own,horiz),(other,g,own)]
   for mat in (np.eye(3,dtype=np.float32),np.array([[.9,.01,-.3],[-.1,1.,.02],[.2,.01,.8]],np.float32)):
    rows=[[sw,sh,dw,dh],[8,6,256,136,8,4],list(bounds.values()),black,
          [4,ceiling,15871,512],mat.ravel(),[2],[0,128],[128,144]]
    params=''.join(' '.join(map(str,r))+'\n' for r in rows)
    (d/'params').write_text(params)
    cmd=[encoder_path(HOME),'--convert',d/'src',d/'params',d/'table',d/'out',d/'s0',d/'b0',d/'s1',d/'b1']
    proc=run_tool(cmd,capture_output=True,check=True)
    counts=dict(p.split('=') for p in proc.stdout.split())
    self.assertEqual(int(counts['active_samples']),256*136)
    raw=np.fromfile(d/'out',np.uint16).reshape(dh,dw)
    expected=np.empty(raw.shape,np.float32)
    for phase,col in enumerate((0,1,1,2)):
     site=np.s_[phase//2::2,phase%2::2]
     rgb=np.stack([plane[site] for plane in reconstructed[phase]],axis=-1)
     expected[site]=apply_highlight_rolloff(rgb,mat,ceiling)[...,col]
    active=expected[4:-4,8:-8]
    self.assertEqual(int(counts['neg_count']),np.count_nonzero(active<0))
    self.assertEqual(int(counts['high_count']),np.count_nonzero(active>15871))
    np.testing.assert_array_equal(raw,np.rint(expected+512).clip(0,16383))
    if np.array_equal(mat,np.eye(3)):
     # Away from the highlight knee, every native site must survive untouched.
     # This is stronger than a 98% Laplacian or periodic variance comparison.
     # All channels of the 5x5 neighbourhood are safely below the knee here.
     src2=rng.integers(500,1600,src.shape,dtype=np.uint16)
     src2.tofile(d/'src');run_tool(cmd,capture_output=True,check=True)
     flat=np.fromfile(d/'out',np.uint16).reshape(dh,dw)
     y,x=np.indices(flat.shape);sy=y+2;sx=2*np.clip(x//2,4,131)+x%2
     expected=(src2[sy,sx].astype(float)-black[(sy%2)*2+sx%2])*4+512
     np.testing.assert_array_equal(flat,expected)
     src.tofile(d/'src')
   for bad in (params.replace('128 144','126 144'),params+'5\n',params.replace('8 2 263 145','9 2 263 145')):
    (d/'params').write_text(bad)
    self.assertNotEqual(run_tool(cmd,capture_output=True).returncode,0)

if __name__=='__main__':unittest.main()
