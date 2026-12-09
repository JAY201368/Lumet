"""Original secondProcess GPU comparison, including edge and impulse probes.

Only the final demosaic chroma smoothing/reconstruction is covered.
"""
import argparse
import hashlib
import json
from pathlib import Path
import random
import struct
import subprocess
import tempfile
from reference_demosaic import second_process


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--bundle',type=Path,default=Path('/Applications/LUMIX Lab.app/Wrapper/LUMIXLab.app'))
    parser.add_argument('--report',type=Path,required=True)
    args=parser.parse_args();here=Path(__file__).parent
    library=args.bundle/'Frameworks/TECHOR_FilterKit.framework/default.metallib'
    digest=hashlib.sha256(library.read_bytes()).hexdigest()
    if digest!=json.loads((here/'metal-ir-inventory.json').read_text())['library_sha256']:
        raise ValueError('Metal library changed; re-audit')
    cases=[];rng=random.Random(20261031)
    for w,h in ((1,1),(1,7),(7,1),(2,2),(5,7),(16,16)):
        cases.append((f'random-{w}x{h}',w,h,[(rng.randrange(65536),rng.randrange(-32768,32768),rng.randrange(-32768,32768)) for _ in range(w*h)]))
        for chroma in (-32768,-17,-1,0,1,17,32767):
            cases.append((f'constant-{w}x{h}-{chroma}',w,h,[(32768,chroma,chroma)]*(w*h)))
    # Every possible 3x3 contribution and each sign; distinguish center/top-right.
    for y in range(3):
        for x in range(3):
            for sign in (-1,1):
                data=[(1000,0,0)]*25;data[(y+1)*5+x+1]=(1000,160*sign,-160*sign)
                cases.append((f'impulse-{x}-{y}-{sign}',5,5,data))
    for base in (0,65535):
        cases.append((f'saturation-{base}',5,5,[(base,32767,-32768)]*25))
    jobs=[];rows=[]
    with tempfile.TemporaryDirectory(prefix='zf2lumix-demosaic-oracle-') as directory:
        root=Path(directory)
        (root/'params').write_bytes(bytes(16))
        for index,(name,w,h,pixels) in enumerate(cases):
            prefix=str(index)
            (root/(prefix+'in')).write_bytes(b''.join(struct.pack('<Hhh',*p) for p in pixels))
            (root/(prefix+'size')).write_bytes(struct.pack('<II',w,h))
            jobs.append(dict(name=name,kernel='secondProcess',buffers=[prefix+'in','','params',prefix+'size'],
                             output=prefix+'out',outputBytes=w*h*6,pixels=w*h,gridWidth=w,gridHeight=h))
        (root/'jobs.json').write_text(json.dumps(jobs))
        executable=root/'oracle'
        subprocess.run(['swiftc',str(here/'metal_oracle.swift'),'-o',str(executable)],check=True,capture_output=True,text=True)
        completed=subprocess.run([str(executable),str(library),str(root)],check=True,capture_output=True,text=True)
        for job,(_,w,h,pixels) in zip(jobs,cases):
            actual=list(struct.iter_unpack('<HHH',(root/job['output']).read_bytes()))
            expected=second_process(pixels,w,h)
            error=max(abs(a-b) for p,q in zip(actual,expected) for a,b in zip(p,q))
            assert error==0,(job['name'],error)
            rows.append({'case':job['name'],'pixels':w*h,'max_code_error':error})
    report={'library_sha256':digest,'scope':'secondProcess only, synthetic Y/Cb/Cr; not full RAW demosaic',
            'jobs':len(rows),'pixels':sum(r['pixels'] for r in rows),'max_code_error':max(r['max_code_error'] for r in rows),
            'gpu_result':completed.stdout.strip(),'cases':rows,'passed':True}
    args.report.write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps({k:v for k,v in report.items() if k!='cases'},indent=2))


if __name__=='__main__':main()
