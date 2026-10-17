from pathlib import Path
import json, hashlib, subprocess
import numpy as np, cv2
from PIL import Image, ImageDraw, ImageFont
from skimage.color import rgb2lab, deltaE_ciede2000

W=Path('work/lab-round1'); O=Path('outputs/lab-round1'); S=Path('/Users/jay/Downloads/iso800-test-round1')
regions={'chart':[600,118,891,316],'portrait0':[129,359,278,512],'portrait1':[129,516,276,671],'portrait2':[1228,353,1380,511],'portrait3':[1228,510,1380,671]}
centers=np.array([(x,y) for y in [148,195,241,288] for x in [634,680,726,773,819,866]],float)
faces=np.array([(199,420),(177,462),(228,459),(203,558),(177,603),(231,601),(1280,452),(1323,450),(1305,491),(1303,554),(1280,600),(1327,600)],float)
font=ImageFont.truetype('/System/Library/Fonts/STHeiti Medium.ttc',22)
small=ImageFont.truetype('/System/Library/Fonts/STHeiti Medium.ttc',18)
def linear(x):return np.where(x<=.04045,x/12.92,((x+.055)/1.055)**2.4)
def srgb(x):return np.where(x<=.0031308,12.92*x,1.055*np.maximum(x,0)**(1/2.4)-.055)
def gray(a):
 g=np.maximum(a[...,1],0);return (np.clip(g/np.percentile(g,98),0,1)**.5*255).astype('uint8')
ref=gray(np.load('work/mapping/nef_daylight_100.npy'))
sift=cv2.SIFT_create(nfeatures=18000,contrastThreshold=.012)
k0,d0=sift.detectAndCompute(ref,None)
def register(im):
 g=np.asarray(im.resize((1500,1000),Image.Resampling.LANCZOS).convert('L'))
 k,d=sift.detectAndCompute(g,None)
 good=[m for m,n in cv2.BFMatcher().knnMatch(d0,d,k=2) if m.distance<.72*n.distance]
 x=np.array([k0[m.queryIdx].pt for m in good],np.float32);y=np.array([k[m.trainIdx].pt for m in good],np.float32)
 H,mask=cv2.findHomography(x,y,cv2.RANSAC,2.5)
 out={}
 for name,(x0,y0,x1,y1) in regions.items():
  predicted=cv2.perspectiveTransform(x[:,None],H)[:,0]
  take=(x[:,0]>x0)&(x[:,0]<x1)&(x[:,1]>y0)&(x[:,1]<y1)&(np.linalg.norm(y-predicted,axis=1)<20)
  xx=np.ascontiguousarray(x[take]);yy=np.ascontiguousarray(y[take])
  A,m=cv2.estimateAffine2D(xx,yy,method=cv2.RANSAC,ransacReprojThreshold=1,maxIters=5000)
  assert A is not None and m.sum()>=8,(name,len(xx))
  h=np.vstack([A,[0,0,1]])
  err=np.linalg.norm(cv2.perspectiveTransform(xx[:,None],h)[:,0]-yy,axis=1)[m.ravel()>0]
  out[name]={'H_canonical_to_quarter_JPEG':h.tolist(),'inliers':int(m.sum()),'median_error_quarter_pixels':float(np.median(err))}
 return out
def sample(a,h,point,r):
 # Dense grid at approximately native JPEG spacing, inside each patch.
 xx,yy=np.meshgrid(np.arange(-r,r+.001,.25),np.arange(-r,r+.001,.25))
 grid=np.stack([xx+point[0],yy+point[1]],-1).astype('float32')
 q=cv2.perspectiveTransform(grid.reshape(-1,1,2),h).reshape(grid.shape)*4+1.5
 v=cv2.remap(a,q[...,0],q[...,1],cv2.INTER_LINEAR).reshape(-1,3)/255.
 mean=srgb(np.mean(linear(v),axis=0))
 return {'srgb_linear_average':mean.tolist(),'lab_D65_2deg':rgb2lab(mean).tolist(),'channel_clipped_fraction':float(np.mean((v<=0)|(v>=1)))}
files={};imgs={};patches={};over=Image.new('RGB',(1500,1080),'#fafafa');od=ImageDraw.Draw(over)
meta=json.loads(subprocess.check_output(['exiftool','-json','-G1','-a',*[str(p) for p in sorted(S.glob('*.JPG'))]]))
(W/'metadata.json').write_text(json.dumps(meta,ensure_ascii=False,indent=2))
for row,scene in enumerate(['daylight','lowlight']):
 for col,kind in enumerate(['reference','NEF_to_RW2']):
  key=f'{scene}_ISO800_{kind}_lab';p=S/(key+'.JPG');im=Image.open(p)
  assert im.size==(6000,4000) and not im.info.get('icc_profile'), 'Inspect unexpected color profile'
  a=np.array(im.convert('RGB'));imgs[key]=a;regs=register(im)
  files[key]={'path':str(p),'sha256':hashlib.sha256(p.read_bytes()).hexdigest(),'registration':regs}
  patches[key]={}
  audit=im.resize((1500,1000),Image.Resampling.LANCZOS);ad=ImageDraw.Draw(audit)
  for group,pts,r in [('chart',centers,11),('portraits',faces,5)]:
   vals=[]
   for i,pt in enumerate(pts):
    h=np.array(regs['chart' if group=='chart' else f'portrait{i//3}']['H_canonical_to_quarter_JPEG'])
    vals.append(sample(a,h,pt,r))
    box=np.array([[pt[0]-r,pt[1]-r],[pt[0]+r,pt[1]-r],[pt[0]+r,pt[1]+r],[pt[0]-r,pt[1]+r]],np.float32)
    q=cv2.perspectiveTransform(box[:,None],h)[:,0];ad.polygon([tuple(v) for v in q],outline='yellow' if group=='chart' else 'cyan',width=2)
   patches[key][group]=vals
  audit.save(O/f'{key}_sampling.jpg',quality=93)
  over.paste(im.resize((750,500),Image.Resampling.LANCZOS),(col*750,row*540+40))
  od.text((col*750+15,row*540+10),f'{scene} | '+('S5M2 参考' if col==0 else 'Zf 转换'),font=font,fill='#222')
  print(key,{k:(v['inliers'],round(v['median_error_quarter_pixels'],3)) for k,v in regs.items()},flush=True)
over.save(O/'01_LUMIX_Lab实际导出对照.jpg',quality=95)
results={'method':'sRGB EXIF; invert sRGB EOTF per sampled pixel, mean linear RGB, encode sRGB, CIELAB D65/2deg, CIEDE2000 kL=kC=kH=1. No fitted exposure, WB, or color correction on JPEG. Local affine registration per chart / printed portrait.','style_confirmed':False,'files':files,'scenes':{}}
confirmation=W/'settings_confirmation.json'
if confirmation.exists(): results.update(json.loads(confirmation.read_text()))
for scene in ['daylight','lowlight']:
 result={}
 for group in ['chart','portraits']:
  a=np.array([v['lab_D65_2deg'] for v in patches[f'{scene}_ISO800_reference_lab'][group]])
  b=np.array([v['lab_D65_2deg'] for v in patches[f'{scene}_ISO800_NEF_to_RW2_lab'][group]])
  de=deltaE_ciede2000(a,b)
  result[group]={'median_deltaE00':float(np.median(de)),'p95_deltaE00':float(np.percentile(de,95)),'max_deltaE00':float(np.max(de)),'median_signed_delta_L':float(np.median(b[:,0]-a[:,0])),'per_patch_deltaE00':de.tolist(),'per_patch_delta_Lab':(b-a).tolist()}
 result['neutral_chart_median_deltaE00']=float(np.median(result['chart']['per_patch_deltaE00'][18:]))
 results['scenes'][scene]=result
 print(scene,result,flush=True)
(W/'patches.json').write_text(json.dumps(patches,indent=2));(O/'measurements.json').write_text(json.dumps(results,indent=2))
# Split swatches display the two measured averages, not theoretical chart colors.
canvas=Image.new('RGB',(1320,1020),'#f5f5f3');d=ImageDraw.Draw(canvas)
for s,scene in enumerate(['daylight','lowlight']):
 top=s*510;d.text((20,top+15),f'{scene}：每格左侧 S5M2 参考，右侧 Zf 转换；数字为 ΔE00',font=font,fill='#222')
 for i in range(24):
  x=20+(i%6)*216;y=top+60+(i//6)*110
  for j,kind in enumerate(['reference','NEF_to_RW2']):
   c=patches[f'{scene}_ISO800_{kind}_lab']['chart'][i]['srgb_linear_average'];color=tuple(np.rint(np.array(c)*255).astype(int))
   d.rectangle((x+j*95,y,x+(j+1)*95-1,y+69),fill=color)
  v=results['scenes'][scene]['chart']['per_patch_deltaE00'][i];d.text((x,y+75),f'{i+1:02d}   {v:.2f}',font=small,fill='#222')
canvas.save(O/'02_色卡平均颜色对照.png')
