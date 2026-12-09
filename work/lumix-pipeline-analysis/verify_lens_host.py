"""Execute original radial table generation with preallocated polyline storage."""
import argparse,hashlib,json,struct
from pathlib import Path
from unicorn import Uc,UC_ARCH_ARM64,UC_MODE_ARM,UC_HOOK_CODE
from unicorn.arm64_const import *
from reference_lens import distortion_rate


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--report',type=Path,required=True);args=p.parse_args()
    here=Path(__file__).parent
    binary=Path('/Applications/LUMIX Lab.app/Wrapper/LUMIXLab.app/Frameworks/TECHOR_FilterKit.framework/TECHOR_FilterKit')
    data=binary.read_bytes();digest=hashlib.sha256(data).hexdigest()
    assert digest==json.loads((here/'installed-3.1.0-report.json').read_text())['filter_binary']['sha256']
    m=Uc(UC_ARCH_ARM64,UC_MODE_ARM);m.mem_map(0,0x390000);m.mem_write(0,data[:0x390000])
    base=0x10000000;m.mem_map(base,0x30000);stack=base+0x10000;obj=base;out=base+0x20000;points=base+0x24000
    def construct(uc,pc,size,user):
        ptr=uc.reg_read(UC_ARM64_REG_X0)
        uc.mem_write(ptr,bytes(0x218));uc.mem_write(ptr+0x34,struct.pack('<I',uc.reg_read(UC_ARM64_REG_W21)));uc.mem_write(ptr+0x38,struct.pack('<Q',points));uc.mem_write(ptr+0x140,struct.pack('<i',-1))
        uc.reg_write(UC_ARM64_REG_PC,uc.reg_read(UC_ARM64_REG_LR))
    m.hook_add(UC_HOOK_CODE,construct,begin=0x2c8c0,end=0x2c8c0)
    coefficients=[(0,0,0,0),(-1354,-1547,287,-87),(-500,-100,0,0),(0,200,0,0)]
    # Also exercise coefficient sets actually present in all sample RW2 files.
    from inspect_raw_metadata import inspect
    for path in sorted((here.parent.parent/'Samples/rw2').glob('*/*.rw2')):
        tags=inspect(path)['root_ifd'];v=tags['0x0119 distortion_info']['value']
        vals=struct.unpack('<16h',bytes.fromhex(v['hex']))
        coefficients.append(tuple(vals[i] for i in (5,8,4,11)))
    rows=[]
    for coeff in coefficients:
        m.mem_write(obj+0x4392,struct.pack('<4h',*coeff))
        for reg,value in ((UC_ARM64_REG_X0,obj),(UC_ARM64_REG_X20,out),(UC_ARM64_REG_SP,stack)):
            m.reg_write(reg,value)
        try:m.emu_start(0x1c26d0,0x1c27e8,count=2000000)
        except Exception:
            print(hex(m.reg_read(UC_ARM64_REG_PC)));raise
        assert m.reg_read(UC_ARM64_REG_PC)==0x1c27e8
        actual=bytes(m.mem_read(out,404));expected=struct.pack('<101f',*distortion_rate(coeff))
        assert actual==expected,coeff
        rows.append(dict(coefficients=coeff,sha256=hashlib.sha256(actual).hexdigest()))
    report=dict(scope=__doc__,framework_sha256=digest,curves=len(rows),samples=len(rows)*101,passed=True,cases=rows)
    args.report.write_text(json.dumps(report,indent=2)+'\n');print(json.dumps({k:v for k,v in report.items() if k!='cases'}))


if __name__=='__main__':main()
