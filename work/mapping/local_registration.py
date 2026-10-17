from pathlib import Path
import json,numpy as np,cv2
W=Path('work/mapping');regs=json.loads((W/'registration.json').read_text());records=json.loads((W/'inventory.json').read_text())
regions={'chart':[600,118,891,316],'portrait0':[129,359,278,512],'portrait1':[129,516,276,671],'portrait2':[1228,353,1380,511],'portrait3':[1228,510,1380,671]}
def gray(a):
 g=np.maximum(a[...,1],0);return (np.clip(g/np.percentile(g,98),0,1)**.5*255).astype('uint8')
ref=gray(np.load(W/'nef_daylight_100.npy'));sift=cv2.SIFT_create(nfeatures=10000,contrastThreshold=.015)
k0,d0=sift.detectAndCompute(ref,None)
output={}
for r in records:
 key=r['key'];g=gray(np.load(W/(key+'.npy')));k,d=sift.detectAndCompute(g,None);H0=np.array(regs[key]['reference_to_image_H']);item={}
 for name,(x0,y0,x1,y1) in regions.items():
  idx=[i for i,kp in enumerate(k0) if x0<kp.pt[0]<x1 and y0<kp.pt[1]<y1];ds=d0[idx]
  good=[]
  for m,n in cv2.BFMatcher().knnMatch(ds,d,k=2):
   if m.distance<.7*n.distance:
    x=np.array(k0[idx[m.queryIdx]].pt);y=np.array(k[m.trainIdx].pt)
    yp=cv2.perspectiveTransform(x.astype('float32').reshape(1,1,2),H0)[0,0]
    if np.linalg.norm(yp-y)<30:good.append((x,y))
  H=H0;nin=0;err=None
  if len(good)>=8:
   x,y=np.array(good,dtype=np.float32).transpose(1,0,2)
   A,mask=cv2.estimateAffine2D(np.ascontiguousarray(x),np.ascontiguousarray(y),method=cv2.RANSAC,ransacReprojThreshold=1.2,maxIters=3000)
   if A is not None and mask.sum()>=8:
    H=np.vstack([A,[0,0,1]]);nin=int(mask.sum());res=cv2.perspectiveTransform(x[:,None],H)[:,0]-y;err=float(np.median(np.linalg.norm(res[mask.ravel()>0],axis=1)))
  item[name]={'reference_to_image_H':H.tolist(),'inliers':nin,'median_error':err,'fallback_global':nin==0}
 output[key]=item
(W/'local_registration.json').write_text(json.dumps(output,indent=2))
for key in ['rw2_daylight_100','rw2_lowlight_100']:print(key,{k:(v['inliers'],v['median_error']) for k,v in output[key].items()})
