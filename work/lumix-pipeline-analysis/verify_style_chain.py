"""Controlled cnv2 -> backend48 chain with explicit neutral settings.

Tests the 12-bit intermediate interface, not Lab host routing/defaults.
"""
import argparse
import hashlib
import itertools
import json
from pathlib import Path
import random
import struct
import subprocess
import tempfile
from reference_cnv2 import cnv2_neutral, pack_neutral_params
from reference_style import read_psl1, apply_dual


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--bundle',type=Path,default=Path('/Applications/LUMIX Lab.app/Wrapper/LUMIXLab.app'))
    p.add_argument('--independent-metal',action='store_true')
    p.add_argument('--report',type=Path,required=True)
    args=p.parse_args();here=Path(__file__).parent
    library=args.bundle/'Frameworks/TECHOR_FilterKit.framework/default.metallib'
    digest=hashlib.sha256(library.read_bytes()).hexdigest()
    assert digest==json.loads((here/'metal-ir-inventory.json').read_text())['library_sha256']
    rng=random.Random(20261101)
    samples=list(itertools.product((0,8192,16383),repeat=3))
    samples += [tuple(rng.randrange(16384) for _ in range(3)) for _ in range(229)]
    first=tuple(v for b in range(33) for g in range(33) for r in range(33) for v in ((r/32)**2,(g/32)**2,1-b/32))
    second=tuple(v for b in range(33) for g in range(33) for r in range(33) for v in (1.2*g/32-.1,b/32,.8*r/32+.1))
    params=dict(pixel_max=16383,brightness=1.,wb_r=1.,wb_b=1.)
    jobs=[];cases=[];rows=[]
    with tempfile.TemporaryDirectory(prefix='zf2lumix-style-chain-') as directory:
        root=Path(directory)
        def write(name,data):(root/name).write_bytes(data);return name
        def floats(name,values):return write(name,struct.pack('<'+'f'*len(values),*values))
        def cube(name,values):return floats(name,tuple(v for i in range(0,len(values),3) for v in (*values[i:i+3],0.)))
        write('input',b''.join(struct.pack('<3H',*v) for v in samples))
        write('size',struct.pack('<II',16,16));floats('curve',(0.,1.));cube('first',first);cube('second',second)
        write('params',pack_neutral_params(**params,style_enabled=True))
        for path in sorted((args.bundle/'photoStyleLUT/S5M2').glob('*.bin')):
            table=read_psl1(path)
            if table.kind!=0:continue
            correction=read_psl1(path.with_name(path.stem+'_high.bin')).values
            stem=path.stem
            floats(stem+'gamma',table.values);cube(stem+'cube',correction)
            jobs.append(dict(name=stem,kernel='cnv2Process',buffers=['input','','params','size',stem+'gamma',stem+'cube','curve'],output=stem+'12bit',outputBytes=1536,pixels=256,gridWidth=16,gridHeight=16))
            intermediate=[cnv2_neutral(v,**params,gamma=table.values,correction=correction) for v in samples]
            for a,b in itertools.product((0.,.37,1.),repeat=2):
                name=f'{stem}-{a}-{b}';packed=bytearray(400)
                for offset,value in ((0,4095),(4,65535),(24,1),(28,.5),(32,1),(48,1),(352,a),(356,b)):
                    struct.pack_into('<f',packed,offset,value)
                struct.pack_into('<I',packed,360,33)
                write(name+'params',packed)
                jobs.append(dict(name=name,kernel='backendProcess48',buffers=[stem+'12bit','',name+'params','size','first','curve','curve','curve','curve','second'],output=name+'out',outputBytes=1536,pixels=256,gridWidth=16,gridHeight=16))
                cases.append((name,stem,intermediate,a,b))
        original_jobs=list(jobs)
        if args.independent_metal:
            outputs={j['output'] for j in original_jobs}
            for job in original_jobs:
                copy=dict(job,name='independent-'+job['name'],kernel='recoveredCnv2Neutral' if job['kernel']=='cnv2Process' else 'recoveredDualNeutral',output='independent-'+job['output'])
                copy['buffers']=['independent-'+b if b in outputs else b for b in job['buffers']]
                jobs.append(copy)
        write('jobs.json',json.dumps(jobs).encode());exe=root/'oracle'
        subprocess.run(['swiftc',str(here/'metal_oracle.swift'),'-o',str(exe)],check=True,capture_output=True,text=True)
        command=[str(exe),str(library),str(root)]
        if args.independent_metal:command.append(str(here/'reference_color.metal'))
        result=subprocess.run(command,check=True,capture_output=True,text=True)
        for name,stem,intermediate,a,b in cases:
            original=list(struct.iter_unpack('<3H',(root/(stem+'12bit')).read_bytes()))
            actual=list(struct.iter_unpack('<3H',(root/(name+'out')).read_bytes()))
            assert len(actual)==len(original)==len(intermediate)==256
            def finish(pixels):
                return [tuple(int(v*65535) for v in reversed(apply_dual(tuple(v/4095 for v in reversed(p)),first,a,second,b))) for p in pixels]
            def error(x,y):return max(abs(u-v) for p,q in zip(x,y) for u,v in zip(p,q))
            stage_error=error(original,intermediate)
            same_error=error(actual,finish(original))
            chain_error=error(actual,finish(intermediate))
            row=dict(case=name,pixels=256,intermediate_max_error=stage_error,backend_same_input_error=same_error,chain_max_error=chain_error)
            if args.independent_metal:
                recovered=list(struct.iter_unpack('<3H',(root/('independent-'+name+'out')).read_bytes()))
                recovered_style=list(struct.iter_unpack('<3H',(root/('independent-'+stem+'12bit')).read_bytes()))
                row.update(independent_metal_style_error=error(original,recovered_style),independent_metal_chain_error=error(actual,recovered))
            rows.append(row)
    # One 12-bit code can expand by ~16 on 16-bit output; do not mask this
    # by inflating a final tolerance. Record chained and isolated results.
    report=dict(scope=__doc__,library_sha256=digest,chains=len(rows),gpu_jobs=len(jobs),pixels=len(rows)*256,
                max_intermediate_error=max(r['intermediate_max_error'] for r in rows),
                max_backend_same_input_error=max(r['backend_same_input_error'] for r in rows),
                max_chain_error=max(r['chain_max_error'] for r in rows),tolerance_codes=3,
                passed=all(r['chain_max_error']<=3 and r.get('independent_metal_chain_error',0)<=3 for r in rows),cases=rows,gpu_result=result.stdout.strip())
    if args.independent_metal:
        report['independent_metal_max_error']=max(r['independent_metal_chain_error'] for r in rows)
    args.report.write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps({k:v for k,v in report.items() if k!='cases'},indent=2))
    if not report['passed']:raise SystemExit(1)


if __name__=='__main__':main()
