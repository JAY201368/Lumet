"""Offline Nikon Zf -> S5M2-compatible RW2 conversion."""
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import argparse, hashlib, json, math, os, shutil, sys, tempfile, time, zlib
import cv2, numpy as np, rawpy
from PIL import Image
from rw2 import kelvin_position, codec_parameters, prepare_metadata, assemble
from platform_support import run_tool, exiftool_command, encoder_path

VERSION='1.0.1'
HOME=Path(getattr(sys,'_MEIPASS',Path(__file__).resolve().parent))
PROFILES=json.loads((HOME/'assets/profiles.json').read_text(encoding='utf-8'))

# Core milestones determine progress; no wall-clock countdown is implied.
STAGE_FRACTIONS = {'读取 NEF 与拍摄信息': .02, '映射颜色与生成目标 RAW': .18,
                   '编码 RW2': .43, '验证 RAW 并更新照片预览': .72, '完成': .98}


def sha(path):
 h=hashlib.sha256()
 with Path(path).open('rb') as f:
  for block in iter(lambda:f.read(1024*1024),b''):h.update(block)
 return h.hexdigest()

def metadata(path):
 fields=['Make','Model','ISO','Orientation','ExposureTime','ExposureProgram','FNumber','FocalLength','FocalLengthIn35mmFormat','LensModel','DateTimeOriginal','CreateDate','SubSecTimeOriginal','OffsetTime','OffsetTimeOriginal','OffsetTimeDigitized','ExposureCompensation','MeteringMode','Flash']
 cmd=exiftool_command(HOME)+['-config','','-charset','filename=UTF8','-j','-n',*['-'+f for f in fields],str(path)]
 result=run_tool(cmd,capture_output=True,timeout=45)
 if result.returncode:raise ValueError('无法读取拍摄信息：'+result.stderr.strip())
 m=json.loads(result.stdout)[0]
 if m.get('Model','').strip() not in ['NIKON Z f','NIKON Zf']:raise ValueError('目前仅支持 Nikon Zf 的 NEF 文件')
 iso=m.get('ISO')
 if not isinstance(iso,(int,float)) or not math.isfinite(iso) or not 1<=iso<=1000000:raise ValueError('NEF 中没有有效的 ISO 信息')
 m['ISO']=int(iso)
 # Zero/missing orientation is not a valid EXIF orientation.
 if m.get('Orientation') not in range(1,9):m['Orientation']=1
 return m

def anchors(iso):
 arr=np.array(PROFILES['iso_anchors'],float);x=float(np.clip(iso,arr[0],arr[-1]));i=int(np.searchsorted(arr,x))
 if i==0:return int(arr[0]),int(arr[0]),0.
 if i==len(arr):return int(arr[-1]),int(arr[-1]),0.
 lo,hi=arr[i-1],arr[i];return int(lo),int(hi),float(np.log2(x/lo)/np.log2(hi/lo))

def scene_profile(scene,iso):
 lo,hi,t=anchors(iso);a=PROFILES['scenes'][scene][str(lo)];b=PROFILES['scenes'][scene][str(hi)]
 result={'matrix':(1-t)*np.array(a['matrix'])+t*np.array(b['matrix'])}
 for field in ['source_wb','target_wb']:
  x=np.array(a[field]);x=x/x[1];y=np.array(b[field]);y=y/y[1]
  result[field]=np.exp((1-t)*np.log(x)+t*np.log(y))
 result['template']=a['template'] if t<.5 else b['template']
 return result

def choose_profile(iso,wb,mode='auto'):
 wb=np.asarray(wb[:3],float)
 if wb.shape!=(3,) or not np.isfinite(wb).all() or np.any(wb<=0):raise ValueError('NEF 拍摄白平衡无效')
 wb=wb/wb[1]
 day=scene_profile('daylight',iso);warm=scene_profile('lowlight',iso)
 a=np.log(day['source_wb'][[0,2]]);b=np.log(warm['source_wb'][[0,2]])
 projection=float(np.dot(np.log(wb[[0,2]])-a,b-a)/np.dot(b-a,b-a))
 t=float(np.clip(projection,0,1)) if mode=='auto' else {'daylight':0.,'lowlight':1.}[mode]
 # Avoid meaningless floating-point interpolation at exact calibration anchors.
 if t<1e-10:t=0.
 if t>1-1e-10:t=1.
 matrix=((1-t)*day['matrix']+t*warm['matrix']).astype(np.float32)
 neutral=(1.0/wb)@matrix.astype(float)
 if not np.all(np.isfinite(neutral) & (neutral>0)):raise ValueError('当前白平衡超出可计算范围')
 target=1.0/neutral
 target/=target[1]
 levels=np.rint(target*256).astype(int)
 if np.any(levels<1) or np.any(levels>65535):raise ValueError('目标白平衡系数超出 RW2 范围')
 return matrix,levels,day['template'] if t<.5 else warm['template'],t,projection

CAM_TO_XYZ=np.linalg.inv(PROFILES['s5m2_xyz_to_cam'])
XYZ_TO_SRGB=np.array([[3.2404542,-1.5371385,-.4985314],[-.969266,1.8760108,.041556],
                      [.0556434,-.2040259,1.0572252]])
CAM_TO_SRGB=XYZ_TO_SRGB@CAM_TO_XYZ
CAM_TO_SRGB/=CAM_TO_SRGB.sum(axis=1,keepdims=True)

def estimate_ctemp_position(wb_levels) -> int:
 wb=np.asarray(wb_levels,dtype=float)
 if wb.shape!=(3,) or not np.all(np.isfinite(wb) & (wb>0)):raise ValueError('无效的目标白平衡')
 xyz=CAM_TO_XYZ@(wb[1]/wb)
 total=xyz.sum()
 kelvin=5000.
 if total>0:
  x,y=xyz[:2]/total
  if abs(.1858-y)>=1e-6:
   n=(x-.3320)/(.1858-y)
   kelvin=np.clip(((449*n+3525)*n+6823.3)*n+5520.33,1800.,25000.)
 return kelvin_position(kelvin)

def source_levels(raw):
 black=np.asarray(raw.black_level_per_channel,dtype=float)
 if (raw.white_level not in (4095,16383) or black.shape!=(4,) or
     not np.all((black>=0)&(black<raw.white_level)) or
     not np.array_equal(raw.raw_pattern,[[0,1],[3,2]]) or
     raw.sizes.left_margin%2 or raw.sizes.top_margin%2):
  raise ValueError('目前支持 Zf 12 或 14 位 RGGB NEF；请检查排列、边界和黑电平。')
 scale=4.0 if raw.white_level==4095 else 1.0
 # LibRaw indexes black levels by color descriptor (RGBG), the engine by site (RGGB).
 return black[[0,1,3,2]],scale,float(raw.white_level-black.mean())*scale

def apply_highlight_rolloff(rgb,matrix,src_ceiling=15375.0,dst_ceiling=15871.0):
 src_ceiling=np.float32(src_ceiling);dst_ceiling=np.float32(dst_ceiling)
 rgb=np.asarray(rgb,dtype=np.float32)
 matrix=np.asarray(matrix,dtype=np.float32)
 mapped=rgb[...,0:1]*matrix[0]+rgb[...,1:2]*matrix[1]+rgb[...,2:3]*matrix[2]
 peak=rgb.max(axis=-1)/src_ceiling
 bright=peak>.94
 if np.any(bright):
  def smooth(t):
   t=np.clip(t,0,1)
   return t*t*(3-2*t)
  values=mapped[bright]
  values*=1+smooth((peak[bright]-.94)/.06)[...,None]*(dst_ceiling/src_ceiling-1)
  values+=smooth((rgb[bright]/src_ceiling-.985)/.015)*np.maximum(dst_ceiling-values,0)
  mapped[bright]=values
 return mapped

def crop_geometry(size,shape):
 # LibRaw's inset crop uses absolute RAW coordinates; the array is visible-only.
 height,width=shape
 x=size.crop_left_margin-size.left_margin;y=size.crop_top_margin-size.top_margin
 w,h=size.crop_width,size.crop_height
 if (height,width)!=(size.height,size.width) or not 4<=width<=6064 or not 4<=height<=4040 or width%2 or height%2 or size.pixel_aspect!=1:
  raise ValueError('NEF 的 RAW 尺寸或像素比例不受支持。')
 if x<0 or y<0 or x%2 or y%2 or w<4 or h<4 or w>6048 or h>4032 or x+w>width or y+h>height:
  raise ValueError('NEF 的有效裁切区域缺失或超出 RAW 边界，无法安全转换。')
 outw=min(w,6000);outh=min(h,4000)
 if w==h:outw=outh=min(outw,outh)
 outw-=outw%2;outh-=outh%2
 eff_x=x+2*((w-outw)//4);eff_y=y+2*((h-outh)//4)
 mx=4 if outw==6000 else 0;my=4 if outh==4000 else 0
 left=4+2*((6000-outw)//4);top=4+2*((4000-outh)//4)
 return {'source_visible_shape':[height,width],
  'source_crop':{'left':size.crop_left_margin,'top':size.crop_top_margin,'width':w,'height':h},
  'source_visible_crop':{'left':x,'top':y,'width':w,'height':h},
  'source_effective_crop':{'left':eff_x,'top':eff_y,'width':outw,'height':outh},
  'source_optical_bounds':{'x0':max(0,eff_x-mx),'y0':max(0,eff_y-my),
                           'x1':min(width-1,eff_x+outw+mx-1),'y1':min(height-1,eff_y+outh+my-1)},
  'resampling':'1:1_native_bayer_malvar_he_cutler',
  'output_crop':{'left':left,'top':top,'width':outw,'height':outh}}

def cropped_preview(preview,size,crop):
 # LibRaw normally returns the whole sensor, without applying RW2 inset crops.
 if preview.shape[:2]==(size.height,size.width):
  x=crop['left']-size.left_margin;y=crop['top']-size.top_margin
  result=preview[y:y+crop['height'],x:x+crop['width']]
 elif preview.shape[:2]==(crop['height'],crop['width']):result=preview
 else:raise RuntimeError('RAW 预览尺寸不符，未保存输出')
 if result.shape[:2]!=(crop['height'],crop['width']):raise RuntimeError('RAW 预览裁切越界，未保存输出')
 return result

def verify_crop(size,crop):
 if (size.crop_left_margin,size.crop_top_margin,size.crop_width,size.crop_height)!=(crop['left'],crop['top'],crop['width'],crop['height']):
  raise RuntimeError('RAW 裁切信息回读校验失败，未保存输出')

def publish(tmp,output_dir,stem,report):
 # Hard-link publication is atomic and cannot replace an existing output.
 for i in range(1,100000):
  suffix='' if i==1 else f'_{i}'
  out=output_dir/f'{stem}_S5M2{suffix}.RW2';side=out.with_suffix('.json')
  if side.exists():continue
  try:os.link(tmp,out)
  except FileExistsError:continue
  except OSError as e:raise ValueError('无法安全保存输出，请选择支持硬链接的本地磁盘文件夹（Windows 建议使用 NTFS）。') from e
  try:
   report['output']=str(out);report['output_sha256']=sha(out)
   with side.open('x',encoding='utf-8') as f:json.dump(report,f,ensure_ascii=False,indent=2)
  except Exception:
   out.unlink(missing_ok=True)
   raise
  return out
 raise ValueError('同名文件过多，请选择新的输出文件夹')

def browsing_preview(mosaic,crop,wb):
 x,y,w,h=(crop[k] for k in ('left','top','width','height'))
 active=np.ascontiguousarray(mosaic[y:y+h,x:x+w])
 rgb=cv2.cvtColor(active,cv2.COLOR_BayerRGGB2RGB_EA)
 # Fold black subtraction, WB, linear color transform and LUT indexing into
 # one affine transform. OpenCV saturates negative output to zero in uint16.
 linear=CAM_TO_SRGB*(np.asarray(wb)/wb[1])*(4095./15871.)
 affine=np.column_stack((linear,-512*linear.sum(axis=1))).astype(np.float32)
 indices=cv2.transform(rgb,affine)
 return Image.fromarray(cv2.LUT(indices,SRGB_LUT))

def _srgb_lut():
 x=np.minimum(np.arange(65536),4095)/4095.
 return np.rint(255*np.where(x<=.0031308,12.92*x,1.055*x**(1/2.4)-.055)).astype(np.uint8)

SRGB_LUT=_srgb_lut()

def write_mapping_params(path,geometry,black,scale,ceiling,matrix,dst_size,inset,stripes=()):
 height,width=geometry['source_visible_shape']
 src=geometry['source_effective_crop'];opt=geometry['source_optical_bounds']
 rows=[[width,height,*dst_size],[src['left'],src['top'],src['width'],src['height'],*inset],
       [opt[k] for k in ('x0','y0','x1','y1')],black,[scale,ceiling,15871,512],matrix.ravel(),
       [len(stripes)],*stripes]
 path.write_text(''.join(' '.join(map(str,row))+'\n' for row in rows),encoding='ascii')

def encode_mosaic(td,geometry,black,scale,ceiling,matrix,prefix):
 dst=geometry['output_crop']
 stripe_widths,lefts,huff=codec_parameters(prefix)
 write_mapping_params(td/'params.txt',geometry,black,scale,ceiling,matrix,(6008,4008),
                      (dst['left'],dst['top']),list(zip(lefts,stripe_widths)))
 (td/'huff.txt').write_text(''.join(f'{v&65535} {v>>16}\n' for v in huff),encoding='ascii')
 cmd=[encoder_path(HOME),'--convert',td/'src.u16',td/'params.txt',td/'huff.txt',td/'mosaic.u16']
 stripes=[td/f'{i}.bin' for i in range(len(lefts))]
 for path in stripes:cmd.extend([path,path.with_suffix('.bits')])
 result=run_tool(cmd,capture_output=True,timeout=180)
 if result.returncode:raise RuntimeError('RAW 编码失败：'+result.stderr.strip())
 counts=dict(field.split('=') for field in result.stdout.split())
 total=int(counts['active_samples'])
 if total!=dst['width']*dst['height']:raise RuntimeError('编码器有效区域不符')
 mosaic=np.fromfile(td/'mosaic.u16',dtype=np.uint16).reshape(4008,6008)
 return mosaic,[p.read_bytes() for p in stripes],int(counts['neg_count'])/total,int(counts['high_count'])/total

def convert(source,output_dir,mode='auto',lens_policy='neutral',status=lambda s:None,include_previews=True):
 start=time.monotonic();source=Path(source).expanduser().resolve();outdir=Path(output_dir).expanduser().resolve()
 if not source.is_file() or source.suffix.lower()!='.nef':raise ValueError('请选择存在的 .NEF 文件')
 if mode not in ['auto','daylight','lowlight'] or lens_policy not in ['neutral','template']:raise ValueError('无效的转换选项')
 status('读取 NEF 与拍摄信息');source_hash=sha(source)
 outdir.mkdir(parents=True,exist_ok=True)
 if shutil.disk_usage(outdir).free<400*1024**2:raise ValueError('输出磁盘剩余空间不足 400 MB')
 warnings=[]
 with tempfile.TemporaryDirectory(prefix='.zf2lumix-',dir=outdir) as td:
  td=Path(td)
  with ThreadPoolExecutor(max_workers=1) as pool:
   metadata_job=pool.submit(metadata,source)
   with rawpy.imread(str(source)) as raw:
    black,scale,ceiling=source_levels(raw)
    arr=raw.raw_image_visible
    geometry=crop_geometry(raw.sizes,arr.shape);crop=geometry['output_crop'];w,h=crop['width'],crop['height']
    source_wb=list(raw.camera_whitebalance)
    arr.tofile(td/'src.u16')
    del arr
   m=metadata_job.result()
  if not 100<=m['ISO']<=12800:warnings.append('ISO 超出 100–12800 校准范围，使用最近边界的转换参数。')
  if m['ISO']<100:warnings.append('RAW 显影使用 ISO 100，EXIF 保留拍摄 ISO。')
  status('映射颜色与生成目标 RAW')
  matrix,wb,template,t,projection=choose_profile(m['ISO'],source_wb,mode)
  ctemp_position=estimate_ctemp_position(wb)
  prefix=bytearray(zlib.decompress((HOME/'assets/templates'/f'{template}.prefix.z').read_bytes()))
  app=bytearray(zlib.decompress((HOME/'assets/templates'/f'{template}.exif.z').read_bytes()))
  prepare_metadata(prefix,app,m,wb,lens_policy,crop,ctemp_position=ctemp_position)
  status('编码 RW2')
  mosaic,stripes,low,high=encode_mosaic(td,geometry,black,scale,ceiling,matrix,prefix)
  status('验证 RAW 并更新照片预览')
  image=browsing_preview(mosaic,crop,wb) if include_previews else Image.new('RGB',(16,16))
  tmp=td/'converted.RW2';tmp.write_bytes(assemble(prefix,app,image,stripes))
  del image,stripes
  with rawpy.imread(str(tmp)) as raw:
   if not np.array_equal(raw.raw_image,mosaic):raise RuntimeError('RAW 回读校验失败，未保存输出')
   if not np.allclose(raw.camera_whitebalance[:3],wb,atol=.01,rtol=0):raise RuntimeError('白平衡回读校验失败')
   verify_crop(raw.sizes,crop)
  if sha(source)!=source_hash:raise RuntimeError('转换过程中源文件发生变化，已停止保存')
  report={'converter':'Zf2Lumix','version':VERSION,'source':str(source),'source_sha256':source_hash,
   'source_metadata':m,'profile_mode':mode,'warm_light_weight':t,'unclamped_wb_projection':projection,
   'ctemp_position':ctemp_position,'profile_version':PROFILES['version'],'template_id':template,'lens_policy':lens_policy,
   'matrix_row_rgb':matrix.tolist(),'source_wb':source_wb,'target_wb_levels':wb.tolist(),
   **geometry,'output_image_size':[w,h],
   'raw_shape':[4008,6008],'decoded_samples':int(mosaic.size),'raw_roundtrip_mismatch_count':0,'crop_roundtrip_verified':True,
   'negative_signal_fraction':low,'over_range_signal_fraction':high,'warnings':warnings,
   'preview':'White-balanced sRGB from active converted mosaic' if include_previews else '16x16 placeholder for intermediate RW2',
   'rendering_metadata':'Built-in S5M2 compatibility shell; source exposure/date/orientation and inferred WB. Panasonic model identity required for decoder compatibility.',
   'elapsed_seconds':round(time.monotonic()-start,2)}
  out=publish(tmp,outdir,source.stem,report)
 status('完成');return out,report

def collect(paths):
 items=[];seen=set()
 for value in paths:
  p=Path(value).expanduser().resolve()
  candidates=sorted(p.rglob('*')) if p.is_dir() else [p]
  for f in candidates:
   if f.is_file() and f.suffix.lower()=='.nef' and f.resolve() not in seen:items.append(f.resolve());seen.add(f.resolve())
 return items

def cli(argv=None):
 parser=argparse.ArgumentParser(description='Zf2Lumix: Nikon Zf NEF → S5M2-compatible RW2')
 parser.add_argument('inputs',nargs='+');parser.add_argument('-o','--output',required=True)
 parser.add_argument('--profile',choices=['auto','daylight','lowlight'],default='auto')
 parser.add_argument('--lens-policy',choices=['neutral','template'],default='neutral')
 args=parser.parse_args(argv);items=collect(args.inputs)
 if not items:parser.error('没有找到 NEF 文件')
 errors=0
 for p in items:
  try:
   out,report=convert(p,args.output,args.profile,args.lens_policy,status=lambda s:print(f'{p.name}: {s}',flush=True))
   print(out,flush=True)
   for w in report['warnings']:print('提示：'+w,flush=True)
  except Exception as e:errors+=1;print(f'失败 {p}: {e}',file=sys.stderr,flush=True)
 return 1 if errors else 0

if __name__=='__main__':raise SystemExit(cli())
