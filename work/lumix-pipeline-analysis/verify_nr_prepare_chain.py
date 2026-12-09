"""Continuous NR preparation/low-pass/highlight comparison, explicit settings."""
import argparse,hashlib,itertools,json,struct,subprocess,tempfile
from pathlib import Path
import numpy as np


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--report',type=Path,required=True);args=p.parse_args()
    here=Path(__file__).parent;lib=Path('/Applications/LUMIX Lab.app/Wrapper/LUMIXLab.app/Frameworks/TECHOR_FilterKit.framework/default.metallib')
    digest=hashlib.sha256(lib.read_bytes()).hexdigest()
    assert digest==json.loads((here/'metal-ir-inventory.json').read_text())['library_sha256']
    rng=np.random.default_rng(20261101);jobs=[];cases=[]
    with tempfile.TemporaryDirectory(prefix='zf2lumix-nr-chain-') as d:
        root=Path(d)
        (root/'unused').write_bytes(struct.pack('<f',4095))
        for side in (1,3,5):
            weights=np.array([np.exp(-(x*x+y*y)/2) for y in range(-side//2+1,side//2+1) for x in range(-side//2+1,side//2+1)],dtype='<f4')
            weights.tofile(root/f'weights{side}')
        for w,h in ((1,1),(2,3),(17,13),(32,24)):
            for pattern in ('random','flat','ramp'):
                pixels=rng.integers(0,4096,(w*h,3),dtype=np.uint16)
                if pattern=='flat':pixels[:]=[700,1800,3900]
                if pattern=='ramp':pixels[:]=np.linspace(0,4095,w*h).astype(np.uint16)[:,None]
                source=f'input{w}{pattern}';pixels.astype('<u2').tofile(root/source)
                (root/f'size{w}').write_bytes(struct.pack('<2I',w,h))
                for side,chroma,rpf,over in itertools.product((1,3,5),(0,1),(0,3),(0,2,64)):
                    name=f'case{len(cases)}'
                    (root/(name+'first')).write_bytes(struct.pack('<5f2i',4095,.114,.587,.299,1.,rpf,500))
                    (root/(name+'second')).write_bytes(struct.pack('<f8i',4095,rpf,5,1,side,chroma,side,over,over))
                    for independent in (False,True):
                        label=name+str(independent);previous=source
                        for stage,original,recovered,channels in (('first','nrFirstProcess','recoveredNRFirst',7),('second','nrSecondProcess','recoveredNRSecond',11),('hlpf','nrSecondHLPFProcess','recoveredNRHLPF',10)):
                            buffers=[previous,'',name+stage if stage!='hlpf' else 'unused']
                            if stage=='second':buffers += [f'weights{side}']*2
                            buffers += [f'size{w}']
                            output=label+stage
                            jobs.append(dict(name=output,kernel=recovered if independent else original,buffers=buffers,output=output,outputBytes=w*h*channels*2,pixels=w*h,gridWidth=w,gridHeight=h));previous=output
                    cases.append((name,w*h,side,chroma,rpf,over,pattern))
        (root/'jobs.json').write_text(json.dumps(jobs));exe=root/'oracle'
        subprocess.run(['swiftc',str(here/'metal_oracle.swift'),'-o',str(exe)],check=True,capture_output=True)
        run=subprocess.run([str(exe),str(lib),str(root),str(here/'reference_nr.metal')],capture_output=True,text=True)
        if run.returncode:raise RuntimeError(run.stderr)
        rows=[]
        for name,count,side,chroma,rpf,over,pattern in cases:
            errors={}
            for stage,channels,signed in (('first',7,(4,5)),('second',11,(4,5,8,9)),('hlpf',10,(4,5,8,9))):
                a=np.fromfile(root/(name+'False'+stage),dtype='<u2').reshape(-1,channels).astype(np.int32)
                b=np.fromfile(root/(name+'True'+stage),dtype='<u2').reshape(-1,channels).astype(np.int32)
                for c in signed:
                    a[:,c]=np.where(a[:,c]>=32768,a[:,c]-65536,a[:,c]);b[:,c]=np.where(b[:,c]>=32768,b[:,c]-65536,b[:,c])
                errors[stage]=int(np.abs(a-b).max())
            rows.append(dict(case=name,pixels=count,side=side,chroma=chroma,rpf=rpf,over=over,pattern=pattern,errors=errors))
    report=dict(scope=__doc__,library_sha256=digest,jobs=len(jobs),chains=len(rows),pixels=sum(r['pixels'] for r in rows),max_error=max(max(r['errors'].values()) for r in rows),cases=rows,tolerance=1)
    report['passed']=report['max_error']<=1
    args.report.write_text(json.dumps(report,indent=2)+'\n');print(json.dumps({k:v for k,v in report.items() if k!='cases'}))
    if not report['passed']:raise SystemExit(1)


if __name__=='__main__':main()
