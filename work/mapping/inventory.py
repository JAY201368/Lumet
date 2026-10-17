from pathlib import Path
import json,hashlib,struct,sys
import rawpy,numpy as np
from PIL import Image,ImageDraw,ImageFont
ROOT=Path(__file__).resolve().parents[2]; W=ROOT/'work/mapping'; OUT=ROOT/'outputs/mapping'
S=Path('/Users/jay/Downloads/Samples')
metadata=json.loads((W/'metadata.json').read_text());lookup={d['SourceFile']:d for d in metadata}
records=[];previews=[]
for camera in ['nef','rw2']:
 for scene in ['daylight','lowlight']:
  for iso in [100,200,400,800,1600,3200,6400,12800]:
   p=S/camera/scene/f'iso{iso}.{camera}'; key=f'{camera}_{scene}_{iso}'; cache=W/(key+'.npy')
   with rawpy.imread(str(p)) as r:
    raw=r.raw_image_visible;h,w=raw.shape;h-=h%4;w-=w%4
    planes={}
    for y in range(2):
     for x in range(2):
      c=r.raw_pattern[y,x];plane=raw[y:h:2,x:w:2].astype(np.float32)-r.black_level_per_channel[c]
      planes[c]=plane.reshape(h//4,2,w//4,2).mean((1,3))
    rgb=np.stack([planes[0],(planes[1]+planes[3])/2,planes[2]],axis=-1)/16384
    np.save(cache,rgb)
    desc={'key':key,'camera':camera,'scene':scene,'iso':iso,'path':str(p),'sha256':hashlib.sha256(p.read_bytes()).hexdigest(),
      'sizes':r.sizes._asdict(),'black':r.black_level_per_channel,'white':r.white_level,'raw_pattern':r.raw_pattern.tolist(),'wb':r.camera_whitebalance,
      'rgb_xyz_matrix':r.rgb_xyz_matrix.tolist(),'raw_max':int(raw.max()),'near_white_fraction':float(np.mean(raw>=r.white_level-8)),
      'raw_min':int(raw.min()),'metadata':lookup[str(p)]}
    if camera=='rw2':
     sys.path.insert(0,str(ROOT/'work'));from rebuild_rw2 import parse_ifd
     b=p.read_bytes();tags=parse_ifd(b)
     def vals(t,fmt):
      pos=tags[t][0];n=struct.unpack_from('<H',b,pos)[0];return list(struct.unpack_from('<'+fmt*n,b,pos+2))
     desc['codec']={'format':struct.unpack_from('<H',b,tags[0x2d][0])[0], 'initial':[struct.unpack_from('<H',b,tags[t][0])[0] for t in range(0x3c,0x40)],'q':vals(0x41,'H'),'gamma39':vals(0x39,'I'),'gamma3a':vals(0x3a,'I')}
    records.append(desc)
    if iso==100:
     wb=np.array(r.camera_whitebalance[:3]);wb/=wb[1]
     display=np.clip(rgb*wb,0,1)**(1/2.2)
     im=Image.fromarray((display*255).astype(np.uint8));im.thumbnail((900,600));previews.append((im,f'{camera.upper()} / {scene} / ISO100'))
   print(key,desc['sizes']['raw_width'],desc['sizes']['raw_height'],desc['black'],desc['near_white_fraction'],flush=True)
(W/'inventory.json').write_text(json.dumps(records,indent=2));(OUT/'inventory.json').write_text(json.dumps(records,indent=2))
font=ImageFont.truetype('/System/Library/Fonts/Supplemental/Arial.ttf',26)
canvas=Image.new('RGB',(1840,1330),'#eeeeea');d=ImageDraw.Draw(canvas)
for i,(im,label) in enumerate(previews):
 # camera columns, illumination rows
 col=i//2;row=i%2;x=20+col*920;y=20+row*650
 d.text((x,y),label,font=font,fill='black');canvas.paste(im,(x,y+40))
canvas.save(OUT/'01_sample_overview.jpg',quality=93)
