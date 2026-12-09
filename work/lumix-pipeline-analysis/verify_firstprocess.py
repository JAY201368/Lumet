"""Original firstProcess vs independent adaptive reconstruction reference."""
import argparse
import hashlib
import json
from pathlib import Path
import random
import struct
import subprocess
import tempfile
from reference_demosaic import pre_process, first_process
from reference_frontend import f32
import math


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--bundle',type=Path,default=Path('/Applications/LUMIX Lab.app/Wrapper/LUMIXLab.app'))
    p.add_argument('--report',type=Path,required=True)
    args=p.parse_args();here=Path(__file__).parent
    library=args.bundle/'Frameworks/TECHOR_FilterKit.framework/default.metallib'
    digest=hashlib.sha256(library.read_bytes()).hexdigest()
    if digest!=json.loads((here/'metal-ir-inventory.json').read_text())['library_sha256']:raise ValueError('Library changed')
    rng=random.Random(20261031);cases=[]
    for w,h in ((1,1),(1,9),(9,1),(2,2),(7,9),(16,16)):
        fields={'random':[rng.randrange(6000) for _ in range(w*h)],
                'black':[0]*(w*h),'constant':[2048]*(w*h),
                'horizontal':[5000*(x%2) for y in range(h) for x in range(w)],
                'vertical':[5000*(y%2) for y in range(h) for x in range(w)],
                'checker':[5000*((x+y)%2) for y in range(h) for x in range(w)]}
        for name,values in fields.items():
            for color in range(4):cases.append((f'{name}-{w}x{h}-c{color}',w,h,color,values))
    for position in (0,8,40,80):
        values=[0]*81;values[position]=5000
        cases.append((f'impulse-{position}',9,9,0,values))
    rows=[];jobs=[]
    with tempfile.TemporaryDirectory(prefix='zf2lumix-preprocess-') as directory:
        root=Path(directory)
        for i,(name,w,h,color,values) in enumerate(cases):
            prefix=str(i)
            intermediate=pre_process(values,w,h,color)
            (root/(prefix+'in')).write_bytes(b''.join(struct.pack('<7H',*v) for v in intermediate))
            (root/(prefix+'params')).write_bytes(struct.pack('<3fI',819,f32(math.log(819)),f32((f32(math.log(17199))-f32(math.log(819)))/4095),color))
            (root/(prefix+'size')).write_bytes(struct.pack('<II',w,h))
            jobs.append(dict(name=name,kernel='firstProcess',buffers=[prefix+'in','',prefix+'params',prefix+'size'],
                             output=prefix+'out',outputBytes=w*h*6,pixels=w*h,gridWidth=w,gridHeight=h))
        (root/'jobs.json').write_text(json.dumps(jobs));exe=root/'oracle'
        subprocess.run(['swiftc',str(here/'metal_oracle.swift'),'-o',str(exe)],check=True,capture_output=True,text=True)
        result=subprocess.run([str(exe),str(library),str(root)],check=True,capture_output=True,text=True)
        for job,(_,w,h,color,values) in zip(jobs,cases):
            actual=list(struct.iter_unpack('<Hhh',(root/job['output']).read_bytes()))
            wanted=first_process(pre_process(values,w,h,color),w,h,(819,f32(math.log(819)),f32((f32(math.log(17199))-f32(math.log(819)))/4095),color))
            assert len(actual)==w*h, 'Unexpected GPU output size'
            error=max(abs(a-b) for row,ref in zip(actual,wanted) for a,b in zip(row,ref))
            assert error<=2,(job['name'],error,next((i,a,b) for i,(a,b) in enumerate(zip(actual,wanted)) if a!=b))
            rows.append(dict(case=job['name'],pixels=w*h,max_code_error=error))
    report=dict(library_sha256=digest,tolerance_codes=2,scope='firstProcess only; CPU preProcess input and explicit inverse-log params; no full RAW',
                jobs=len(rows),pixels=sum(r['pixels'] for r in rows),max_code_error=max(r['max_code_error'] for r in rows),gpu_result=result.stdout.strip(),cases=rows,passed=True)
    args.report.write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps({k:v for k,v in report.items() if k!='cases'},indent=2))


if __name__=='__main__':main()
