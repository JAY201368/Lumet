"""Original CA table arithmetic against independent metadata implementation.

Supplied active rectangle; TIFF reading and camera-specific rectangle excluded.
Original polyline routines execute; storage allocation uses bounded buffers.
"""
import argparse,hashlib,json,struct
from pathlib import Path
from unicorn import Uc,UC_ARCH_ARM64,UC_MODE_ARM,UC_HOOK_CODE
from unicorn.arm64_const import *
from reference_lens import aberration_rates
from inspect_raw_metadata import inspect


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--report',type=Path,required=True);args=p.parse_args()
    here=Path(__file__).parent
    binary=Path('/Applications/LUMIX Lab.app/Wrapper/LUMIXLab.app/Frameworks/TECHOR_FilterKit.framework/TECHOR_FilterKit')
    data=binary.read_bytes();digest=hashlib.sha256(data).hexdigest()
    assert digest==json.loads((here/'installed-3.1.0-report.json').read_text())['filter_binary']['sha256']
    m=Uc(UC_ARCH_ARM64,UC_MODE_ARM);m.mem_map(0,0x390000);m.mem_write(0,data[:0x390000])
    base=0x10000000;m.mem_map(base,0x60000);stack=base+0x20000;obj=base;metadata=base+0x10000
    points={stack+0x568:base+0x30000,stack+0x350:base+0x31000}
    outputs={obj+0x4478:base+0x40000,obj+0x4490:base+0x42000}
    def allocation(uc,pc,size,user):
        ptr=uc.reg_read(UC_ARM64_REG_X0)
        if pc==0x2c8c0:
            uc.mem_write(ptr,bytes(0x218));uc.mem_write(ptr+0x34,struct.pack('<I',5));uc.mem_write(ptr+0x38,struct.pack('<Q',points[ptr]));uc.mem_write(ptr+0x140,struct.pack('<i',-1))
        else:
            assert uc.reg_read(UC_ARM64_REG_W1)==1024
            uc.mem_write(ptr,struct.pack('<3Q',outputs[ptr],outputs[ptr]+4096,outputs[ptr]+4096))
        uc.reg_write(UC_ARM64_REG_PC,uc.reg_read(UC_ARM64_REG_LR))
    def dimensions(uc,pc,size,user):
        uc.reg_write(UC_ARM64_REG_W0,6008 if pc==0x1b7eb0 else 4008)
        uc.reg_write(UC_ARM64_REG_PC,uc.reg_read(UC_ARM64_REG_LR))
    for pc in (0x1b7eb0,0x1b7fac):m.hook_add(UC_HOOK_CODE,dimensions,begin=pc,end=pc)
    # S5M2's successful model-string match writes camera ID100.
    m.emu_start(0x1b9d7c,0x1b9d80,count=10);assert m.reg_read(UC_ARM64_REG_W8)==100
    m.reg_write(UC_ARM64_REG_W0,100)
    m.emu_start(0x1b9fbc,0x1ba63c,count=100)
    assert m.reg_read(UC_ARM64_REG_PC)==0x1ba63c and m.reg_read(UC_ARM64_REG_W20)==1
    for pc in (0x2c8c0,0x1c2514):m.hook_add(UC_HOOK_CODE,allocation,begin=pc,end=pc)
    rows=[]
    for path in sorted((here.parent.parent/'Samples/rw2').glob('*/*.rw2')):
        info=inspect(path)['root_ifd']['0x011b aberration_info']
        if info is None:continue
        blob=bytes.fromhex(info['value']['hex'])
        if blob[29]!=1:continue
        offsets=(34,32,8,22,24,46,16,52,54,20,40,58)
        packed=b''.join(blob[i:i+2] for i in offsets)
        for w,h in ((6000,4000),(6008,4008),(0,0)):
            m.mem_write(metadata+0xabc,packed);m.mem_write(metadata+0xaac,struct.pack('<4i',0,0,w,h))
            for reg,v in ((UC_ARM64_REG_X19,obj),(UC_ARM64_REG_X25,metadata),(UC_ARM64_REG_SP,stack)):m.reg_write(reg,v)
            m.emu_start(0x1c1068,0x1c12bc,count=2000000)
            assert m.reg_read(UC_ARM64_REG_PC)==0x1c12bc
            tables=aberration_rates(blob,w or 6008,h or 4008)
            for address,table in zip(outputs.values(),tables):assert bytes(m.mem_read(address,4096))==struct.pack('<1024f',*table),(path,w,h)
            rows.append(dict(sample=str(path),width=w,height=h))
    report=dict(scope=__doc__,framework_sha256=digest,cases=rows,s5m2_camera_id=100,invalid_active_fallback=[6008,4008],tables=len(rows)*2,values=len(rows)*2048,passed=True)
    args.report.write_text(json.dumps(report,indent=2)+'\n');print(json.dumps({k:v for k,v in report.items() if k!='cases'}))


if __name__=='__main__':main()
