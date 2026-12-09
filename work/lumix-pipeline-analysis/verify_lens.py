"""Compare independently expressed distortion resampling to installed GPU kernel."""
import argparse, hashlib, json, struct, subprocess, tempfile
from pathlib import Path
import numpy as np
from reference_lens import distortion_rate, pack_lens


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--report',type=Path,required=True)
    p.add_argument('--aberration',action='store_true')
    args=p.parse_args();here=Path(__file__).parent
    library=Path('/Applications/LUMIX Lab.app/Wrapper/LUMIXLab.app/Frameworks/TECHOR_FilterKit.framework/default.metallib')
    digest=hashlib.sha256(library.read_bytes()).hexdigest()
    assert digest==json.loads((here/'metal-ir-inventory.json').read_text())['library_sha256']
    rng=np.random.default_rng(20261101);jobs=[];cases=[]
    with tempfile.TemporaryDirectory(prefix='zf2lumix-lens-') as d:
        root=Path(d)
        for w,h in ((1,1),(2,3),(17,13),(64,48),(151,99)):
            np.asarray([w,h],dtype='<u4').tofile(root/f'size{w}')
            for pattern in ('random','gradient','constant'):
                a=rng.integers(0,4096,(h,w,3),dtype=np.uint16) if pattern=='random' else np.full((h,w,3),2048,dtype=np.uint16)
                if pattern=='gradient':a[:]=np.linspace(0,4095,w).astype(np.uint16)[None,:,None]
                a.astype('<u2').tofile(root/f'in{w}{pattern}')
                for ci,coeff in enumerate(((0,0,0,0),(-1354,-1547,287,-87),(-500,-100,0,0),(0,200,0,0))):
                    name=f'{w}-{pattern}-{ci}'
                    np.asarray(distortion_rate(coeff),dtype='<f4').tofile(root/(name+'rates'))
                    param=bytearray(pack_lens(w,h))
                    if args.aberration:
                        struct.pack_into('<i',param,44,ci%2)
                        # Independent synthetic red/blue displacement curves.
                        np.linspace(0.,ci*.0003,1024,dtype='<f4').tofile(root/(name+'red'))
                        np.linspace(0.,-ci*.0002,1024,dtype='<f4').tofile(root/(name+'blue'))
                    (root/(name+'params')).write_bytes(param)
                    for independent in (False,True):
                        label=name+str(independent)
                        jobs.append(dict(name=label,kernel=(('recoveredLensA' if independent else 'lensAProcess') if args.aberration else ('recoveredLensD' if independent else 'lensDProcess')),buffers=[f'in{w}{pattern}','',name+'params',f'size{w}']+([name+'red',name+'blue'] if args.aberration else [name+'rates']),output=label,outputBytes=w*h*6,pixels=w*h,gridWidth=w,gridHeight=h))
                    cases.append((name,w*h))
        (root/'jobs.json').write_text(json.dumps(jobs));exe=root/'oracle'
        subprocess.run(['swiftc',str(here/'metal_oracle.swift'),'-o',str(exe)],check=True,capture_output=True)
        run=subprocess.run([str(exe),str(library),str(root),str(here/'reference_lens.metal')],check=True,capture_output=True,text=True)
        rows=[]
        for name,count in cases:
            a=np.fromfile(root/(name+'False'),dtype='<u2').astype(np.int32)
            b=np.fromfile(root/(name+'True'),dtype='<u2').astype(np.int32)
            rows.append(dict(case=name,pixels=count,max_error=int(np.abs(a-b).max())))
    report=dict(aberration=args.aberration,scope=__doc__,library_sha256=digest,jobs=len(jobs),pixels=sum(r['pixels'] for r in rows),max_error=max(r['max_error'] for r in rows),tolerance=1,cases=rows)
    report['passed']=report['max_error']<=1
    args.report.write_text(json.dumps(report,indent=2)+'\n');print(json.dumps({k:v for k,v in report.items() if k!='cases'}))
    if not report['passed']:raise SystemExit(1)


if __name__=='__main__':main()
