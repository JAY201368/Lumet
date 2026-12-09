"""Original vs independent GPU Bayer chain, synthetic and real RW2 input patches."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import random
import struct
import subprocess
import tempfile
from reference_frontend import f32,front_end_params,pack_params


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--report',type=Path,required=True)
    p.add_argument('--samples',type=Path,default=Path('Samples/rw2'))
    p.add_argument('--bundle',type=Path,default=Path('/Applications/LUMIX Lab.app/Wrapper/LUMIXLab.app'))
    args=p.parse_args();here=Path(__file__).parent
    library=args.bundle/'Frameworks/TECHOR_FilterKit.framework/default.metallib'
    digest=hashlib.sha256(library.read_bytes()).hexdigest()
    assert digest==json.loads((here/'metal-ir-inventory.json').read_text())['library_sha256']
    rng=random.Random(20261031);inputs=[];files=[]
    for w,h in ((1,1),(1,9),(9,1),(2,2),(8,8),(17,19)):
        for color in range(4):
            for kind in ('random','black','white','edge'):
                values=[rng.randrange(4096) if kind=='random' else 0 if kind=='black' else 4095 if kind=='white' else (4095 if i%2 else 0) for i in range(w*h)]
                inputs.append((f'{kind}-{w}x{h}-{color}',w,h,values,color,None))
    import rawpy
    from inspect_raw_metadata import inspect
    from reference_raw_state import s5m2_wb_outputs
    for path in sorted(args.samples.rglob('*.rw2')):
        metadata=inspect(path);tags=metadata['root_ifd']
        def tag(n):return next(v['value'] for k,v in tags.items() if k.startswith(f'0x{n:04x}') and v is not None)
        black=tag(29);maxima=tuple(tag(i) for i in (14,15,16))
        wr,wb,_,_=s5m2_wb_outputs(100,0,tuple(tag(i) for i in (36,37,38)),tuple(tag(i) for i in (24,25,26)))
        with rawpy.imread(str(path)) as raw:
            assert bytes(raw.color_desc[i] for i in raw.raw_pattern.flatten())==b'RGGB'
            height,width=raw.raw_image.shape;w=h=32
            for left,top in ((0,0),((width//2-16)&~1,(height//2-16)&~1),(width-32,height-32)):
                values=[max(0,int(v)-black) for v in raw.raw_image[top:top+h,left:left+w].flatten()]
                for clip in (0,1):inputs.append((f'{path.parent.name}-{path.stem}-{left}-{top}-{clip}',w,h,values,0,front_end_params(wr,wb,(0,0,0),maxima,clip)))
        files.append(dict(path=str(path),sha256=metadata['sha256']))
    rows=[];jobs=[];cases=[]
    with tempfile.TemporaryDirectory(prefix='zf2lumix-independent-bayer-') as directory:
        root=Path(directory)
        source=root/'reference.metal'
        source.write_text((here/'reference_frontend.metal').read_text()+'\n'+(here/'reference_demosaic.metal').read_text())
        for i,(name,w,h,values,color,front) in enumerate(inputs):
            prefix=str(i)
            (root/(prefix+'in')).write_bytes(struct.pack('<'+'H'*len(values),*values))
            (root/(prefix+'size')).write_bytes(struct.pack('<2I',w,h))
            inv=(819.,f32(math.log(819)),f32((f32(math.log(17199))-f32(math.log(819)))/4095),color)
            (root/(prefix+'params')).write_bytes(struct.pack('<3fI',*inv))
            if front:(root/(prefix+'front')).write_bytes(pack_params(front))
            stages=([('frontEnd','FrontEnd',2)] if front else [])+[('preProcess','PreProcess',14),('firstProcess','FirstProcess',6),('secondProcess','SecondProcess',6)]
            for independent in (False,True):
                previous=prefix+'in'
                for original,recovered,stride in stages:
                    kernel='recovered'+recovered if independent else original
                    out=prefix+kernel
                    job=dict(name=out,kernel=kernel,buffers=[previous,'',prefix+('front' if original=='frontEnd' else 'params'),prefix+'size'],output=out,outputBytes=w*h*stride,pixels=w*h)
                    if original!='frontEnd':job.update(gridWidth=w,gridHeight=h)
                    jobs.append(job);previous=out
            for original,recovered,stride in stages:
                cases.append((name,original,prefix+original,prefix+'recovered'+recovered,'<Hhh' if original=='firstProcess' else '<'+'H'*(stride//2),w*h))
        (root/'jobs.json').write_text(json.dumps(jobs));exe=root/'oracle'
        subprocess.run(['swiftc',str(here/'metal_oracle.swift'),'-o',str(exe)],check=True,capture_output=True,text=True)
        result=subprocess.run([str(exe),str(library),str(root),str(source)],capture_output=True,text=True)
        if result.returncode:raise RuntimeError(result.stderr)
        for name,stage,original,recovered,layout,n in cases:
            a=list(struct.iter_unpack(layout,(root/original).read_bytes()));b=list(struct.iter_unpack(layout,(root/recovered).read_bytes()))
            assert len(a)==len(b)==n
            error=max(abs(x-y) for p,q in zip(a,b) for x,y in zip(p,q))
            rows.append(dict(case=name,stage=stage,pixels=n,max_code_error=error))
    for entry in files:assert hashlib.sha256(Path(entry['path']).read_bytes()).hexdigest()==entry['sha256']
    # Exact integer stages are required when earlier stages are exact. The
    # inverse exponential and final BGR chain allow one code, fixed beforehand.
    passed=all(r['max_code_error']<=(1 if r['stage'] in ('firstProcess','secondProcess') else 0) for r in rows)
    report=dict(scope=__doc__,library_sha256=digest,chains=len(inputs),gpu_jobs=len(jobs),comparisons=len(rows),pixels=sum(r['pixels'] for r in rows),max_code_error=max(r['max_code_error'] for r in rows),passed=passed,files=files,originals_unchanged=True,cases=rows,gpu_result=result.stdout.strip())
    args.report.write_text(json.dumps(report,indent=2)+'\n');print(json.dumps({k:v for k,v in report.items() if k not in ('cases','files')},indent=2))
    if not passed:
        print([r for r in rows if r['max_code_error']>1][:8]);raise SystemExit(1)


if __name__=='__main__':main()
