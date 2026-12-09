"""Compare decode strip arithmetic/crop ARM64 and original frontEnd GPU kernel.

No entropy decoding or full Lab rendering. GPU input is synthetic decoded Bayer.
Host arithmetic prefix executes with system logf; full argument wiring is not executed.
"""
import argparse
import ctypes
import hashlib
import json
from pathlib import Path
import random
import struct
import subprocess
import tempfile
from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM, UC_HOOK_CODE
from unicorn.arm64_const import *
from reference_frontend import subtract_decode_black, crop_bayer, front_end_params, pack_params, front_end


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--bundle',type=Path,default=Path('/Applications/LUMIX Lab.app/Wrapper/LUMIXLab.app'))
    parser.add_argument('--report',type=Path,required=True)
    args=parser.parse_args()
    here=Path(__file__).parent
    framework=args.bundle/'Frameworks/TECHOR_FilterKit.framework'
    data=(framework/'TECHOR_FilterKit').read_bytes()
    digest=hashlib.sha256(data).hexdigest()
    if digest!=json.loads((here/'installed-3.1.0-report.json').read_text())['filter_binary']['sha256']:
        raise ValueError('Framework changed; re-audit offsets')
    library=framework/'default.metallib'
    library_digest=hashlib.sha256(library.read_bytes()).hexdigest()
    if library_digest!=json.loads((here/'metal-ir-inventory.json').read_text())['library_sha256']:
        raise ValueError('Metal library changed; re-audit kernels')
    m=Uc(UC_ARCH_ARM64,UC_MODE_ARM)
    m.mem_map(0,0x390000);m.mem_write(0,data[:0x390000])
    obj=0x10000000;src=obj+0x1000;dst=obj+0x2000
    m.mem_map(obj,0x10000)
    def write(addr,fmt,*values):m.mem_write(addr,struct.pack(fmt,*values))
    def read(addr,n):return list(struct.unpack('<'+'H'*n,m.mem_read(addr,n*2)))
    def regs(pairs):
        for reg,value in pairs:m.reg_write(reg,value)
    def run(start,end):
        m.emu_start(start,end,count=100000)
        if m.reg_read(UC_ARM64_REG_PC)!=end:raise AssertionError('Instruction budget exceeded')
    rng=random.Random(20261030)
    samples=[0,1,255,511,512,513,819,4095,16380,16383,65534,65535]+[rng.randrange(65536) for _ in range(244)]
    write(src,'<256H',*samples)
    # Execute original host constants/log-scale/WB/clip packing. External logf
    # uses macOS libSystem; Swift allocation and Metal submission are excluded.
    logf=ctypes.CDLL('/usr/lib/libSystem.B.dylib').logf
    logf.argtypes=[ctypes.c_float];logf.restype=ctypes.c_float
    def log_hook(uc,pc,size,user):
        bits=uc.reg_read(UC_ARM64_REG_S0)
        value=struct.unpack('<f',struct.pack('<I',bits))[0]
        result=struct.unpack('<I',struct.pack('<f',logf(value)))[0]
        uc.reg_write(UC_ARM64_REG_S0,result)
        uc.reg_write(UC_ARM64_REG_PC,uc.reg_read(UC_ARM64_REG_LR))
    m.hook_add(UC_HOOK_CODE,log_hook,begin=0x2e26f4,end=0x2e26f4)
    stack=obj+0x8000
    # Exact initializer slice: obR/G/B and tone flag start at zero.
    m.mem_write(obj+0xa8,b'\xa5'*0x30)
    regs([(UC_ARM64_REG_X20,obj)])
    run(0x1f67ac,0x1f67e8)
    assert struct.unpack('<3I',m.mem_read(obj+0xb0,12))==(0,0,0)
    assert struct.unpack('<I',m.mem_read(obj+0xcc,4))==(0,)
    host_cases=0
    for wr,wb in ((1.,1.),(588/256,353/256),(526/256,415/256)):
        for clip in (0,1):
            write(stack+0x4d0,'<2f',wr,wb);write(stack+0x4f4,'<I',clip)
            regs([(UC_ARM64_REG_SP,stack)])
            run(0x25262c,0x25269c)
            params=front_end_params(wr,wb,(512,512,512),(16383,16383,16383),clip)
            assert bytes(m.mem_read(stack+0x5dc,24))==pack_params(params)[:24]
            host_cases+=1
    black_cases=0;crop_cases=0
    for black in (0,1,255,512,1024,65535):
        expected=subtract_decode_black(samples,black)
        # 16x16 strip into a larger 20x20 canvas at x=2,y=2.
        write(obj+0x20,'<I',20);write(obj+0x30,'<Q',dst)
        m.mem_write(dst,b'\xa5\xa5'*400)
        regs([(UC_ARM64_REG_X21,obj),(UC_ARM64_REG_X19,black),(UC_ARM64_REG_X8,2),
              (UC_ARM64_REG_X9,2),(UC_ARM64_REG_X10,0),(UC_ARM64_REG_X11,src),
              (UC_ARM64_REG_X12,dst),(UC_ARM64_REG_X13,32),(UC_ARM64_REG_X28,16),(UC_ARM64_REG_X25,16)])
        run(0x92e60,0x92eb0)
        canvas=read(dst,400)
        wanted=[0xa5a5]*400
        for y in range(16):wanted[(y+2)*20+2:(y+2)*20+18]=expected[y*16:(y+1)*16]
        assert canvas==wanted
        black_cases+=1
        for left,top,cw,ch in ((2,2,16,16),(4,4,8,8),(0,0,20,20),(2,4,7,9)):
            write(obj+0x24,'<I',20)
            # Separate output buffer; complete GetRAWData16 function.
            output=obj+0x4000
            regs([(UC_ARM64_REG_X0,obj),(UC_ARM64_REG_X1,output),(UC_ARM64_REG_W2,left),
                  (UC_ARM64_REG_W3,top),(UC_ARM64_REG_W4,cw),(UC_ARM64_REG_W5,ch),
                  (UC_ARM64_REG_W6,cw*2),(UC_ARM64_REG_LR,0x500000)])
            run(0x93288,0x500000)
            assert m.reg_read(UC_ARM64_REG_W0)==0
            assert read(output,cw*ch)==crop_bayer(canvas,20,20,left,top,cw,ch)
            crop_cases+=1
    # Original GPU with boundaries, unequal channel gains/maxima and random sites.
    jobs=[];expected_jobs=[];rows=[]
    with tempfile.TemporaryDirectory(prefix='zf2lumix-front-oracle-') as directory:
        root=Path(directory)
        def put(name,payload):
            (root/name).write_bytes(payload);return name
        for width in (16,15):
            values=samples if width==16 else samples[:255]
            height=len(values)//width
            for black in (0,512):
                decoded=subtract_decode_black(values,black)
                for gains in ((1.0,1.0),(588/256,353/256),(526/256,415/256)):
                    for clip in (0,1):
                        params=front_end_params(*gains,(black,black+1,black+2),(16000,16383,15000),clip)
                        prefix=str(len(jobs))
                        buffers=[put(prefix+'in',struct.pack('<'+'H'*len(decoded),*decoded)),'',
                                 put(prefix+'params',pack_params(params)),put(prefix+'size',struct.pack('<II',width,height))]
                        jobs.append(dict(name=prefix,kernel='frontEnd',buffers=buffers,output=prefix+'out',outputBytes=2*len(decoded),pixels=len(decoded)))
                        expected_jobs.append(front_end(decoded,width,params))
        (root/'jobs.json').write_text(json.dumps(jobs))
        executable=root/'oracle'
        subprocess.run(['swiftc',str(here/'metal_oracle.swift'),'-o',str(executable)],check=True,capture_output=True,text=True)
        completed=subprocess.run([str(executable),str(library),str(root)],check=True,capture_output=True,text=True)
        for job,wanted in zip(jobs,expected_jobs):
            actual=struct.unpack('<'+'H'*job['pixels'],(root/job['output']).read_bytes())
            errors=[abs(a-b) for a,b in zip(actual,wanted)]
            rows.append({'case':job['name'],'pixels':len(errors),'max_code_error':max(errors),'differing_pixels':sum(v!=0 for v in errors)})
            assert max(errors)<=1,(job['name'],max(errors))
    report={'framework_sha256':digest,'library_sha256':library_digest,
            'scope':'Original strip-placement/crop instructions and GPU frontEnd; synthetic decoded Bayer only',
            'filter_initializer_cases':1,'host_parameter_cases':host_cases,'host_external_call':'logf supplied by macOS libSystem; max-minus-black statically traced',
            'black_strip_cases':black_cases,'black_pixels':black_cases*len(samples),'crop_cases':crop_cases,
            'gpu_jobs':len(jobs),'gpu_pixels':sum(x['pixels'] for x in rows),
            'max_gpu_code_error':max(x['max_code_error'] for x in rows),'gpu_result':completed.stdout.strip(),
            'gpu_cases':rows,'passed':True}
    args.report.write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps({k:v for k,v in report.items() if k!='gpu_cases'},indent=2))


if __name__=='__main__':main()
