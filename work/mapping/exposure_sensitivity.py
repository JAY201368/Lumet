from pathlib import Path
import json,numpy as np
W=Path('work/mapping');O=Path('outputs/mapping');P=json.loads((W/'patch_samples.json').read_text());CV=json.loads((W/'cross_validation.json').read_text());ISOS=[100,200,400,800,1600,3200,6400,12800]
def pair(s,i):return [np.array([r['mean'] for r in P[f'{c}_{s}_{i}']['chart']]) for c in ['nef','rw2']]
def fit(x,y):
 w=1/np.maximum(np.linalg.norm(y,axis=1),.025);return np.linalg.lstsq(x*w[:,None],y*w[:,None],rcond=None)[0]
report={}
for s in ['daylight','lowlight']:
 out={}
 for iso in ISOS:
  lo,hi=CV['scenes'][s][str(iso)]['training_neighbor_isos'];a=0 if hi==lo else np.log2(iso/lo)/np.log2(hi/lo)
  x,y=pair(s,iso);pred=[]
  for p in range(24):
   keep=np.arange(24)!=p;models=[]
   for i in [lo,hi]:
    tx,ty=pair(s,i);models.append(fit(tx[keep],ty[keep]))
   pred.append(x[p]@(models[0]*(1-a)+models[1]*a))
  pred=np.array(pred);err=np.linalg.norm(pred-y,axis=1)/np.linalg.norm(y,axis=1)*100
  out[str(iso)]={'without_exif_shutter_correction_median_relative_rgb_error_percent':float(np.median(err)),
   'with_exif_shutter_correction_median_relative_rgb_error_percent':CV['scenes'][s][str(iso)]['iso_and_color_holdout']['median_relative_rgb_error_percent']}
 report[s]=out
print(json.dumps(report,indent=2));(O/'exposure_sensitivity.json').write_text(json.dumps(report,indent=2))
