"""Selected app instruction slices: fresh record -> NR fields -> public ABI.

Executes initial zero fields, preserved chroma/RPF values, slider arithmetic,
normal edit-record assembly and cnv2Metal argument loads. Swift allocation,
async record copying, format bypass and all-effects reset are not emulated.
The normal route's enabling assignment at 0x1004a1a14 is executed explicitly.
"""
import argparse,hashlib,json,struct
from pathlib import Path
from unicorn import Uc,UC_ARCH_ARM64,UC_MODE_ARM
from unicorn.arm64_const import *
from reference_detail import raw_nr_settings


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--report',type=Path,required=True);args=parser.parse_args()
    here=Path(__file__).parent
    data=Path('/Applications/LUMIX Lab.app/Wrapper/LUMIXLab.app/LUMIXLab').read_bytes()
    digest=hashlib.sha256(data).hexdigest()
    assert digest==json.loads((here/'installed-3.1.0-report.json').read_text())['application_binary']['sha256']
    m=Uc(UC_ARCH_ARM64,UC_MODE_ARM)
    for address,size in ((0x10049e000,0x5000),(0x100454000,0x2000)):
        m.mem_map(address,size);m.mem_write(address,data[address-0x100000000:address-0x100000000+size])
    base=0x200000000;m.mem_map(base,0x20000)
    def run(start,end):
        m.emu_start(start,end,count=1000)
        assert m.reg_read(UC_ARM64_REG_PC)==end
    cases=[]
    for value in (0.,10.,50.,75.,100.):
        m.mem_write(base,bytes(0x20000));m.reg_write(UC_ARM64_REG_SP,base)
        # Original constructor writes into the same slot as editValueconvert.
        m.reg_write(UC_ARM64_REG_X19,base+0x5b8)
        run(0x10049efcc,0x10049efd8)
        run(0x10049f158,0x10049f164)
        run(0x1004a12f4,0x1004a12f8)
        m.reg_write(UC_ARM64_REG_S10,int.from_bytes(struct.pack('<f',value),'little'))
        run(0x1004a1970,0x1004a19c4)
        run(0x1004a1a10,0x1004a1a18)
        # Select normal RAW path after format predicate; original store follows.
        m.reg_write(UC_ARM64_REG_W22,m.reg_read(UC_ARM64_REG_W23))
        run(0x1004a1ae0,0x1004a1ae4)
        run(0x1004a20ec,0x1004a20fc)
        run(0x1004a21d0,0x1004a21e8)
        fields=struct.unpack('<3iB',m.mem_read(base+0x290,13))
        # cnv2Metal's async context holds the edit record at +0x10.
        context=base+0x8000
        m.mem_write(context+0x60,bytes(m.mem_read(base+0x290,13)))
        m.reg_write(UC_ARM64_REG_X22,context);m.reg_write(UC_ARM64_REG_X29,base+0xa000)
        run(0x1004543f8,0x100454410)
        run(0x1004546dc,0x1004546e4)
        observed=dict(luminance=m.reg_read(UC_ARM64_REG_W6),chroma=m.reg_read(UC_ARM64_REG_W7),
                      rpf=struct.unpack('<i',m.mem_read(base+0xe8,4))[0],
                      chroma_enabled=bool(struct.unpack('<i',m.mem_read(base+0xec,4))[0]))
        expected=raw_nr_settings(value);expected.pop('random_level')
        assert observed==expected,(value,observed,expected,fields)
        cases.append(dict(ui=value,**observed))
    report=dict(scope=__doc__,application_sha256=digest,cases=cases,passed=True)
    args.report.write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report,indent=2))


if __name__=='__main__':main()
