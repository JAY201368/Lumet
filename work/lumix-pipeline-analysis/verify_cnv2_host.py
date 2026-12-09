"""Execute original cnv2 host packing slices; not full Swift defaults."""
import argparse
import hashlib
import json
from pathlib import Path
import random
import struct
from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM
from unicorn.arm64_const import UC_ARM64_REG_SP, UC_ARM64_REG_PC, UC_ARM64_REG_X19, UC_ARM64_REG_X9


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--bundle',type=Path,default=Path('/Applications/LUMIX Lab.app/Wrapper/LUMIXLab.app'))
    p.add_argument('--report',type=Path,required=True)
    args=p.parse_args();here=Path(__file__).parent
    data=(args.bundle/'Frameworks/TECHOR_FilterKit.framework/TECHOR_FilterKit').read_bytes()
    digest=hashlib.sha256(data).hexdigest()
    assert digest==json.loads((here/'installed-3.1.0-report.json').read_text())['filter_binary']['sha256']
    m=Uc(UC_ARCH_ARM64,UC_MODE_ARM);m.mem_map(0,0x390000);m.mem_write(0,data[:0x390000])
    stack=0x10000000;m.mem_map(stack,0x10000);m.reg_write(UC_ARM64_REG_SP,stack)
    # Source stack slots preserved from function entry arguments, destination
    # offsets are from AIR's 352-byte cnv2ProcessParam metadata.
    fields=((0xb18,0,'f','brightness'),(0xb1c,4,'f','wb_r'),(0xb20,8,'f','wb_b'),
            (0xb28,12,'f','shading_factor'),(0xb2c,16,'f','shading_angle'),
            (0xb30,24,'f','natural_saturation'),(0xbac,44,'I','tone_valid'),
            (0xbbc,48,'I','vlog_clip'),(0xa5c,52,'I','colorspace'),(0xb94,56,'I','style_valid'),
            (0x8a4,60,'f','pixel_max_converted'),(0xa64,160,'I','hsl_valid'),
            (0xa68,164,'I','split_tone_valid'),(0xb34,168,'f','hsl_limit'),(0xa6c,172,'I','ycc_valid'))
    rng=random.Random(20261031)
    for _ in range(64):
        expected={}
        for src,dst,fmt,name in fields:
            value=rng.uniform(.1,10000) if fmt=='f' else rng.randrange(4096)
            packed=struct.pack('<'+fmt,value);m.mem_write(stack+src,packed);expected[dst]=packed
        m.mem_write(stack+0x13a0,b'\xa5'*352)
        for start,end in ((0x280904,0x280958),(0x280988,0x2809b4)):
            m.emu_start(start,end,count=1000)
            assert m.reg_read(UC_ARM64_REG_PC)==end
        for dst,packed in expected.items():assert bytes(m.mem_read(stack+0x13a0+dst,4))==packed,dst
    from reference_raw_state import relative_wb_for_cnv2
    m.reg_write(UC_ARM64_REG_X19,stack)
    for index in range(64):
        target=tuple(rng.uniform(.25,4) for _ in range(2))
        base=target if index%4==0 else tuple(rng.uniform(.25,4) for _ in range(2))
        for channel,(start,end,numerator,denominator,destination) in enumerate((
                (0x237260,0x23727c,0x8a0,0x898,0x31f0),
                (0x2372ac,0x2372bc,0x8c8,0x8c0,0x31e8))):
            m.mem_write(stack+numerator,struct.pack('<d',target[channel]))
            m.mem_write(stack+denominator,struct.pack('<d',base[channel]))
            m.emu_start(start,end,count=1000)
            assert m.reg_read(UC_ARM64_REG_PC)==end
            actual=struct.unpack('<d',m.mem_read(stack+destination,8))[0]
            expected=relative_wb_for_cnv2(target,base)[channel]
            assert struct.unpack('<f',struct.pack('<f',actual))[0]==expected
    obj=stack+0x8000
    m.mem_write(obj+0x68,b'\x01')
    m.mem_write(stack+0x130,struct.pack('<Q',obj))
    m.emu_start(0x1f8350,0x1f835c,count=100)
    assert bytes(m.mem_read(obj+0x68,1))==b'\x00'
    m.reg_write(UC_ARM64_REG_X9,obj)
    m.emu_start(0x1ffeb4,0x1ffebc,count=100)
    assert bytes(m.mem_read(obj+0x68,1))==b'\x01'
    report=dict(input_kind_flag_writes=2,relative_wb_cases=64,scope=__doc__,framework_sha256=digest,cases=64,fields_per_case=len(fields),passed=True,
                excluded=['Swift defaults/caller wiring','pixelMax integer-to-float conversion helper','matrices and saturation constructor'],
                mappings=[dict(source_stack=hex(s),destination_offset=d,type=t,name=n) for s,d,t,n in fields])
    args.report.write_text(json.dumps(report,indent=2)+'\n');print('64 ARM64 packing cases (15 fields) and 64 relative-WB cases plus 2 input-flag writes passed')


if __name__=='__main__':main()
