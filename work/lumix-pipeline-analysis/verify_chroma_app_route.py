"""Fresh edit-record chroma defaults, preserved fields and neutral HSL gate.

Original instruction slices only; allocation, async copying and full UI
lifecycle excluded. HSL arrays are supplied as neutral zero values.
"""
import hashlib,json,struct,argparse
from pathlib import Path
from unicorn import Uc,UC_ARCH_ARM64,UC_MODE_ARM
from unicorn.arm64_const import *
from reference_chroma import normal_raw_chroma_params


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--report',type=Path,required=True);args=parser.parse_args()
    here=Path(__file__).parent
    data=Path('/Applications/LUMIX Lab.app/Wrapper/LUMIXLab.app/LUMIXLab').read_bytes()
    digest=hashlib.sha256(data).hexdigest()
    assert digest==json.loads((here/'installed-3.1.0-report.json').read_text())['application_binary']['sha256']
    m=Uc(UC_ARCH_ARM64,UC_MODE_ARM)
    for address,size in ((0x10049e000,0x5000),(0x100454000,0x2000),(0x101734000,0x1000)):
        m.mem_map(address,size);m.mem_write(address,data[address-0x100000000:address-0x100000000+size])
    base=0x200000000;m.mem_map(base,0x20000)
    def run(a,b):
        m.emu_start(a,b,count=1000);assert m.reg_read(UC_ARM64_REG_PC)==b
    m.reg_write(UC_ARM64_REG_SP,base);m.reg_write(UC_ARM64_REG_X19,base+0x5b8)
    run(0x10049efd8,0x10049efe4) # sigma2 at record64
    run(0x10049f050,0x10049f064) # strength192 and radius5
    run(0x10049f230,0x10049f23c) # preserve strength/radius from fresh record
    strength=struct.unpack('<i',m.mem_read(base+0xa4,4))[0]
    radius=m.reg_read(UC_ARM64_REG_W22)
    sigma=struct.unpack('<f',m.mem_read(base+0x5b8+0x64,4))[0]
    # Original neutral HSL array scan. No Swift array allocation is emulated.
    array=base+0x10000;m.reg_write(UC_ARM64_REG_X19,array)
    m.mem_write(array+0x10,struct.pack('<Q',24));m.mem_write(array+0x20,bytes(24*4))
    run(0x10049ed1c,0x10049ed48);green=m.reg_read(UC_ARM64_REG_W20)
    m.reg_write(UC_ARM64_REG_W8,radius)
    run(0x1004a2284,0x1004a2290)
    assert struct.unpack('<2i',m.mem_read(base+0x344,8))==(strength,radius)
    assert (sigma,green,strength,radius)==(2.,0,192,5)
    assert normal_raw_chroma_params()[3:]==(green,strength,radius,11)
    # Non-neutral scan establishes that HSL state, not NR UI, controls green blur.
    m.mem_write(array+0x20,struct.pack('<f',.1))
    run(0x10049ed1c,0x10049ed48);assert m.reg_read(UC_ARM64_REG_W20)==1
    report=dict(scope=__doc__,application_sha256=digest,sigma=sigma,blur_green=green,
                strength=strength,radius=radius,params=normal_raw_chroma_params(),passed=True)
    args.report.write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report,indent=2))


if __name__=='__main__':main()
