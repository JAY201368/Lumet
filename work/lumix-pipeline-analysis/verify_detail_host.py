"""Original UI sharpness/NR numeric conversion slices, no UI/default inference."""
import argparse,hashlib,json,struct
from pathlib import Path
from unicorn import Uc,UC_ARCH_ARM64,UC_MODE_ARM
from unicorn.arm64_const import *
from reference_detail import sharpness_factor,noise_reduction_level


def bits(v):return struct.unpack('<I',struct.pack('<f',v))[0]


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--report',type=Path,required=True);args=p.parse_args()
    here=Path(__file__).parent
    data=Path('/Applications/LUMIX Lab.app/Wrapper/LUMIXLab.app/LUMIXLab').read_bytes()
    digest=hashlib.sha256(data).hexdigest()
    assert digest==json.loads((here/'installed-3.1.0-report.json').read_text())['application_binary']['sha256']
    m=Uc(UC_ARCH_ARM64,UC_MODE_ARM);m.mem_map(0x1004a1000,0x2000);m.mem_write(0x1004a1000,data[0x4a1000:0x4a3000])
    cases=[]
    for i in range(1001):
        v=i/10
        m.reg_write(UC_ARM64_REG_S10,bits(v));m.emu_start(0x1004a1904,0x1004a193c,count=100)
        assert m.reg_read(UC_ARM64_REG_PC)==0x1004a193c
        m.emu_start(0x1004a19f8,0x1004a1a10,count=100)
        assert m.reg_read(UC_ARM64_REG_S9)==bits(sharpness_factor(v)),v
        m.reg_write(UC_ARM64_REG_S10,bits(v));m.emu_start(0x1004a1970,0x1004a19c4,count=100)
        actual=int(struct.unpack('<f',struct.pack('<I',m.reg_read(UC_ARM64_REG_S0)))[0])
        assert actual==noise_reduction_level(v),(v,actual,noise_reduction_level(v))
        if i%100==0:cases.append(dict(ui=v,sharpness=sharpness_factor(v),nr=actual))
    report=dict(scope=__doc__,application_sha256=digest,settings=1001,passed=True,examples=cases,
                excluded='Format-specific bypass at 0x1000cade8 and full edit-value object lifecycle')
    args.report.write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report,indent=2))


if __name__=='__main__':main()
