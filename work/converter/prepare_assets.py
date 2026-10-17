"""Build compact, image-free RW2 templates from the local calibration set."""
from pathlib import Path
import json, shutil, struct, zlib, sys, hashlib
HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
sys.path.insert(0,str(ROOT/'work'))
from rebuild_rw2 import parse_ifd
records={r['key']:r for r in json.loads((ROOT/'work/mapping/inventory.json').read_text())}
fit=json.loads((ROOT/'work/mapping/mapping_results.json').read_text())
cv=json.loads((ROOT/'work/mapping/cross_validation.json').read_text())
profiles={'version':'1.0.0','iso_anchors':[100,200,400,800,1600,3200,6400,12800],
 'matrix_convention':'row RGB @ matrix; black-subtracted 14-bit linear signal',
 'iso800_policy':'Preserve validated ISO400/1600 interpolation, not an ISO800 refit', 'scenes':{}}
for scene in ['daylight','lowlight']:
 profiles['scenes'][scene]={}
 for iso in profiles['iso_anchors']:
  key=f'{scene}_{iso}';n=records['nef_'+key];p=records['rw2_'+key]
  b=Path(p['path']).read_bytes();tags=parse_ifd(b)
  cut=min(tags[t][0] for t in [0x2e,0x127])
  assert all(pos+size<=cut for t,(pos,size,_,_) in tags.items() if t not in [0x2e,0x127])
  prefix=bytearray(b[:cut])
  # No donor image pixels in distributed templates, including embedded thumbnail.
  pos,size,_,_=tags[0x2e];jpeg=b[pos:pos+size];assert jpeg[:4]==b'\xff\xd8\xff\xe1'
  length=struct.unpack_from('>H',jpeg,4)[0];app=bytearray(jpeg[6:4+length]);assert app[:6]==b'Exif\0\0'
  base=6;root=base+struct.unpack_from('<I',app,base+4)[0];count=struct.unpack_from('<H',app,root)[0]
  nxt=struct.unpack_from('<I',app,root+2+12*count)[0]
  if nxt:
   q=base+nxt;cnt=struct.unpack_from('<H',app,q)[0];tt={}
   for i in range(cnt):
    e=q+2+12*i;t,typ,c,v=struct.unpack_from('<HHII',app,e);tt[t]=(e,v)
   if 0x201 in tt and 0x202 in tt:
    start=base+tt[0x201][1];length=tt[0x202][1];app[start:start+length]=b'\0'*length
  (HERE/'assets/templates'/f'{key}.prefix.z').write_bytes(zlib.compress(prefix,9))
  (HERE/'assets/templates'/f'{key}.exif.z').write_bytes(zlib.compress(app,9))
  profiles['scenes'][scene][str(iso)]={
   'matrix':cv['scenes'][scene][str(iso)]['matrix'] if iso==800 else fit['scenes'][scene]['by_iso'][str(iso)]['matrix'],
   'source_wb':n['wb'][:3],'target_wb':p['wb'][:3],
   'template':key,'template_source_sha256':hashlib.sha256(b).hexdigest()}
(HERE/'assets/profiles.json').write_text(json.dumps(profiles,indent=2))
shutil.copy2(ROOT/'work/encode_pana8.cpp',HERE/'encode_pana8.cpp')
shutil.copy2('/usr/local/bin/exiftool',HERE/'vendor/exiftool')
shutil.copytree('/usr/local/bin/lib',HERE/'vendor/lib',dirs_exist_ok=True)
print('Prepared compact templates, profiles, and bundled metadata reader.')
