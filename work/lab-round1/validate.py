from pathlib import Path
import json,hashlib
import numpy as np,cv2
from PIL import Image
from skimage.color import rgb2lab,deltaE_ciede2000
W=Path('work/lab-round1');O=Path('outputs/lab-round1')
r=json.loads((O/'measurements.json').read_text())
# Published Sharma et al. supplemental CIEDE2000 test pair.
assert abs(float(deltaE_ciede2000(np.array([50,2.6772,-79.7751]),np.array([50,0,-82.7485])))-2.0425)<.00005
def avg(a,h,pt,radius,offset=(0,0)):
 xx,yy=np.meshgrid(np.arange(-radius,radius+.001,.25),np.arange(-radius,radius+.001,.25))
 g=np.stack([xx+pt[0],yy+pt[1]],-1).astype('float32')
 q=cv2.perspectiveTransform(g.reshape(-1,1,2),h).reshape(g.shape)*4+1.5+np.array(offset,dtype=np.float32)
 v=cv2.remap(a,q[...,0],q[...,1],cv2.INTER_LINEAR).reshape(-1,3)/255
 lin=np.where(v<=.04045,v/12.92,((v+.055)/1.055)**2.4).mean(0)
 return rgb2lab(np.where(lin<=.0031308,12.92*lin,1.055*lin**(1/2.4)-.055))
pts=np.array([(x,y) for y in [148,195,241,288] for x in [634,680,726,773,819,866]],float)
sens={}
for scene in ['daylight','lowlight']:
 vals={};arr={};h={}
 for kind in ['reference','NEF_to_RW2']:
  f=r['files'][f'{scene}_ISO800_{kind}_lab'];p=Path(f['path']);assert hashlib.sha256(p.read_bytes()).hexdigest()==f['sha256']
  arr[kind]=np.array(Image.open(p));h[kind]=np.array(f['registration']['chart']['H_canonical_to_quarter_JPEG'])
 for radius in [8,11,13]:
  a=np.array([avg(arr['reference'],h['reference'],p,radius) for p in pts])
  for off in [(0,0),(-2,0),(2,0),(0,-2),(0,2)]:
   b=np.array([avg(arr['NEF_to_RW2'],h['NEF_to_RW2'],p,radius,off) for p in pts]);de=deltaE_ciede2000(a,b)
   vals[f'radius{radius}_offset{off}']={'median':float(np.median(de)),'max':float(de.max())}
 sens[scene]=vals
r['validation']={'source_jpeg_hashes_unchanged':True,'CIEDE2000_reference_pair_passed':True,'chart_sampling_sensitivity':sens,'sensitivity_description':'Patch half-width 32/44/52 native pixels; independently shift converted image sampling by 2 native pixels in each cardinal direction. These are robustness checks, not statistical confidence intervals.'}
(O/'measurements.json').write_text(json.dumps(r,indent=2))
for s,v in sens.items():print(s,'median range',min(x['median'] for x in v.values()),max(x['median'] for x in v.values()),'max range',min(x['max'] for x in v.values()),max(x['max'] for x in v.values()))
