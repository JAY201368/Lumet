"""Execute original Gaussian parameter generation and 28-byte packing."""
import argparse
import ctypes
import hashlib
import json
from pathlib import Path
import struct
from unicorn import Uc,UC_ARCH_ARM64,UC_MODE_ARM,UC_HOOK_CODE
from unicorn.arm64_const import UC_ARM64_REG_SP,UC_ARM64_REG_PC,UC_ARM64_REG_S0,UC_ARM64_REG_LR
from reference_chroma import host_blur_params


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--report',type=Path,required=True)
    args=p.parse_args();here=Path(__file__).parent
    binary=Path('/Applications/LUMIX Lab.app/Wrapper/LUMIXLab.app/Frameworks/TECHOR_FilterKit.framework/TECHOR_FilterKit')
    data=binary.read_bytes();digest=hashlib.sha256(data).hexdigest()
    assert digest==json.loads((here/'installed-3.1.0-report.json').read_text())['filter_binary']['sha256']
    m=Uc(UC_ARCH_ARM64,UC_MODE_ARM);m.mem_map(0,0x390000);m.mem_write(0,data[:0x390000])
    stack=0x10000000;m.mem_map(stack,0x10000);m.reg_write(UC_ARM64_REG_SP,stack)
    expf=ctypes.CDLL('/usr/lib/libSystem.B.dylib').expf
    expf.argtypes=[ctypes.c_float];expf.restype=ctypes.c_float
    def hook(uc,pc,size,user):
        value=struct.unpack('<f',struct.pack('<I',uc.reg_read(UC_ARM64_REG_S0)))[0]
        uc.reg_write(UC_ARM64_REG_S0,struct.unpack('<I',struct.pack('<f',expf(value)))[0])
        uc.reg_write(UC_ARM64_REG_PC,uc.reg_read(UC_ARM64_REG_LR))
    m.hook_add(UC_HOOK_CODE,hook,begin=0x2e25f8,end=0x2e25f8)
    count=0
    for sigma in (.01,.25,.5,.7,1,1.3,2,10,100):
        for green in (0,1):
            for strength in (0,1,128,256):
                for radius in (1,2,4,15):
                    m.mem_write(stack+0x808,struct.pack('<f3i',sigma,green,strength,radius))
                    m.emu_start(0x289558,0x289618,count=1000)
                    assert m.reg_read(UC_ARM64_REG_PC)==0x289618
                    actual=bytes(m.mem_read(stack+0xaac,28))
                    expected=struct.pack('<3f4i',*host_blur_params(sigma,green,strength,radius))
                    assert actual==expected,(sigma,green,strength,radius)
                    count+=1
    report=dict(scope=__doc__,framework_sha256=digest,cases=count,passed=True,external_math='system expf',excluded='Metal submission, UI defaults and upstream setting selection')
    args.report.write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report,indent=2))


if __name__=='__main__':main()
