from pathlib import Path
import json,numpy as np
from fractions import Fraction
W=Path('work/mapping');O=Path('outputs/mapping')
P=json.loads((W/'patch_samples.json').read_text());I={r['key']:r for r in json.loads((W/'inventory.json').read_text())};ISOS=[100,200,400,800,1600,3200,6400,12800]
results=[]
for cam in ['nef','rw2']:
 for scene in ['daylight','lowlight']:
  base=I[f'{cam}_{scene}_100'];x=np.array([p['mean'] for p in P[base['key']]['chart']]);base_exp=100*float(Fraction(str(base['metadata']['ExposureTime'])))
  for iso in ISOS:
   key=f'{cam}_{scene}_{iso}';record=I[key];expected=iso*float(Fraction(str(record['metadata']['ExposureTime'])))/base_exp
   y=np.array([p['mean'] for p in P[key]['chart']])/expected
   gain=float(np.sum(x*y)/np.sum(x*x));r=y-gain*x
   # Gray ramp affine regression diagnoses black/exposure biases; it is not
   # a physical noise measurement and is not incorporated into conversion.
   A=np.column_stack([x[18:,1],np.ones(6)]);coef=np.linalg.lstsq(A,y[18:,1],rcond=None)[0]
   results.append({'camera':cam,'scene':scene,'iso':iso,'expected_iso_times_shutter_ratio':expected,
      'scalar_gain_after_metadata_exposure_normalization':gain,'gray_green_slope':float(coef[0]),'gray_green_intercept_raw_counts':float(coef[1]*16384),
      'residual_rms_relative_to_signal_percent':float(np.linalg.norm(r)/np.linalg.norm(y)*100)})
for s in ['daylight','lowlight']:
 print(s)
 for iso in ISOS:
  n=next(r for r in results if r['camera']=='nef' and r['scene']==s and r['iso']==iso);p=next(r for r in results if r['camera']=='rw2' and r['scene']==s and r['iso']==iso)
  print(iso,'N gain',round(n['scalar_gain_after_metadata_exposure_normalization'],4),'P gain',round(p['scalar_gain_after_metadata_exposure_normalization'],4),'N/P gray intercept',round(n['gray_green_intercept_raw_counts'],1),round(p['gray_green_intercept_raw_counts'],1))
(O/'iso_diagnostics.json').write_text(json.dumps(results,indent=2))
