"""Normal RAW NR parameter assembly through six original/independent kernels.

Full-resolution fresh edit-value path; format bypass/reset and JPEG excluded.
"""
import argparse,hashlib,itertools,json,struct,subprocess,tempfile
from pathlib import Path
import numpy as np
from reference_nr_parameters import normal_raw_nr_buffers


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--report',type=Path,required=True);args=p.parse_args()
    here=Path(__file__).parent;lib=Path('/Applications/LUMIX Lab.app/Wrapper/LUMIXLab.app/Frameworks/TECHOR_FilterKit.framework/default.metallib')
    digest=hashlib.sha256(lib.read_bytes()).hexdigest()
    assert digest==json.loads((here/'metal-ir-inventory.json').read_text())['library_sha256']
    stages=(('first','First',7),('second','Second',11),('hlpf','SecondHLPF',10),('third','Third',10),('fourth','Fourth',12),('fifth','Fifth',3))
    rng=np.random.default_rng(20261102);rows=[];jobs=[]
    with tempfile.TemporaryDirectory(prefix='zf2lumix-normal-nr-') as d:
        root=Path(d);w,h=31,19
        (root/'size').write_bytes(struct.pack('<2I',w,h))
        for iso,ui,pattern in itertools.product((125,800,6400),(10,50,100),('random','smooth')):
            name=f'c{len(rows)}';buffers,info=normal_raw_nr_buffers(iso,ui)
            for key,data in buffers.items():(root/(name+key)).write_bytes(data)
            a=rng.integers(0,4096,(h,w,3),dtype=np.uint16)
            if pattern=='smooth':a=(2048+rng.integers(-50,51,(h,w,3))).astype(np.uint16)
            a.astype('<u2').tofile(root/(name+'input'))
            for independent in (False,True):
                previous=name+'input'
                for stage,kernel,channels in stages:
                    output=name+str(independent)+stage
                    params=[previous,'',name+stage]
                    if stage in ('second','fifth'):params += [name+'weightsL',name+'weightsC']
                    params+=['size']
                    kernel=('recoveredNR'+('HLPF' if stage=='hlpf' else kernel)) if independent else 'nr'+kernel+'Process'
                    jobs.append(dict(name=output,kernel=kernel,buffers=params,output=output,outputBytes=w*h*channels*2,pixels=w*h,gridWidth=w,gridHeight=h));previous=output
            rows.append(dict(case=name,iso=iso,ui=ui,pattern=pattern,settings=info))
        (root/'jobs.json').write_text(json.dumps(jobs));exe=root/'runner'
        subprocess.run(['swiftc',str(here/'metal_oracle.swift'),'-o',str(exe)],check=True,capture_output=True)
        subprocess.run([str(exe),str(lib),str(root),str(here/'reference_nr.metal')],check=True,capture_output=True)
        for row in rows:
            errors={}
            for stage,_,channels in stages:
                a=np.fromfile(root/(row['case']+'False'+stage),dtype='<u2').astype(np.int32)
                b=np.fromfile(root/(row['case']+'True'+stage),dtype='<u2').astype(np.int32)
                errors[stage]=int(np.abs(a-b).max())
            row['errors']=errors
    report=dict(scope=__doc__,library_sha256=digest,chains=len(rows),jobs=len(jobs),pixels=len(rows)*w*h,
                max_error=max(max(r['errors'].values()) for r in rows),cases=rows)
    report['passed']=report['max_error']==0
    args.report.write_text(json.dumps(report,indent=2)+'\n');print(json.dumps({k:v for k,v in report.items() if k!='cases'}))
    if not report['passed']:raise SystemExit(1)


if __name__=='__main__':main()
