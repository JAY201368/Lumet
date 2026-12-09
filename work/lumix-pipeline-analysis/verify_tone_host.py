"""Original low-ISO knot normalization, SetPoint and 2048-sample curve generation."""
import argparse
import hashlib
import json
from pathlib import Path
import struct
from unicorn import Uc,UC_ARCH_ARM64,UC_MODE_ARM,UC_HOOK_CODE
from unicorn.arm64_const import *
from reference_raw_state import PRELUT_ADDRESSES
from reference_tone import tone_curve


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--report',type=Path,required=True)
    args=p.parse_args();here=Path(__file__).parent
    binary=Path('/Applications/LUMIX Lab.app/Wrapper/LUMIXLab.app/Frameworks/TECHOR_FilterKit.framework/TECHOR_FilterKit')
    data=binary.read_bytes();digest=hashlib.sha256(data).hexdigest()
    assert digest==json.loads((here/'installed-3.1.0-report.json').read_text())['filter_binary']['sha256']
    m=Uc(UC_ARCH_ARM64,UC_MODE_ARM);m.mem_map(0,0x390000);m.mem_write(0,data[:0x390000])
    base=0x10000000;m.mem_map(base,0x20000);stack=base+0x8000;frame=base+0xf000;out=base+0x10000;points=base+0x14000;valid=base+0x18000
    def construct(uc,pc,size,user):
        obj=uc.reg_read(UC_ARM64_REG_X0)
        uc.mem_write(obj,bytes(0x218));uc.mem_write(obj+0x34,struct.pack('<I',49));uc.mem_write(obj+0x38,struct.pack('<Q',points));uc.mem_write(obj+0x140,struct.pack('<i',-1))
        uc.reg_write(UC_ARM64_REG_PC,uc.reg_read(UC_ARM64_REG_LR))
    m.hook_add(UC_HOOK_CODE,construct,begin=0x2c8c0,end=0x2c8c0)
    rows=[]
    # Each named S5M2 table occupies 22 rows (0..21), 196 bytes per row.
    # Do not silently read beyond one named table for newer style identifiers.
    for iso,address in PRELUT_ADDRESSES.items():
        for target in range(22):
            values=struct.unpack_from('<98H',data,address+196*target)
            m.mem_write(frame+16,struct.pack('<Q',out))
            for reg,value in ((UC_ARM64_REG_X8,address),(UC_ARM64_REG_W20,target),(UC_ARM64_REG_X19,valid),(UC_ARM64_REG_SP,stack),(UC_ARM64_REG_X29,frame)):
                m.reg_write(reg,value)
            m.emu_start(0x1c3b54,0x1c3c14,count=2000000)
            assert m.reg_read(UC_ARM64_REG_PC)==0x1c3c14
            actual=bytes(m.mem_read(out,8192));expected=struct.pack('<2048f',*tone_curve(values[:49],values[49:]))
            assert actual==expected,(iso,target)
            rows.append(dict(iso_table=iso,target=target,sha256=hashlib.sha256(actual).hexdigest()))
    report=dict(scope=__doc__,framework_sha256=digest,curves=len(rows),samples=len(rows)*2048,passed=True,cases=rows,excluded='Constructor replaced only with preallocated empty point storage; selector validated separately; target 22..25 table bounds unresolved')
    args.report.write_text(json.dumps(report,indent=2)+'\n');print(json.dumps({k:v for k,v in report.items() if k!='cases'},indent=2))


if __name__=='__main__':main()
