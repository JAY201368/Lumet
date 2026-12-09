"""Original preProcess GPU vs independent directional interpolation reference."""
import argparse
import hashlib
import json
from pathlib import Path
import random
import struct
import subprocess
import tempfile
from reference_demosaic import pre_process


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
        fields={'random':[rng.randrange(65536) for _ in range(w*h)],
                'black':[0]*(w*h),'constant':[2048]*(w*h),
                'horizontal':[65535*(x%2) for y in range(h) for x in range(w)],
                'vertical':[65535*(y%2) for y in range(h) for x in range(w)],
                'checker':[65535*((x+y)%2) for y in range(h) for x in range(w)]}
        for name,values in fields.items():
            for color in range(4):cases.append((f'{name}-{w}x{h}-c{color}',w,h,color,values))
    for position in (0,8,40,80):
        values=[0]*81;values[position]=65535
        cases.append((f'impulse-{position}',9,9,0,values))
    rows=[];jobs=[]
    with tempfile.TemporaryDirectory(prefix='zf2lumix-preprocess-') as directory:
        root=Path(directory)
        for i,(name,w,h,color,values) in enumerate(cases):
            prefix=str(i)
            (root/(prefix+'in')).write_bytes(struct.pack('<'+'H'*len(values),*values))
            (root/(prefix+'params')).write_bytes(struct.pack('<3fI',0,0,0,color))
            (root/(prefix+'size')).write_bytes(struct.pack('<II',w,h))
            jobs.append(dict(name=name,kernel='preProcess',buffers=[prefix+'in','',prefix+'params',prefix+'size'],
                             output=prefix+'out',outputBytes=w*h*14,pixels=w*h,gridWidth=w,gridHeight=h))
        (root/'jobs.json').write_text(json.dumps(jobs));exe=root/'oracle'
        subprocess.run(['swiftc',str(here/'metal_oracle.swift'),'-o',str(exe)],check=True,capture_output=True,text=True)
        result=subprocess.run([str(exe),str(library),str(root)],check=True,capture_output=True,text=True)
        for job,(_,w,h,color,values) in zip(jobs,cases):
            actual=list(struct.iter_unpack('<7H',(root/job['output']).read_bytes()))
            wanted=pre_process(values,w,h,color)
            error=max(abs(a-b) for row,ref in zip(actual,wanted) for a,b in zip(row,ref))
            assert error==0,(job['name'],error,next((i,a,b) for i,(a,b) in enumerate(zip(actual,wanted)) if a!=b))
            rows.append(dict(case=job['name'],pixels=w*h,max_code_error=error))
    report=dict(library_sha256=digest,scope='preProcess only; synthetic log Bayer; no firstProcess/full RAW',
                jobs=len(rows),pixels=sum(r['pixels'] for r in rows),max_code_error=0,gpu_result=result.stdout.strip(),cases=rows,passed=True)
    args.report.write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps({k:v for k,v in report.items() if k!='cases'},indent=2))


if __name__=='__main__':main()
