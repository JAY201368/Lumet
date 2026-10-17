# Reuses the saved patch measurements without rerunning registration.
from pathlib import Path
import json,numpy as np
from fractions import Fraction
W=Path('work/mapping');OUT=Path('outputs/mapping')
samples=json.loads((W/'patch_samples.json').read_text());info={r['key']:r for r in json.loads((W/'inventory.json').read_text())}
R=json.loads((W/'mapping_results.json').read_text());ISOS=[100,200,400,800,1600,3200,6400,12800]

def pair(scene,iso,kind='chart'):
 nk=f'nef_{scene}_{iso}';pk=f'rw2_{scene}_{iso}';x=np.array([p['mean'] for p in samples[nk][kind]]);y=np.array([p['mean'] for p in samples[pk][kind]])
 ratio=float(Fraction(str(info[pk]['metadata']['ExposureTime']))/Fraction(str(info[nk]['metadata']['ExposureTime'])))
 return x,y/ratio,ratio

def fit(x,y,mode='matrix'):
 w=1/np.maximum(np.linalg.norm(y,axis=1),.025)
 if mode=='diagonal':return np.diag(np.sum(x*y*w[:,None]**2,0)/np.sum(x*x*w[:,None]**2,0))
 return np.linalg.lstsq(x*w[:,None],y*w[:,None],rcond=None)[0]

def metrics(pred,y):
 re=np.linalg.norm(pred-y,axis=1)/np.linalg.norm(y,axis=1)*100
 an=np.degrees(np.arccos(np.clip(np.sum(pred*y,1)/np.linalg.norm(pred,axis=1)/np.linalg.norm(y,axis=1),-1,1)))
 return {'median_relative_rgb_error_percent':float(np.median(re)),'p95_relative_rgb_error_percent':float(np.percentile(re,95)),
 'median_angle_degrees':float(np.median(an)),'p95_angle_degrees':float(np.percentile(an,95)),
 'relative_rgb_error_percent':re.tolist(),'angle_degrees':an.tolist()}

def model(scene,iso,exclude_patch=None,mode='matrix'):
 others=[i for i in ISOS if i!=iso]
 lo=max([i for i in others if i<iso],default=others[0]);hi=min([i for i in others if i>iso],default=others[-1])
 mat=[]
 for i in [lo,hi]:
  x,y,_=pair(scene,i);keep=np.arange(24)!=exclude_patch if exclude_patch is not None else np.ones(24,bool)
  mat.append(fit(x[keep],y[keep],mode))
 alpha=0 if lo==hi else np.log2(iso/lo)/np.log2(hi/lo)
 return mat[0]*(1-alpha)+mat[1]*alpha,[lo,hi]

CV={'description':'Leave-one-ISO-out interpolation in log2(ISO), endpoint nearest-neighbor; nested leave-one-color-patch-out excludes that color from both training ISO datasets. No target test RAW colors used to predict the test ISO.', 'scenes':{}}
for scene in ['daylight','lowlight']:
 vals={}
 for iso in ISOS:
  x,y,ratio=pair(scene,iso);m,neighbors=model(scene,iso)
  pred=np.array([x[j]@model(scene,iso,j)[0] for j in range(24)])
  diag=np.array([x[j]@model(scene,iso,j,'diagonal')[0] for j in range(24)])
  px,py,_=pair(scene,iso,'portraits')
  vals[str(iso)]={'training_neighbor_isos':neighbors,'matrix':m.tolist(),'iso_holdout':metrics(x@m,y),
   'iso_and_color_holdout':metrics(pred,y),'diagonal_iso_and_color_holdout':metrics(diag,y),'portrait_holdout':metrics(px@m,py)}
  print(scene,iso,neighbors,'ISO+color',round(vals[str(iso)]['iso_and_color_holdout']['median_relative_rgb_error_percent'],3),'angle',round(vals[str(iso)]['iso_and_color_holdout']['median_angle_degrees'],3),'portraits',round(vals[str(iso)]['portrait_holdout']['median_relative_rgb_error_percent'],3))
 CV['scenes'][scene]=vals
(OUT/'cross_validation.json').write_text(json.dumps(CV,indent=2));(W/'cross_validation.json').write_text(json.dumps(CV,indent=2))
