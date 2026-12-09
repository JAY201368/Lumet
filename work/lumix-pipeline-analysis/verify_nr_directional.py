"""NR directional stages with explicit settings; independent same-input probes."""
import argparse,hashlib,itertools,json,struct,subprocess,tempfile
from pathlib import Path
import numpy as np


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--report',type=Path,required=True);args=p.parse_args()
    here=Path(__file__).parent;lib=Path('/Applications/LUMIX Lab.app/Wrapper/LUMIXLab.app/Frameworks/TECHOR_FilterKit.framework/default.metallib')
    digest=hashlib.sha256(lib.read_bytes()).hexdigest();rng=np.random.default_rng(20261101);jobs=[];cases=[]
    assert digest==json.loads((here/'metal-ir-inventory.json').read_text())['library_sha256']
    with tempfile.TemporaryDirectory(prefix='zf2lumix-nr-directional-') as d:
        root=Path(d)
        settings=list(itertools.product((10,200,2000,4096),(1,3,6),(1,2),(0,2)))
        settings += [(0,0,1,0)]
        for w,h in ((1,1),(2,3),(17,13)):
            for pattern in ('random','smooth','flat'):
                a=rng.integers(0,4096,(h,w,10),dtype=np.uint16)
                a[:,:,(4,5,8,9)]=rng.integers(-2048,2048,(h,w,4),dtype=np.int16).view(np.uint16)
                if pattern=='flat':a[:]=[1000,2000,3000,1900,100,200,1890,1910,110,210]
                if pattern=='smooth':
                    a[:]=[1000,2000,3000,1900,100,200,1890,1910,110,210]
                    a=(a.astype(np.int32)+rng.integers(-50,51,(h,w,10))).astype(np.uint16)
                source=f'in{w}{pattern}';a.astype('<u2').tofile(root/source)
                (root/f'size{w}').write_bytes(struct.pack('<2I',w,h))
                for threshold,size,step,retries in settings:
                    name=f'case{len(cases)}'
                    (root/(name+'params')).write_bytes(struct.pack('<f11i2f',4095,threshold,128,size,step,retries,threshold,128,1,size,step,retries,1.,1.))
                    for stage,original,recovered,channels in (('third','nrThirdProcess','recoveredNRThird',10),('fourth','nrFourthProcess','recoveredNRFourth',12)):
                        for independent in (False,True):
                            label=name+stage+str(independent)
                            jobs.append(dict(name=label,kernel=recovered if independent else original,buffers=[source,'',name+'params',f'size{w}'],output=label,outputBytes=w*h*channels*2,pixels=w*h,gridWidth=w,gridHeight=h))
                    cases.append((name,w*h,threshold,size,step,retries,pattern))
        (root/'jobs.json').write_text(json.dumps(jobs));exe=root/'oracle'
        subprocess.run(['swiftc',str(here/'metal_oracle.swift'),'-o',str(exe)],check=True,capture_output=True)
        run=subprocess.run([str(exe),str(lib),str(root),str(here/'reference_nr.metal')],capture_output=True,text=True)
        if run.returncode:raise RuntimeError(run.stderr)
        rows=[]
        for name,count,threshold,size,step,retries,pattern in cases:
            errors={}
            for stage,channels in (('third',10),('fourth',12)):
                a=np.fromfile(root/(name+stage+'False'),dtype='<u2').reshape(-1,channels).astype(np.int32)
                b=np.fromfile(root/(name+stage+'True'),dtype='<u2').reshape(-1,channels).astype(np.int32)
                for c in (4,5,8,9,*range(10,channels)):
                    a[:,c]=np.where(a[:,c]>=32768,a[:,c]-65536,a[:,c]);b[:,c]=np.where(b[:,c]>=32768,b[:,c]-65536,b[:,c])
                errors[stage]=int(np.abs(a-b).max())
                if errors[stage]:
                    pos=np.unravel_index(np.abs(a-b).argmax(),a.shape)
                    print(name,stage, 'field',pos,'original',int(a[pos]),'recovered',int(b[pos]))

            rows.append(dict(case=name,pixels=count,threshold=threshold,size=size,step=step,retries=retries,pattern=pattern,errors=errors))
    report=dict(scope=__doc__,library_sha256=digest,jobs=len(jobs),cases=rows,max_error=max(max(r['errors'].values()) for r in rows),tolerance=0)
    report['passed']=report['max_error']==0
    args.report.write_text(json.dumps(report,indent=2)+'\n');print(json.dumps({k:v for k,v in report.items() if k!='cases'}))
    if not report['passed']:raise SystemExit(1)


if __name__=='__main__':main()
