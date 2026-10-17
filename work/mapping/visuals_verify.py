from pathlib import Path
import json,numpy as np,cv2,rawpy
from PIL import Image,ImageDraw,ImageFont
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
W=Path('work/mapping');O=Path('outputs/mapping');S=Path('/Users/jay/Downloads/Samples')
R=json.loads((W/'mapping_results.json').read_text());C=json.loads((W/'cross_validation.json').read_text());proof=json.loads((W/'candidate_verification.json').read_text());ISOS=[100,200,400,800,1600,3200,6400,12800]
fig,axes=plt.subplots(2,2,figsize=(12,7),sharex=True)
for col,scene in enumerate(['daylight','lowlight']):
 for row,(metric,label) in enumerate([('median_relative_rgb_error_percent','Median relative RAW-RGB error (%)'),('median_angle_degrees','Median RAW-RGB angle (degrees)')]):
  ax=axes[row,col]
  a=[R['scenes'][scene]['by_iso'][str(i)]['fixed_iso100_matrix'][metric] for i in ISOS]
  b=[C['scenes'][scene][str(i)]['iso_and_color_holdout'][metric] for i in ISOS]
  ax.plot(range(8),a,'o--',color='#92959d',label='Fixed ISO100 matrix');ax.plot(range(8),b,'o-',color='#156f8b',label='ISO + color held out')
  ax.axvspan(2.85,3.15,color='#e0bd66',alpha=.3);ax.set_ylabel(label);ax.grid(alpha=.2);ax.set_ylim(bottom=0)
  if row==0:ax.set_title(scene.capitalize());ax.legend(fontsize=9)
  ax.set_xticks(range(8),[str(x) for x in ISOS]);ax.set_xlabel('ISO')
fig.suptitle('Zf to S5M2: paired-chart validation\nErrors in linear sensor RGB, not perceptual color difference',fontsize=14)
fig.tight_layout();fig.savefig(O/'03_iso_validation.png',dpi=160);plt.close(fig)
# Make same-renderer previews, bypassing embedded JPEGs.
font=ImageFont.truetype('/System/Library/Fonts/STHeiti Medium.ttc',25)
canvas=Image.new('RGB',(1840,1380),'#f2f1ed');draw=ImageDraw.Draw(canvas)
for row,scene in enumerate(['daylight','lowlight']):
 for col in range(2):
  p=S/'rw2'/scene/'iso800.rw2' if col==0 else O/f'{scene}_ISO800_NEF_to_RW2.rw2'
  with rawpy.imread(str(p)) as r:rgb=r.postprocess(use_camera_wb=True,no_auto_bright=True,half_size=True,output_bps=8)
  im=Image.fromarray(rgb);im.thumbnail((900,600));x=20+col*920;y=20+row*650
  lab=('明场' if row==0 else '暗场')+' ISO800 · '+('S5M2 实拍参考' if col==0 else 'Zf NEF 转换 / ISO800 未参与颜色拟合')
  draw.text((x,y),lab,font=font,fill='#222222');canvas.paste(im,(x,y+42))
draw.text((20,1325),'两列均由 LibRaw 从 RAW 显影，仅用于初步比较；松下照片格调效果待 LUMIX Lab 实测。',font=font,fill='#555555')
canvas.save(O/'04_candidate_comparison.jpg',quality=93)
# Independent Adobe decoding and direct raw-patch checks.
patches=json.loads((W/'patch_samples.json').read_text());local=json.loads((W/'local_registration.json').read_text())
centers=np.array(R['chart_centers_reference'])
for scene in ['daylight','lowlight']:
 name=f'{scene}_ISO800_NEF_to_RW2'
 with rawpy.imread(str(W/'adobe-dng'/(name+'.dng'))) as r:adobe=r.raw_image.copy()
 target=np.fromfile(W/(name+'.u16'),dtype='<u2').reshape(4008,6008)
 assert np.array_equal(adobe,target)
 proof[scene]['adobe_dng_converter_version']='17.0 (2043)';proof[scene]['adobe_decoded_mismatch_count']=0
 a=(target.astype(np.float32)-512)/16384
 planes=[a[0::2,0::2],(a[0::2,1::2]+a[1::2,0::2])/2,a[1::2,1::2]]
 rgb=np.stack([p.reshape(1002,2,1502,2).mean((1,3)) for p in planes],-1)
 H=np.array(local[f'nef_{scene}_800']['chart']['reference_to_image_H'])
 scale=6000/6048
 A=np.array([[scale,0,((1.5-8)*scale+4-1.5)/4],[0,scale,((1.5-4)*scale+4-1.5)/4],[0,0,1]])
 H=A@H;vals=[]
 for x,y in centers:
  X,Y=np.meshgrid(np.arange(-11,12),np.arange(-11,12));g=np.stack([X+x,Y+y],-1).astype(np.float32)
  q=cv2.perspectiveTransform(g.reshape(-1,1,2),H).reshape(g.shape)
  v=cv2.remap(rgb,q[...,0],q[...,1],cv2.INTER_LINEAR).reshape(-1,3).mean(0);vals.append(v)
 pred=np.array(vals);actual=np.array([v['mean'] for v in patches[f'rw2_{scene}_800']['chart']])
 rel=np.linalg.norm(pred-actual,axis=1)/np.linalg.norm(actual,axis=1)*100
 proof[scene]['candidate_chart_vs_real_target_median_relative_rgb_error_percent']=float(np.median(rel))
 proof[scene]['candidate_chart_vs_real_target_p95_relative_rgb_error_percent']=float(np.percentile(rel,95))
 print(scene,'Adobe identical; generated file chart error median/p95',np.median(rel),np.percentile(rel,95))
(O/'candidate_verification.json').write_text(json.dumps(proof,indent=2));(W/'candidate_verification.json').write_text(json.dumps(proof,indent=2))
