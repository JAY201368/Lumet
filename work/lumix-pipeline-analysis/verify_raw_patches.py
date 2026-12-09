"""Real RW2 patches through four recovered stages vs original Metal kernels.

LibRaw supplies BOTH chains' Bayer input: this does not validate Panasonic's
compressed RAW decoder. Patches are independent small images, not full-frame
boundary/crop equivalence. Explicit clip states do not infer source PhotoStyle.
"""
import argparse
import hashlib
import json
import math
from pathlib import Path
import struct
import subprocess
import tempfile
import rawpy
from inspect_raw_metadata import inspect
from reference_frontend import f32, subtract_decode_black, front_end_params, pack_params, front_end
from reference_demosaic import pre_process, first_process, second_process
from reference_raw_state import s5m2_wb_outputs


def sha(path):
    with path.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--samples',type=Path,default=Path('Samples/rw2'))
    p.add_argument('--bundle',type=Path,default=Path('/Applications/LUMIX Lab.app/Wrapper/LUMIXLab.app'))
    p.add_argument('--report',type=Path,required=True)
    p.add_argument('--max-files',type=int)
    args=p.parse_args();here=Path(__file__).parent
    library=args.bundle/'Frameworks/TECHOR_FilterKit.framework/default.metallib'
    digest=sha(library)
    assert digest==json.loads((here/'metal-ir-inventory.json').read_text())['library_sha256']
    paths=sorted(args.samples.rglob('*.rw2'))
    if args.max_files is not None:paths=paths[:args.max_files]
    if not paths:raise ValueError('No RW2 samples found')
    jobs=[];cases=[];files=[];rows=[];w=h=24
    inv=(819.,f32(math.log(819)),f32((f32(math.log(17199))-f32(math.log(819)))/4095),0)
    with tempfile.TemporaryDirectory(prefix='zf2lumix-real-patches-') as d:
        root=Path(d)
        for path in paths:
            metadata=inspect(path);tags=metadata['root_ifd']
            def tag(prefix):
                return next(v['value'] for k,v in tags.items() if k.startswith(prefix) and v is not None)
            black=tag('0x001d');maxima=tuple(tag(f'0x{i:04x}') for i in (14,15,16))
            levels=tuple(tag(f'0x{i:04x}') for i in (36,37,38))
            gains=tuple(tag(f'0x{i:04x}') for i in (24,25,26))
            # R/G and B/G outputs are independent of ISO and source style.
            wr,wb,_,_=s5m2_wb_outputs(100,0,levels,gains)
            with rawpy.imread(str(path)) as raw:
                pattern=bytes(raw.color_desc[i] for i in raw.raw_pattern.flatten())
                if pattern!=b'RGGB':raise ValueError(f'Unsupported Bayer pattern {pattern}')
                height,width=raw.raw_image.shape
                positions=((0,0),((width//2-w//2)&~1,(height//2-h//2)&~1),(width-w,height-h))
                for left,top in positions:
                    values=raw.raw_image[top:top+h,left:left+w].flatten().tolist()
                    decoded=subtract_decode_black(values,black)
                    for clip in (0,1):
                        prefix=str(len(cases));params=front_end_params(wr,wb,(0,0,0),maxima,clip)
                        (root/(prefix+'raw')).write_bytes(struct.pack('<'+'H'*len(decoded),*decoded))
                        (root/(prefix+'params')).write_bytes(pack_params(params))
                        (root/(prefix+'inv')).write_bytes(struct.pack('<3fI',*inv))
                        (root/(prefix+'size')).write_bytes(struct.pack('<II',w,h))
                        previous=prefix+'raw'
                        for kernel,stride in (('frontEnd',2),('preProcess',14),('firstProcess',6),('secondProcess',6)):
                            output=prefix+kernel
                            job=dict(name=prefix+'-'+kernel,kernel=kernel,buffers=[previous,'',prefix+('params' if kernel=='frontEnd' else 'inv'),prefix+'size'],output=output,outputBytes=w*h*stride,pixels=w*h)
                            if kernel!='frontEnd':job.update(gridWidth=w,gridHeight=h)
                            jobs.append(job);previous=output
                        jobs.append(dict(name=prefix+'-independent-front',kernel='recoveredFrontEnd',buffers=[prefix+'raw','',prefix+'params',prefix+'size'],output=prefix+'recoveredFrontEnd',outputBytes=w*h*2,pixels=w*h))
                        front=front_end(decoded,w,params)
                        pre=pre_process(front,w,h)
                        first=first_process(pre,w,h,inv)
                        expected=second_process(first,w,h)
                        cases.append((dict(file=str(path),left=left,top=top,width=w,height=h,clip=clip,input_min=min(values),input_max=max(values)),previous,expected,(decoded,params,front,pre,first)))
                files.append(dict(file=str(path),sha256=metadata['sha256'],raw_width=width,raw_height=height,wb_r=wr,wb_b=wb,black_green=black,sampling_max=maxima,libraw_crop=raw.sizes._asdict()))
        (root/'jobs.json').write_text(json.dumps(jobs));exe=root/'oracle'
        subprocess.run(['swiftc',str(here/'metal_oracle.swift'),'-o',str(exe)],check=True,capture_output=True,text=True)
        result=subprocess.run([str(exe),str(library),str(root),str(here/'reference_frontend.metal')],check=True,capture_output=True,text=True)
        for info,output,expected,stages in cases:
            actual=list(struct.iter_unpack('<3H',(root/output).read_bytes()))
            assert len(actual)==len(expected)==w*h
            error=max(abs(a-b) for p,q in zip(actual,expected) for a,b in zip(p,q))
            prefix=output.removesuffix('secondProcess')
            decoded,params,front,pre,first=stages
            gpu_front=[v[0] for v in struct.iter_unpack('<H',(root/(prefix+'frontEnd')).read_bytes())]
            recovered_front=[v[0] for v in struct.iter_unpack('<H',(root/(prefix+'recoveredFrontEnd')).read_bytes())]
            gpu_pre=list(struct.iter_unpack('<7H',(root/(prefix+'preProcess')).read_bytes()))
            gpu_first=list(struct.iter_unpack('<Hhh',(root/(prefix+'firstProcess')).read_bytes()))
            def err(a,b):return max(abs(x-y) for p,q in zip(a,b) for x,y in zip(p,q))
            recovered_output=second_process(first_process(pre_process(recovered_front,w,h),w,h,inv),w,h)
            stage_errors=dict(independent_metal_front=max(abs(a-b) for a,b in zip(recovered_front,gpu_front)),
                independent_metal_front_cpu_chain=err(recovered_output,actual),front=max(abs(a-b) for a,b in zip(front,gpu_front)),
                pre_chained=err(pre,gpu_pre),pre_same_input=err(pre_process(gpu_front,w,h),gpu_pre),
                first_chained=err(first,gpu_first),first_same_input=err(first_process(gpu_pre,w,h,inv),gpu_first),
                second_same_input=err(second_process(gpu_first,w,h),actual))
            rows.append(dict(info,pixels=w*h,max_code_error=error,stage_errors=stage_errors))
    for entry in files:
        assert sha(Path(entry['file']))==entry['sha256'],'Original changed'
    report=dict(scope=__doc__,library_sha256=digest,rawpy_version=rawpy.__version__,libraw_version=rawpy.libraw_version,files=files,
                chains=len(cases),gpu_jobs=len(jobs),pixels=sum(r['pixels'] for r in rows),max_code_error=max(r['max_code_error'] for r in rows),tolerance_codes=2,originals_unchanged=True,independent_metal_front_cpu_chain_passed=all(r['stage_errors']['independent_metal_front_cpu_chain']<=2 and r['stage_errors']['independent_metal_front']==0 for r in rows),passed=all(r['max_code_error']<=2 for r in rows),cases=rows,gpu_result=result.stdout.strip())
    args.report.write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps({k:v for k,v in report.items() if k not in ('cases','files')},indent=2))
    if not report['independent_metal_front_cpu_chain_passed']:
        raise AssertionError('Independent Metal front + CPU chain exceeded audited tolerance')


if __name__=='__main__':main()
