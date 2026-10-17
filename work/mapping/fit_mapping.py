from pathlib import Path
import numpy as np,cv2,json
from fractions import Fraction
from PIL import Image,ImageDraw,ImageFont
W=Path('work/mapping');OUT=Path('outputs/mapping')
rec=json.loads((W/'inventory.json').read_text());info={r['key']:r for r in rec};regs=json.loads((W/'registration.json').read_text())
local=json.loads((W/'local_registration.json').read_text())
ISOS=[100,200,400,800,1600,3200,6400,12800];SCENES=['daylight','lowlight']
centers=np.array([(x,y) for y in [148,195,241,288] for x in [634,680,726,773,819,866]],float)
# Separate evaluation-only areas in printed portraits. Coordinates in the
# reference 1/4-resolution mosaic RGB image; these are not real human skin.
external=np.array([(199,420),(177,462),(228,459),(203,558),(177,603),(231,601),
                   (1280,452),(1323,450),(1305,491),(1303,554),(1280,600),(1327,600)],float)

def sec(v):return float(Fraction(str(v)))
def extract(key,points,radius):
 a=np.load(W/(key+'.npy'));H=np.array(regs[key]['reference_to_image_H']);stats=[]
 for idx,(x,y) in enumerate(points):
  region='chart' if len(points)==24 else f'portrait{idx//3}'
  H=np.array(local[key][region]['reference_to_image_H'])
  # map a small reference square into the native image; sampling is via
  # perspective warp, so we avoid shifting manually between camera frames.
  X,Y=np.meshgrid(np.arange(-radius,radius+1),np.arange(-radius,radius+1));grid=np.stack([X+x,Y+y],-1).astype(np.float32)
  q=cv2.perspectiveTransform(grid.reshape(-1,1,2),H).reshape(grid.shape)
  vals=cv2.remap(a,q[...,0],q[...,1],cv2.INTER_LINEAR).reshape(-1,3)
  stats.append({'mean':np.mean(vals,0).tolist(),'median':np.median(vals,0).tolist(),'std':np.std(vals,0).tolist(),
                'min':np.min(vals,0).tolist(),'max':np.max(vals,0).tolist()})
 return stats

samples={}
for r in rec:
 key=r['key']; samples[key]={'chart':extract(key,centers,11),'portraits':extract(key,external,5)}
(W/'patch_samples.json').write_text(json.dumps(samples,indent=2))

def paired(scene,iso,group='chart'):
 n=f'nef_{scene}_{iso}';p=f'rw2_{scene}_{iso}'
 x=np.array([s['mean'] for s in samples[n][group]])
 y=np.array([s['mean'] for s in samples[p][group]])
 ratio=sec(info[p]['metadata']['ExposureTime'])/sec(info[n]['metadata']['ExposureTime'])
 return x,y/ratio,ratio

def fit(x,y,kind='matrix'):
 # Weighted least squares: each patch is roughly equal in relative RGB error,
 # with a 0.025 target-vector floor to prevent near-black noise dominating.
 weights=1/np.maximum(np.linalg.norm(y,axis=1),.025)
 if kind=='scalar':return np.eye(3)*np.sum((x*weights[:,None])*(y*weights[:,None]))/np.sum((x*weights[:,None])**2)
 if kind=='diagonal':return np.diag(np.sum(x*y*weights[:,None]**2,0)/np.sum(x*x*weights[:,None]**2,0))
 return np.linalg.lstsq(x*weights[:,None],y*weights[:,None],rcond=None)[0]

def metrics(pred,y):
 rel=np.linalg.norm(pred-y,axis=1)/np.maximum(np.linalg.norm(y,axis=1),1e-8)
 angle=np.degrees(np.arccos(np.clip(np.sum(pred*y,axis=1)/(np.linalg.norm(pred,axis=1)*np.linalg.norm(y,axis=1)),-1,1)))
 return {'median_relative_rgb_error_percent':float(np.median(rel)*100),'p95_relative_rgb_error_percent':float(np.percentile(rel,95)*100),
         'median_angle_degrees':float(np.median(angle)),'p95_angle_degrees':float(np.percentile(angle,95)),
         'rmse_normalized_raw':float(np.sqrt(np.mean((pred-y)**2))),
         'per_patch_relative_error_percent':(rel*100).tolist(),'per_patch_angle_degrees':angle.tolist()}

results={'normalization':'(raw - per_channel_black) / 16384; green averaged; no white balance, no color matrix, no gamma',
 'matrix_convention':'row RGB vector @ M; target normalized to same shutter duration as source',
 'chart_centers_reference':centers.tolist(),'portrait_centers_reference':external.tolist(),'scenes':{}}
for scene in SCENES:
 x0,y0,_=paired(scene,100);model=fit(x0,y0);diagonal=fit(x0,y0,'diagonal');scalar=fit(x0,y0,'scalar')
 # Leave ONE COLOR PATCH out across the fit: the holdout is an entire color,
 # never random pixels from that same patch.
 loo=[]
 for i in range(24):
  keep=np.arange(24)!=i;loo.append(x0[i]@fit(x0[keep],y0[keep]))
 vals={'iso100_matrix':model.tolist(),'iso100_diagonal':diagonal.tolist(),
       'iso100_in_sample':metrics(x0@model,y0),'iso100_scalar_baseline':metrics(x0@scalar,y0),
       'iso100_diagonal_baseline':metrics(x0@diagonal,y0),'iso100_leave_one_patch_out':metrics(np.array(loo),y0),
       'by_iso':{}}
 for iso in ISOS:
  x,y,ratio=paired(scene,iso);xp,yp,_=paired(scene,iso,'portraits');m=fit(x,y)
  # exposure multiplier diagnosed on gray patches only. Not applied by the
  # deployed baseline; this uses target data and is diagnostic only.
  pred=x@model; g=np.sum(pred[18:]*y[18:])/np.sum(pred[18:]**2)
  vals['by_iso'][str(iso)]={'shutter_target_over_source':ratio,'fixed_iso100_matrix':metrics(pred,y),
    'refit_this_iso':metrics(x@m,y),'matrix':m.tolist(),'gray_fitted_gain_diagnostic_only':float(g),
    'fixed_matrix_after_gray_gain_diagnostic_only':metrics(pred*g,y),
    'portraits_fixed_matrix':metrics(xp@model,yp),
    'source_gray_rgb':x[18:].tolist(),'target_gray_rgb':y[18:].tolist()}
 results['scenes'][scene]=vals
# Transfer illumination models without refitting.
for scene,other in [('daylight','lowlight'),('lowlight','daylight')]:
 x,y,_=paired(scene,100);m=np.array(results['scenes'][other]['iso100_matrix'])
 results['scenes'][scene]['other_light_matrix_test']=metrics(x@m,y)
# Candidate universal model evaluated by leave-one-illumination-out above;
# pooled training score alone is explicitly not generalization evidence.
x=np.concatenate([paired(s,100)[0] for s in SCENES]);y=np.concatenate([paired(s,100)[1] for s in SCENES]);m=fit(x,y)
results['pooled_iso100_matrix']=m.tolist();results['pooled_training_score']=metrics(x@m,y)
(OUT/'mapping_results.json').write_text(json.dumps(results,indent=2));(W/'mapping_results.json').write_text(json.dumps(results,indent=2))
for scene,vals in results['scenes'].items():
 print('\n'+scene,'M',np.array(vals['iso100_matrix']))
 for typ in ['iso100_in_sample','iso100_scalar_baseline','iso100_diagonal_baseline','iso100_leave_one_patch_out','other_light_matrix_test']:
  v=vals[typ];print(typ,round(v['median_relative_rgb_error_percent'],3),round(v['median_angle_degrees'],3))
 for iso,v in vals['by_iso'].items():print(iso,round(v['fixed_iso100_matrix']['median_relative_rgb_error_percent'],3),round(v['fixed_iso100_matrix']['median_angle_degrees'],3),'gain',round(v['gray_fitted_gain_diagnostic_only'],4),'portraits',round(v['portraits_fixed_matrix']['median_relative_rgb_error_percent'],2))
# ROI audit. The displayed colors are diagnostic camera RGB, not Panasonic rendering.
font=ImageFont.truetype('/System/Library/Fonts/Supplemental/Arial.ttf',17)
a=np.load(W/'nef_daylight_100.npy');wb=np.array(info['nef_daylight_100']['wb'][:3]);wb/=wb[1]
im=Image.fromarray((np.clip(a*wb,0,1)**(1/2.2)*255).astype('uint8'));d=ImageDraw.Draw(im)
for i,(x,y) in enumerate(centers):d.rectangle((x-11,y-11,x+11,y+11),outline='yellow',width=2);d.text((x-9,y-9),str(i+1),font=font,fill='yellow')
for i,(x,y) in enumerate(external):d.ellipse((x-5,y-5,x+5,y+5),outline='cyan',width=2)
im.save(OUT/'02_sampling_regions.jpg',quality=95)
