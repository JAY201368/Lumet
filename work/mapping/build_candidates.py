"""Build two ISO800 NEF-derived RW2 proofs using held-out-ISO color models.

All mosaic pixels originate from Nikon; Panasonic files supply container and
rendering metadata only. This is an evaluation harness, not a universal converter.
"""
from pathlib import Path
import json,struct,subprocess,sys,hashlib
import numpy as np,cv2,rawpy
ROOT=Path(__file__).resolve().parents[2];W=ROOT/'work/mapping';O=ROOT/'outputs/mapping';S=Path('/Users/jay/Downloads/Samples')
sys.path.insert(0,str(ROOT/'work'));from rebuild_rw2 import parse_ifd
CV=json.loads((W/'cross_validation.json').read_text());report={}

def encode(template,target,path,workname):
 b=template.read_bytes();tags=parse_ifd(b)
 def u16(t):return struct.unpack_from('<H',b,tags[t][0])[0]
 def vals(t,fmt):
  pos=tags[t][0];n=struct.unpack_from('<H',b,pos)[0];return list(struct.unpack_from('<'+fmt*n,b,pos+2))
 assert u16(0x2d)==8 and u16(0xa)==14 and u16(0x3b)==65535
 assert all(u16(t)==0 for t in range(0x3c,0x40)) and not any(vals(0x41,'H'))
 assert all((x&31)==0 for x in vals(0x39,'I')) and not any(vals(0x3a,'I'))
 widths=vals(0x47,'H');lefts=vals(0x45,'I');offsets=vals(0x44,'I');count=u16(0x42)
 huff=W/(workname+'-huff.txt');huff.write_text(''.join(f'{v&65535} {v>>16}\n' for v in vals(0x40,'I')))
 h,w=target.shape;assert (w,h)==(u16(2),u16(3))
 mosaic=W/(workname+'.u16');target.astype('<u2').tofile(mosaic)
 raw_offset=struct.unpack_from('<I',b,tags[0x118][0])[0];assert raw_offset==min(offsets)
 rebuilt=bytearray(b[:raw_offset])+bytearray(4096);new_offsets=[];new_bits=[]
 for i,(left,sw) in enumerate(zip(lefts,widths)):
  f=W/f'{workname}-stripe{i}.bin';bf=f.with_suffix('.bits')
  subprocess.run([str(ROOT/'work/encode_pana8'),str(mosaic),str(w),str(h),str(left),str(sw),str(huff),str(f),str(bf)],check=True)
  payload=f.read_bytes()
  while len(rebuilt)%16:rebuilt.append(0)
  new_offsets.append(len(rebuilt));new_bits.append(len(payload)*8);rebuilt.extend(payload)
 for t,v in [(0x44,new_offsets),(0x46,new_bits)]:struct.pack_into('<'+'I'*count,rebuilt,tags[t][0]+2,*v)
 struct.pack_into('<I',rebuilt,tags[0x118][0],new_offsets[0]);path.write_bytes(rebuilt)
 with rawpy.imread(str(path)) as r:decoded=r.raw_image.copy()
 assert np.array_equal(decoded,target)
 return {'sha256':hashlib.sha256(rebuilt).hexdigest(),'decoded_mismatch_count':0,'samples':int(target.size),
 'template':str(template),'template_sha256':hashlib.sha256(b).hexdigest(),'previews_preserved_from_panasonic_template':True,
 'metadata_policy':'Panasonic ISO800 evaluation template retained, including WB, lens, style and exposure metadata; not inferred from the NEF.'}

for scene in ['daylight','lowlight']:
 name=f'{scene}_ISO800_NEF_to_RW2';src=S/'nef'/scene/'iso800.nef';template=S/'rw2'/scene/'iso800.rw2'
 m=np.array(CV['scenes'][scene]['800']['matrix'],np.float32)
 with rawpy.imread(str(src)) as r:
  arr=r.raw_image_visible.copy();sz=r.sizes;black=r.black_level_per_channel
  assert np.array_equal(r.raw_pattern,np.array([[0,1],[3,2]])) and len(set(black))==1
  # OpenCV explicit RGGB-to-RGB bilinear demosaic. No WB/tone/color profile.
  rgb=cv2.cvtColor(arr,cv2.COLOR_BayerRGGB2RGB).astype(np.float32)-black[0]
  y,x=sz.crop_top_margin,sz.crop_left_margin;rgb=rgb[y:y+sz.crop_height,x:x+sz.crop_width]
  rgb=cv2.resize(rgb,(6000,4000),interpolation=cv2.INTER_AREA)
  mapped=rgb@m
  # Both ISO800 pairs have equal recorded exposure times, no shutter factor.
  below=float(np.mean(mapped<0));above=float(np.mean(mapped>16383-512))
  linear=np.clip(np.rint(mapped+512),0,16383).astype(np.uint16)
  # Fill four-pixel raw border by edge extension; even width keeps CFA phase.
  linear=np.pad(linear,((4,4),(4,4),(0,0)),mode='edge')
  mosaic=np.empty((4008,6008),np.uint16)
  for yy,xx,c in [(0,0,0),(0,1,1),(1,0,1),(1,1,2)]:mosaic[yy::2,xx::2]=linear[yy::2,xx::2,c]
  del rgb,mapped,linear
 out=O/(name+'.rw2');proof=encode(template,mosaic,out,name)
 proof.update({'source':str(src),'source_sha256':hashlib.sha256(src.read_bytes()).hexdigest(),
  'model_training_isos':[400,1600],'test_iso':800,'test_raw_colors_used_for_fit':False,
  'source_geometry_preserved':'Nikon active 6048x4032 resized to 6000x4000; not warped to target photograph',
  'resampling':'bilinear demosaic, area resize, remosaic; detail/noise transfer is not calibrated',
  'matrix_row_rgb':m.tolist(),'negative_signal_channel_fraction':below,'over_target_range_channel_fraction':above})
 report[scene]=proof
 print(scene,'candidate verified',flush=True)
(O/'candidate_verification.json').write_text(json.dumps(report,indent=2));(W/'candidate_verification.json').write_text(json.dumps(report,indent=2))
