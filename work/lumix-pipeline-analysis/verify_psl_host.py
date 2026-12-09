"""Original app half conversion and RGB padding, with controlled Swift storage."""
import argparse
import hashlib
import json
from pathlib import Path
import struct
from unicorn import Uc,UC_ARCH_ARM64,UC_MODE_ARM,UC_HOOK_CODE
from unicorn.arm64_const import *
from reference_style import read_psl1


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--report',type=Path,required=True)
    args=p.parse_args();here=Path(__file__).parent
    bundle=Path('/Applications/LUMIX Lab.app/Wrapper/LUMIXLab.app')
    data=(bundle/'LUMIXLab').read_bytes();digest=hashlib.sha256(data).hexdigest()
    assert digest==json.loads((here/'installed-3.1.0-report.json').read_text())['application_binary']['sha256']
    m=Uc(UC_ARCH_ARM64,UC_MODE_ARM)
    m.mem_map(0x10026c000,0x2000);m.mem_write(0x10026c000,data[0x26c000:0x26e000])
    m.mem_map(0x10152c000,0x1000)
    base=0x200000000;m.mem_map(base,0x200000)
    stack=base+0x1f0000;stop=base+0x1ff000
    def unique(uc,pc,size,user):
        uc.reg_write(UC_ARM64_REG_X0,1)
        uc.reg_write(UC_ARM64_REG_PC,uc.reg_read(UC_ARM64_REG_LR))
    m.hook_add(UC_HOOK_CODE,unique,begin=0x10152cf08,end=0x10152cf08)
    count=0
    for bits in range(65536):
        if bits&0x7c00==0x7c00:continue
        m.reg_write(UC_ARM64_REG_W0,bits);m.reg_write(UC_ARM64_REG_LR,stop)
        m.emu_start(0x10026d028,stop,count=100)
        assert m.reg_read(UC_ARM64_REG_PC)==stop
        expected=struct.unpack('<I',struct.pack('<f',struct.unpack('<e',struct.pack('<H',bits))[0]))[0]
        assert m.reg_read(UC_ARM64_REG_S0)==expected,bits
        count+=1
    rows=[];source=base;array=base+0x40000;holder=base+0x180000
    for path in sorted((bundle/'photoStyleLUT/S5M2').glob('*.bin')):
        table=read_psl1(path)
        if table.kind==0:continue
        # Preallocate uniquely owned Swift Float array; runtime ownership is
        # supplied, while conversion, traversal and stores execute unchanged.
        m.mem_write(source,path.read_bytes()[88:])
        n=table.size**3
        m.mem_write(array+16,struct.pack('<2Q',n*4,n*8))
        m.mem_write(holder,struct.pack('<Q',array))
        for reg,value in ((UC_ARM64_REG_X0,source),(UC_ARM64_REG_X2,n),(UC_ARM64_REG_X3,holder),(UC_ARM64_REG_X21,0),(UC_ARM64_REG_SP,stack),(UC_ARM64_REG_LR,stop)):
            m.reg_write(reg,value)
        m.emu_start(0x10026c614,stop,count=15000000)
        assert m.reg_read(UC_ARM64_REG_PC)==stop
        actual=bytes(m.mem_read(array+32,n*16))
        expected=b''.join(struct.pack('<4f',*table.values[i:i+3],0.) for i in range(0,len(table.values),3))
        assert actual==expected,path
        rows.append(dict(file=path.name,entries=n,sha256=hashlib.sha256(path.read_bytes()).hexdigest()))
    report=dict(scope=__doc__,application_sha256=digest,finite_half_cases=count,cube_files=len(rows),cube_entries=sum(r['entries'] for r in rows),passed=True,cases=rows,excluded='Foundation file I/O and complete Swift object lifecycle; header interpretation separately statically traced')
    args.report.write_text(json.dumps(report,indent=2)+'\n');print(json.dumps({k:v for k,v in report.items() if k!='cases'},indent=2))


if __name__=='__main__':main()
