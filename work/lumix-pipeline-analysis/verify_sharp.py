"""Verify sharpening prepass and optional full chain against original Metal kernels."""
import argparse
import hashlib
import json
from pathlib import Path
import random
import struct
import subprocess
import tempfile
from reference_sharp import sharp_preprocess,sharp_process


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--bundle',type=Path,default=Path('/Applications/LUMIX Lab.app/Wrapper/LUMIXLab.app'))
    parser.add_argument('--independent-metal',action='store_true')
    parser.add_argument('--full',action='store_true')
    parser.add_argument('--report',type=Path,required=True)
    args=parser.parse_args();here=Path(__file__).parent
    library=args.bundle/'Frameworks/TECHOR_FilterKit.framework/default.metallib'
    digest=hashlib.sha256(library.read_bytes()).hexdigest()
    assert digest==json.loads((here/'metal-ir-inventory.json').read_text())['library_sha256']
    rng=random.Random(20261031);jobs=[];cases=[];rows=[]
    with tempfile.TemporaryDirectory(prefix='zf2lumix-sharp-') as directory:
        root=Path(directory)
        (root/'params').write_bytes(struct.pack('<2f',4095,1))
        for w,h in ((1,1),(1,9),(9,1),(2,2),(3,3),(7,9),(16,16)):
            fields={'random12':[tuple(rng.randrange(4096) for _ in range(3)) for _ in range(w*h)],
                    'random16':[tuple(rng.randrange(65536) for _ in range(3)) for _ in range(w*h)],
                    'black':[(0,0,0)]*(w*h),'white':[(65535,65535,65535)]*(w*h),
                    'ramp':[(x*17,y*19,(x+y)*23) for y in range(h) for x in range(w)],
                    'edge':[(0,65535,4095) if x%2 else (65535,0,0) for y in range(h) for x in range(w)],
                    'impulse':[(65535,4095,1) if i==w*h//2 else (0,0,0) for i in range(w*h)]}
            for field,pixels in fields.items():
                name=f'{field}-{w}x{h}'
                (root/(name+'in')).write_bytes(b''.join(struct.pack('<3H',*v) for v in pixels))
                (root/(name+'size')).write_bytes(struct.pack('<2I',w,h))
                jobs.append(dict(name=name,kernel='sharpPreProcess',buffers=[name+'in','','params',name+'size'],output=name,outputBytes=w*h*12,pixels=w*h,gridWidth=w,gridHeight=h))
                prepared=sharp_preprocess(pixels,w,h)
                cases.append((name,prepared,'<3H3h'))
                if args.full:
                    # Continuous GPU chain and separately synthesized residual inputs.
                    synthetic=[tuple(p)+tuple(rng.randrange(-32768,32768) for _ in range(3)) for p in pixels]
                    (root/(name+'synthetic')).write_bytes(b''.join(struct.pack('<3H3h',*v) for v in synthetic))
                    for mode,source,values in (('chain',name,prepared),('residual',name+'synthetic',synthetic)):
                        for maximum in (1023,4095,65535):
                            for factor in (-4,-1,0,.1,.5,1,2,4):
                                out=f'{name}-{mode}-{maximum}-{factor}'
                                (root/(out+'params')).write_bytes(struct.pack('<2f',maximum,factor))
                                jobs.append(dict(name=out,kernel='sharpProcess',buffers=[source,'',out+'params',name+'size'],output=out,outputBytes=w*h*6,pixels=w*h,gridWidth=w,gridHeight=h))
                                cases.append((out,sharp_process(values,w,h,pixel_max=maximum,factor=factor),'<3H'))
        if args.independent_metal:
            outputs={job['output'] for job in jobs}
            for job in list(jobs):
                copy=dict(job,name='independent-'+job['name'],output='independent-'+job['output'],kernel='recoveredSharpPre' if job['kernel']=='sharpPreProcess' else 'recoveredSharp')
                copy['buffers']=['independent-'+b if b in outputs else b for b in job['buffers']]
                jobs.append(copy)
        (root/'jobs.json').write_text(json.dumps(jobs))
        exe=root/'oracle'
        subprocess.run(['swiftc',str(here/'metal_oracle.swift'),'-o',str(exe)],check=True,capture_output=True,text=True)
        command=[str(exe),str(library),str(root)]
        if args.independent_metal:command.append(str(here/'reference_sharp.metal'))
        result=subprocess.run(command,check=True,capture_output=True,text=True)
        for name,expected,layout in cases:
            actual=list(struct.iter_unpack(layout,(root/name).read_bytes()))
            assert len(actual)==len(expected)
            error=max(abs(a-b) for p,q in zip(actual,expected) for a,b in zip(p,q))
            row=dict(case=name,pixels=len(expected),max_code_error=error)
            if args.independent_metal:
                recovered=list(struct.iter_unpack(layout,(root/('independent-'+name)).read_bytes()))
                assert len(recovered)==len(actual)
                row['independent_metal_error']=max(abs(a-b) for p,q in zip(actual,recovered) for a,b in zip(p,q))
            rows.append(row)
    report=dict(full_sharp=args.full,scope=__doc__,library_sha256=digest,jobs=len(rows),pixels=sum(r['pixels'] for r in rows),max_code_error=max(r['max_code_error'] for r in rows),passed=all(r['max_code_error']==0 and r.get('independent_metal_error',0)==0 for r in rows),cases=rows,gpu_result=result.stdout.strip())
    if args.independent_metal:report['independent_metal_max_error']=max(r['independent_metal_error'] for r in rows)
    args.report.write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps({k:v for k,v in report.items() if k!='cases'},indent=2))
    if not report['passed']:raise SystemExit(1)


if __name__=='__main__':main()
