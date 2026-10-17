from pathlib import Path
import cv2,json,numpy as np
from PIL import Image,ImageDraw,ImageFont
W=Path('work/mapping');OUT=Path('outputs/mapping')
records=json.loads((W/'inventory.json').read_text());infos={r['key']:r for r in records}

def gray(a):
 g=np.maximum(a[...,1],0);g=np.clip(g/np.percentile(g,98),0,1)**0.5
 return (g*255).astype('uint8')

def display(a,key):
 wb=np.array(infos[key]['wb'][:3]);wb/=wb[1]
 return (np.clip(np.maximum(a,0)*wb,0,1)**(1/2.2)*255).astype('uint8')

refkey='nef_daylight_100';ref=np.load(W/(refkey+'.npy'));g0=gray(ref)
sift=cv2.SIFT_create(nfeatures=8000);k0,d0=sift.detectAndCompute(g0,None)
results={}
for r in records:
 key=r['key'];arr=np.load(W/(key+'.npy'));g=gray(arr)
 if key==refkey:H=np.eye(3);nin=0;med=0
 else:
  k,d=sift.detectAndCompute(g,None);matches=cv2.BFMatcher().knnMatch(d0,d,k=2)
  good=[m for m,n in matches if m.distance<.68*n.distance]
  x=np.float32([k0[m.queryIdx].pt for m in good]);y=np.float32([k[m.trainIdx].pt for m in good])
  H,mask=cv2.findHomography(x,y,cv2.RANSAC,2.0,maxIters=5000)
  assert H is not None
  err=np.linalg.norm(cv2.perspectiveTransform(x[:,None,:],H)[:,0]-y,axis=1)
  nin=int(mask.sum());med=float(np.median(err[mask.ravel()>0]))
 results[key]={'reference_to_image_H':H.tolist(),'inliers':nin,'median_inlier_error_binned_pixels':med}
 print(key,nin,round(med,3),flush=True)
(W/'registration.json').write_text(json.dumps(results,indent=2))
im=Image.fromarray(display(ref,refkey));d=ImageDraw.Draw(im);font=ImageFont.truetype('/System/Library/Fonts/Supplemental/Arial.ttf',16)
for x in range(500,950,25):d.line((x,100,x,350),fill='white',width=1);d.text((x,90),str(x),font=font,fill='white')
for y in range(100,350,25):d.line((500,y,950,y),fill='white',width=1);d.text((470,y),str(y),font=font,fill='white')
im.crop((460,75,975,375)).resize((1030,600)).save(W/'chart_coordinates.jpg')
# A registration check overlays source edges on target for the color chart.
for scene in ['daylight','lowlight']:
 key='rw2_'+scene+'_100';a=np.load(W/(key+'.npy'));H=np.array(results[key]['reference_to_image_H'])
 warped=cv2.warpPerspective(a,np.linalg.inv(H),(ref.shape[1],ref.shape[0]))
 Image.fromarray(display(warped,key)).save(W/(scene+'_registered.jpg'))
