"""Original four-kernel Bayer chain vs recovered CPU stages on synthetic RAW levels."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import random
import struct
import subprocess
import tempfile
from reference_frontend import f32, subtract_decode_black, front_end_params,pack_params,front_end
from reference_demosaic import pre_process,first_process,second_process


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--bundle',type=Path,default=Path('/Applications/LUMIX Lab.app/Wrapper/LUMIXLab.app'))
    p.add_argument('--report',type=Path,required=True)
    args=p.parse_args();here=Path(__file__).parent
    lib=args.bundle/'Frameworks/TECHOR_FilterKit.framework/default.metallib'
    digest=hashlib.sha256(lib.read_bytes()).hexdigest()
    if digest!=json.loads((here/'metal-ir-inventory.json').read_text())['library_sha256']:raise ValueError('Library changed')
    rng=random.Random(20261031);jobs=[];cases=[];rows=[]
    inv=(819.,f32(math.log(819)),f32((f32(math.log(17199))-f32(math.log(819)))/4095),0)
    with tempfile.TemporaryDirectory(prefix='zf2lumix-bayer-chain-') as d:
        root=Path(d)
        for w,h in ((9,7),(16,16)):
            fields={'random':[rng.randrange(16384) for _ in range(w*h)],
                    'black':[512]*(w*h),'ramp':[512+int(15000*x/max(1,w-1)) for y in range(h) for x in range(w)]}
            for name,values in fields.items():
                for clip in (0,1):
                    prefix=str(len(cases));decoded=subtract_decode_black(values,512)
                    params=front_end_params(588/256,353/256,(0,0,0),(16383,16383,16383),clip)
                    (root/(prefix+'raw')).write_bytes(struct.pack('<'+'H'*len(decoded),*decoded))
                    (root/(prefix+'frontparams')).write_bytes(pack_params(params))
                    (root/(prefix+'invparams')).write_bytes(struct.pack('<3fI',*inv))
                    (root/(prefix+'size')).write_bytes(struct.pack('<II',w,h))
                    previous=prefix+'raw'
                    for kernel,stride in (('frontEnd',2),('preProcess',14),('firstProcess',6),('secondProcess',6)):
                        output=prefix+kernel
                        job=dict(name=f'{prefix}-{kernel}',kernel=kernel,
                                 buffers=[previous,'',prefix+('frontparams' if kernel=='frontEnd' else 'invparams'),prefix+'size'],
                                 output=output,outputBytes=w*h*stride,pixels=w*h)
                        if kernel!='frontEnd':job.update(gridWidth=w,gridHeight=h)
                        jobs.append(job);previous=output
                    front=front_end(decoded,w,params)
                    prepared=pre_process(front,w,h)
                    first=first_process(prepared,w,h,inv)
                    expected=second_process(first,w,h)
                    cases.append((f'{name}-{w}x{h}-clip{clip}',w*h,previous,expected))
        (root/'jobs.json').write_text(json.dumps(jobs));exe=root/'oracle'
        subprocess.run(['swiftc',str(here/'metal_oracle.swift'),'-o',str(exe)],check=True,capture_output=True,text=True)
        result=subprocess.run([str(exe),str(lib),str(root)],check=True,capture_output=True,text=True)
        for name,count,output,expected in cases:
            actual=list(struct.iter_unpack('<3H',(root/output).read_bytes()))
            assert len(actual)==count, 'Unexpected GPU output size'
            error=max(abs(a-b) for p,q in zip(actual,expected) for a,b in zip(p,q))
            assert error<=2,(name,error)
            rows.append(dict(case=name,pixels=count,max_code_error=error))
    report=dict(library_sha256=digest,tolerance_codes=2,scope='Synthetic black-subtracted Bayer -> frontEnd/preProcess/firstProcess/secondProcess BGR; not RAW file decode or full rendering',
                chains=len(cases),gpu_jobs=len(jobs),pixels=sum(r['pixels'] for r in rows),max_code_error=max(r['max_code_error'] for r in rows),cases=rows,passed=True,gpu_result=result.stdout.strip())
    args.report.write_text(json.dumps(report,indent=2)+'\n');print(json.dumps({k:v for k,v in report.items() if k!='cases'},indent=2))


if __name__=='__main__':main()
