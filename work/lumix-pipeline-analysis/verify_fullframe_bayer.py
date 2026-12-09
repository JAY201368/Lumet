"""Full decoded sensor-frame GPU comparison; not Lab crop/RAW decoder equivalence."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import struct
import subprocess
import tempfile
import time
import numpy as np
import rawpy
from inspect_raw_metadata import inspect
from reference_frontend import f32,front_end_params,pack_params
from reference_raw_state import s5m2_wb_outputs


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('sample',type=Path)
    p.add_argument('--report',type=Path,required=True)
    p.add_argument('--bundle',type=Path,default=Path('/Applications/LUMIX Lab.app/Wrapper/LUMIXLab.app'))
    args=p.parse_args();here=Path(__file__).parent
    library=args.bundle/'Frameworks/TECHOR_FilterKit.framework/default.metallib'
    digest=hashlib.sha256(library.read_bytes()).hexdigest()
    assert digest==json.loads((here/'metal-ir-inventory.json').read_text())['library_sha256']
    metadata=inspect(args.sample);tags=metadata['root_ifd']
    def tag(n):return next(v['value'] for k,v in tags.items() if k.startswith(f'0x{n:04x}') and v is not None)
    black=tag(29);maxima=tuple(tag(i) for i in (14,15,16))
    wr,wb,_,_=s5m2_wb_outputs(100,0,tuple(tag(i) for i in (36,37,38)),tuple(tag(i) for i in (24,25,26)))
    jobs=[];rows=[]
    with tempfile.TemporaryDirectory(prefix='zf2lumix-fullframe-') as directory:
        root=Path(directory)
        with rawpy.imread(str(args.sample)) as raw:
            assert bytes(raw.color_desc[i] for i in raw.raw_pattern.flatten())==b'RGGB'
            h,w=raw.raw_image.shape
            decoded=np.maximum(raw.raw_image.astype(np.int32)-black,0).astype('<u2')
            decoded.tofile(root/'input');del decoded
            crop=raw.sizes._asdict()
        (root/'size').write_bytes(struct.pack('<2I',w,h))
        (root/'front').write_bytes(pack_params(front_end_params(wr,wb,(0,0,0),maxima,0)))
        (root/'params').write_bytes(struct.pack('<3fI',819.,f32(math.log(819)),f32((f32(math.log(17199))-f32(math.log(819)))/4095),0))
        source=root/'reference.metal'
        source.write_text((here/'reference_frontend.metal').read_text()+'\n'+(here/'reference_demosaic.metal').read_text())
        stages=(('frontEnd','FrontEnd',1),('preProcess','PreProcess',7),('firstProcess','FirstProcess',3),('secondProcess','SecondProcess',3))
        for independent in (False,True):
            previous='input'
            for original,recovered,channels in stages:
                kernel='recovered'+recovered if independent else original
                job=dict(name=kernel,kernel=kernel,buffers=[previous,'','front' if original=='frontEnd' else 'params','size'],output=kernel,outputBytes=w*h*channels*2,pixels=w*h)
                if original!='frontEnd':job.update(gridWidth=w,gridHeight=h)
                jobs.append(job);previous=kernel
        (root/'jobs.json').write_text(json.dumps(jobs));exe=root/'oracle'
        subprocess.run(['swiftc',str(here/'metal_oracle.swift'),'-o',str(exe)],check=True,capture_output=True,text=True)
        start=time.monotonic()
        result=subprocess.run([str(exe),str(library),str(root),str(source)],capture_output=True,text=True)
        if result.returncode:raise RuntimeError(result.stderr)
        elapsed=time.monotonic()-start
        for original,recovered,channels in stages:
            a=np.memmap(root/original,dtype='<u2',mode='r',shape=(h,w,channels))
            b=np.memmap(root/('recovered'+recovered),dtype='<u2',mode='r',shape=(h,w,channels))
            maximum=0;changed=0
            for top in range(0,h,128):
                aa=a[top:top+128].astype(np.int32);bb=b[top:top+128].astype(np.int32)
                if original=='firstProcess':
                    aa[:,:,1:]=np.where(aa[:,:,1:]>=32768,aa[:,:,1:]-65536,aa[:,:,1:])
                    bb[:,:,1:]=np.where(bb[:,:,1:]>=32768,bb[:,:,1:]-65536,bb[:,:,1:])
                delta=np.abs(aa-bb);maximum=max(maximum,int(delta.max()));changed+=int(np.count_nonzero(delta))
            rows.append(dict(stage=original,pixels=w*h,max_code_error=maximum,different_fields=changed))
            del a,b
    unchanged=hashlib.sha256(args.sample.read_bytes()).hexdigest()==metadata['sha256']
    passed=unchanged and all(r['max_code_error']<=(1 if r['stage'] in ('firstProcess','secondProcess') else 0) for r in rows)
    report=dict(scope=__doc__,sample=str(args.sample),sample_sha256=metadata['sha256'],library_sha256=digest,width=w,height=h,libraw_crop=crop,clip=0,original_unchanged=unchanged,passed=passed,stages=rows,oracle_wall_seconds=elapsed,gpu_result=result.stdout.strip())
    args.report.write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report,indent=2))
    if not passed:raise SystemExit(1)


if __name__=='__main__':main()
