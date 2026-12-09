"""Compare neutral cnv2Process, including all installed S5M2 style tables."""
import argparse
import hashlib
import json
from pathlib import Path
import random
import struct
import subprocess
import tempfile
from reference_cnv2 import cnv2_neutral, pack_neutral_params
from reference_style import read_psl1


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--bundle',type=Path,default=Path('/Applications/LUMIX Lab.app/Wrapper/LUMIXLab.app'))
    parser.add_argument('--report',type=Path,required=True)
    args=parser.parse_args();here=Path(__file__).parent
    library=args.bundle/'Frameworks/TECHOR_FilterKit.framework/default.metallib'
    digest=hashlib.sha256(library.read_bytes()).hexdigest()
    assert digest==json.loads((here/'metal-ir-inventory.json').read_text())['library_sha256']
    rng=random.Random(20261031)
    samples=[(0,0,0),(65535,65535,65535),(0,0,16383),(0,16383,0),(16383,0,0),(8000,10000,15000)]
    samples += [tuple(rng.randrange(65536) for _ in range(3)) for _ in range(250)]
    configs=[]
    base=dict(pixel_max=16383,brightness=1.,wb_r=1.,wb_b=1.)
    for brightness,wr,wb in ((1,1,1),(.37,2.5,1.5),(2.2,.6,.7)):
        for ycc in (False,True):
            configs.append((f'bypass-{brightness}-{ycc}',dict(base,brightness=brightness,wb_r=wr,wb_b=wb,valid_ycc=ycc),None,None))
    styles=args.bundle/'photoStyleLUT/S5M2'
    for path in sorted(styles.glob('*.bin')):
        table=read_psl1(path)
        if table.kind!=0:continue
        for weight in ('low','high'):
            correction=read_psl1(styles/(path.stem+'_'+weight+'.bin')).values
            configs.append((path.stem+'/'+weight,dict(base),table.values,correction))
    jobs=[];rows=[]
    with tempfile.TemporaryDirectory(prefix='zf2lumix-cnv2-') as d:
        root=Path(d)
        (root/'input').write_bytes(b''.join(struct.pack('<3H',*v) for v in samples))
        (root/'size').write_bytes(struct.pack('<II',16,16))
        for i,(name,params,gamma,correction) in enumerate(configs):
            prefix=str(i)
            (root/(prefix+'params')).write_bytes(pack_neutral_params(**params,style_enabled=gamma is not None))
            for suffix,values in (('gamma',gamma or (0.,1.)),('cube',tuple(v for j in range(0,len(correction or ()),3) for v in (*correction[j:j+3],0.)) or (0.,)*4),('tone',(0.,1.))):
                (root/(prefix+suffix)).write_bytes(struct.pack('<'+'f'*len(values),*values))
            jobs.append(dict(name=name,kernel='cnv2Process',buffers=['input','',prefix+'params','size',prefix+'gamma',prefix+'cube',prefix+'tone'],output=prefix+'out',outputBytes=len(samples)*6,pixels=len(samples),gridWidth=16,gridHeight=16))
        (root/'jobs.json').write_text(json.dumps(jobs));exe=root/'oracle'
        subprocess.run(['swiftc',str(here/'metal_oracle.swift'),'-o',str(exe)],check=True,capture_output=True,text=True)
        result=subprocess.run([str(exe),str(library),str(root)],check=True,capture_output=True,text=True)
        for job,(name,params,gamma,correction) in zip(jobs,configs):
            actual=list(struct.iter_unpack('<3H',(root/job['output']).read_bytes()))
            expected=[cnv2_neutral(v,**params,gamma=gamma,correction=correction) for v in samples]
            assert len(actual)==len(expected)
            error=max(abs(a-b) for p,q in zip(actual,expected) for a,b in zip(p,q))
            assert error<=1,(name,error)
            rows.append(dict(case=name,pixels=len(samples),max_code_error=error))
    report=dict(scope='cnv2Process neutral adjustments with explicit params; not inferred host defaults',library_sha256=digest,tolerance_codes=1,
                jobs=len(rows),pixels=sum(r['pixels'] for r in rows),max_code_error=max(r['max_code_error'] for r in rows),passed=True,cases=rows,gpu_result=result.stdout.strip())
    args.report.write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps({k:v for k,v in report.items() if k!='cases'},indent=2))


if __name__=='__main__':main()
