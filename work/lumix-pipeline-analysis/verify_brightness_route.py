"""Original host green-gain output/load/multiply slices, not full RAW lifecycle.

Swift Double-to-Float runtime conversion is supplied as IEEE float32 conversion.
"""
import argparse,hashlib,json,struct
from pathlib import Path
from unicorn import Uc,UC_ARCH_ARM64,UC_MODE_ARM
from unicorn.arm64_const import *
from reference_raw_state import s5m2_cnv2_brightness


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--report',type=Path,required=True);args=p.parse_args();here=Path(__file__).parent
    data=Path('/Applications/LUMIX Lab.app/Wrapper/LUMIXLab.app/Frameworks/TECHOR_FilterKit.framework/TECHOR_FilterKit').read_bytes()
    digest=hashlib.sha256(data).hexdigest();assert digest==json.loads((here/'installed-3.1.0-report.json').read_text())['filter_binary']['sha256']
    m=Uc(UC_ARCH_ARM64,UC_MODE_ARM);m.mem_map(0,0x390000);m.mem_write(0,data[:0x390000])
    base=0x10000000;m.mem_map(base,0x20000);obj=base;frame=base+0x8000;stack=base+0x10000;swift=base+0x14000
    rows=[]
    for gain in (.5,.98,1.,1.7,2.):
        for exposure in (.5,1.,2.):
            m.reg_write(UC_ARM64_REG_X19,obj);m.reg_write(UC_ARM64_REG_SP,stack)
            m.mem_write(obj+0x3910,struct.pack('<d',gain));m.mem_write(stack+0x70,struct.pack('<2Q',swift+0x70,swift+0x78))
            m.emu_start(0x1c1ec0,0x1c1ecc,count=10)
            assert bytes(m.mem_read(swift+0x70,8))==struct.pack('<d',gain)
            m.reg_write(UC_ARM64_REG_X19,frame);m.reg_write(UC_ARM64_REG_X8,swift)
            m.emu_start(0x237a58,0x237a60,count=10)
            stored=struct.unpack('<d',m.mem_read(frame+0x5f0,8))[0]
            m.reg_write(UC_ARM64_REG_S1,int.from_bytes(struct.pack('<f',stored),'little'))
            m.mem_write(frame+0xc6c,struct.pack('<f',exposure))
            m.emu_start(0x237a70,0x237a7c,count=10)
            expected=struct.pack('<f',s5m2_cnv2_brightness(exposure,gain))
            assert bytes(m.mem_read(frame+0x614,4))==expected
            rows.append(dict(green_gain=gain,exposure=exposure,brightness=struct.unpack('<f',expected)[0]))
    report=dict(scope=__doc__,framework_sha256=digest,cases=rows,passed=True)
    args.report.write_text(json.dumps(report,indent=2)+'\n');print('Passed',len(rows),'brightness routes')


if __name__=='__main__':main()
