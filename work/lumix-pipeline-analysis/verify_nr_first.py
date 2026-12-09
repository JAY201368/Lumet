"""NR first-stage GPU comparison with explicit parameters, not full denoising."""
import argparse,hashlib,itertools,json,struct,subprocess,tempfile
from pathlib import Path
import numpy as np


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--report',type=Path,required=True);args=p.parse_args()
    here=Path(__file__).parent
    lib=Path('/Applications/LUMIX Lab.app/Wrapper/LUMIXLab.app/Frameworks/TECHOR_FilterKit.framework/default.metallib')
    digest=hashlib.sha256(lib.read_bytes()).hexdigest()
    assert digest==json.loads((here/'metal-ir-inventory.json').read_text())['library_sha256']
    rng=np.random.default_rng(20261101);jobs=[];cases=[]
    with tempfile.TemporaryDirectory(prefix='zf2lumix-nr-first-') as d:
        root=Path(d)
        for w,h in ((1,1),(2,3),(17,13),(64,48)):
            pixels=rng.integers(0,4096,(w*h,3),dtype=np.uint16)
            pixels[0]=0
            if w*h>1:pixels[1]=4095
            pixels.astype('<u2').tofile(root/f'input{w}')
            (root/f'size{w}').write_bytes(struct.pack('<2I',w,h))
            for gains,gamma,radius,limit in itertools.product(((.114,.587,.299),(.25,.5,.25)),(.5,1.,2.),(0,3),(0,500)):
                name=f'case{len(cases)}'
                (root/(name+'params')).write_bytes(struct.pack('<5f2i',4095,*gains,gamma,radius,limit))
                for independent in (False,True):
                    label=name+str(independent)
                    jobs.append(dict(name=label,kernel='recoveredNRFirst' if independent else 'nrFirstProcess',buffers=[f'input{w}','',name+'params',f'size{w}'],output=label,outputBytes=w*h*14,pixels=w*h,gridWidth=w,gridHeight=h))
                cases.append((name,w*h,gains,gamma,radius,limit))
        (root/'jobs.json').write_text(json.dumps(jobs));exe=root/'oracle'
        subprocess.run(['swiftc',str(here/'metal_oracle.swift'),'-o',str(exe)],check=True,capture_output=True)
        subprocess.run([str(exe),str(lib),str(root),str(here/'reference_nr.metal')],check=True,capture_output=True)
        rows=[]
        for name,count,gains,gamma,radius,limit in cases:
            a=np.fromfile(root/(name+'False'),dtype='<u2').reshape(-1,7).astype(np.int32)
            b=np.fromfile(root/(name+'True'),dtype='<u2').reshape(-1,7).astype(np.int32)
            # Chroma fields are signed, other fields preserve unsigned storage.
            a[:,4:6]=np.where(a[:,4:6]>=32768,a[:,4:6]-65536,a[:,4:6])
            b[:,4:6]=np.where(b[:,4:6]>=32768,b[:,4:6]-65536,b[:,4:6])
            rows.append(dict(case=name,pixels=count,gains=gains,gamma=gamma,radius=radius,limit=limit,max_error=int(np.abs(a-b).max())))
    report=dict(scope=__doc__,library_sha256=digest,jobs=len(jobs),pixels=sum(r['pixels'] for r in rows),max_error=max(r['max_error'] for r in rows),cases=rows,tolerance=1)
    report['passed']=report['max_error']<=1
    args.report.write_text(json.dumps(report,indent=2)+'\n');print(json.dumps({k:v for k,v in report.items() if k!='cases'}))
    if not report['passed']:raise SystemExit(1)


if __name__=='__main__':main()
