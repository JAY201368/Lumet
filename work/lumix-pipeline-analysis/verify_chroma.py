"""Original chroma kernels vs independent CPU or Metal, explicit params."""
import argparse
import hashlib
import json
from pathlib import Path
import random
import struct
import subprocess
import tempfile
from reference_chroma import blur,chroma_finish,host_blur_params


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--bundle',type=Path,default=Path('/Applications/LUMIX Lab.app/Wrapper/LUMIXLab.app'))
    p.add_argument('--report',type=Path,required=True)
    p.add_argument('--host-params',action='store_true')
    p.add_argument('--independent-metal',action='store_true')
    args=p.parse_args();here=Path(__file__).parent
    library=args.bundle/'Frameworks/TECHOR_FilterKit.framework/default.metallib'
    digest=hashlib.sha256(library.read_bytes()).hexdigest()
    assert digest==json.loads((here/'metal-ir-inventory.json').read_text())['library_sha256']
    rng=random.Random(20261031);jobs=[];cases=[];rows=[]
    with tempfile.TemporaryDirectory(prefix='zf2lumix-chroma-') as d:
        root=Path(d)
        def write(name,data):(root/name).write_bytes(data);return name
        for w,h in ((1,1),(1,9),(9,1),(2,2),(7,9),(16,16)):
            fields={'random':[tuple(rng.randrange(65536) for _ in range(3)) for _ in range(w*h)],
                    'flat':[(32768,2048,32768)]*(w*h),
                    'smooth':[(32768+2*(x+y),1000+x*10,32768-2*x) for y in range(h) for x in range(w)],
                    'edge':[(32768+(255 if x%2 else 0),4095,32768) for y in range(h) for x in range(w)]}
            for field,pixels in fields.items():
                configs=[(.25,.5,.25,g,s,r,2*r+1) for r,g,s in ((1,0,0),(1,1,0),(1,0,256),(2,1,128),(4,1,256))]
                if args.host_params:
                    configs=[host_blur_params(sigma,g,s,r) for sigma in (.25,.7,1.3,2.) for r,g,s in ((1,1,0),(1,1,256),(2,1,128),(4,0,256),(5,0,192))]
                for config_index,params in enumerate(configs):
                    _,_,_,green,strength,radius,_=params
                    name=str(len(cases));size=write(name+'size',struct.pack('<II',w,h))
                    source=write(name+'in',b''.join(struct.pack('<3H',*v) for v in pixels))
                    param=write(name+'params',struct.pack('<3f4i',*params))
                    horizontal=blur(pixels,w,h,params)
                    vertical=blur(horizontal,w,h,params,vertical=True)
                    for kernel,inp,expected in (('yccBlurHProcess',source,horizontal),('yccBlurVProcess',name+'yccBlurHProcess',vertical)):
                        out=name+kernel;jobs.append(dict(name=out,kernel=kernel,buffers=[inp,'',param,size],output=out,outputBytes=w*h*6,pixels=w*h,gridWidth=w,gridHeight=h))
                        cases.append((f'{field}-{w}x{h}-config{config_index}-r{radius}-g{green}-s{strength}-{kernel}',out,expected))
                    if strength:
                        for step in ((params[6],) if args.host_params else (1,2,4)):
                            out=name+f'cnr{step}';cnrparam=write(out+'params',struct.pack('<3f4i',*params[:6],step))
                            jobs.append(dict(name=out,kernel='yccCNRProcess',buffers=[name+'yccBlurVProcess',source,'',cnrparam,size],output=out,outputBufferIndex=2,outputBytes=w*h*6,pixels=w*h,gridWidth=w,gridHeight=h))
                            cases.append((f'{field}-{w}x{h}-config{config_index}-r{radius}-g{green}-s{strength}-step{step}-cnr',out,chroma_finish(vertical,pixels,w,h,strength=strength,step=step)))
        if args.independent_metal:
            names={j['output']:j['output']+'independent' for j in jobs}
            kernels={'yccBlurHProcess':'recoveredChromaH','yccBlurVProcess':'recoveredChromaV','yccCNRProcess':'recoveredChromaFinish'}
            jobs += [dict(j,kernel=kernels[j['kernel']],output=names[j['output']],
                          buffers=[names.get(b,b) for b in j['buffers']]) for j in list(jobs)]
        write('jobs.json',json.dumps(jobs).encode());exe=root/'oracle'
        subprocess.run(['swiftc',str(here/'metal_oracle.swift'),'-o',str(exe)],check=True,capture_output=True,text=True)
        result=subprocess.run([str(exe),str(library),str(root)]+([str(here/'reference_chroma.metal')] if args.independent_metal else []),check=True,capture_output=True,text=True)
        for name,out,expected in cases:
            actual=list(struct.iter_unpack('<3H',(root/out).read_bytes()))
            assert len(actual)==len(expected)
            if args.independent_metal:
                expected=list(struct.iter_unpack('<3H',(root/(out+'independent')).read_bytes()))
            error=max(abs(a-b) for p,q in zip(actual,expected) for a,b in zip(p,q))
            rows.append(dict(case=name,pixels=len(expected),max_code_error=error))
    report=dict(independent_metal=args.independent_metal,host_generated_params=args.host_params,scope=__doc__,library_sha256=digest,jobs=len(rows),pixels=sum(r['pixels'] for r in rows),max_code_error=max(r['max_code_error'] for r in rows),tolerance_codes=2 if args.host_params else 0,passed=all(r['max_code_error']<=(2 if args.host_params else 0) for r in rows),cases=rows,gpu_result=result.stdout.strip())
    args.report.write_text(json.dumps(report,indent=2)+'\n');print(json.dumps({k:v for k,v in report.items() if k!='cases'},indent=2))
    if not report['passed']:
        print([r for r in rows if r['max_code_error']][:3]);raise SystemExit(1)


if __name__=='__main__':main()
