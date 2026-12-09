"""Verify original third/fourth buffer assembly; omit Metal/Swift enum allocation.

Both threshold rounding routes use FloatingPointRoundingRule.up (GOT 0x390910).
Run the selected original frintp instructions, excluding only enum dispatch/cleanup.
"""
import argparse,itertools,json,struct
from pathlib import Path
from unicorn import UC_HOOK_CODE
from unicorn.arm64_const import *
from verify_nr_parameters import OriginalNR
from reference_nr_parameters import calculate_nr_parameters,pack_directional_parameters


class OriginalDirectional(OriginalNR):
    def hook(self,m,pc,size,user):
        x0=m.reg_read(UC_ARM64_REG_X0)
        if pc in (0x2e2958,0x2e29d0,0x253b30):pass
        elif pc==0x2e2718:
            m.mem_write(x0,bytes(m.mem_read(m.reg_read(UC_ARM64_REG_X1),m.reg_read(UC_ARM64_REG_X2))))
        elif pc==0x2e1f38:
            v=struct.unpack('<i',m.mem_read(x0,4))[0]
            m.reg_write(UC_ARM64_REG_S0,struct.unpack('<I',struct.pack('<f',v))[0])
        elif pc in (0x2e2214,0x2e2208):
            # Integer min/max specializations; UInt values here remain <2^31.
            v=[struct.unpack('<i',m.mem_read(m.reg_read(r),4))[0] for r in (UC_ARM64_REG_X0,UC_ARM64_REG_X1)]
            m.mem_write(m.reg_read(UC_ARM64_REG_X8),struct.pack('<i',(min if pc==0x2e2214 else max)(v)))
        elif 0x2e1e00<=pc<0x2e2c00:raise RuntimeError(f'Unexpected external {pc:x}')
        else:return
        m.reg_write(UC_ARM64_REG_PC,m.reg_read(UC_ARM64_REG_LR))

    def pack(self,p,maximum,chroma):
        m=self.m;frame=self.obj+0x5000
        m.mem_write(frame,bytes(0x1000));m.reg_write(UC_ARM64_REG_X19,frame)
        m.reg_write(UC_ARM64_REG_X29,self.stack+0x1000);m.reg_write(UC_ARM64_REG_SP,self.stack)
        for offset,fmt,value in ((0x708,'Q',self.obj),(0x794,'i',maximum),(0x798,'f',p['NRTL']),
                                (0x79c,'i',p['SizeL']),(0x7a0,'f',p['LPFSigma4L']),
                                (0x7a4,'i',p['RetryMaxL']),(0x7a8,'f',p['NRTC']),
                                (0x7ac,'i',p['SizeC']),(0x7b0,'f',p['LPFSigma4C']),(0x7b4,'i',p['RetryMaxC'])):
            m.mem_write(frame+offset,struct.pack('<'+fmt,value))
        for offset,fmt,value in ((0xc8,'i',p['SizeL']),(0xe0,'i',p['SizeC']),
                                (0xd0,'f',p['SumFactMinL']),(0xe8,'f',p['SumFactMinC']),(0xdc,'i',chroma)):
            m.mem_write(self.obj+offset,struct.pack('<'+fmt,value))
        spans=((0x29abf8,0x29b2bc),(0x29b2c8,0x29b2d8),(0x29b42c,0x29b438),
               (0x29b480,0x29b488),(0x29b494,0x29b670),(0x29b67c,0x29b68c),
               (0x29b7c8,0x29b7d4),(0x29b818,0x29b820),(0x29b824,0x29bed4))
        for start,end in spans:
            m.emu_start(start,end,count=100000)
            assert m.reg_read(UC_ARM64_REG_PC)==end
        return bytes(m.mem_read(frame+0x950,56)),bytes(m.mem_read(frame+0x914,56))


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--report',type=Path,required=True);args=parser.parse_args()
    original=OriginalDirectional();count=0
    for iso,level,resolution,maximum,chroma in itertools.product((125,800,6400,25600),(0,50,150),(1,2),(4095,16383),(0,1)):
        p=calculate_nr_parameters(iso,level,level,resolution=resolution)
        actual=original.pack(p,maximum,chroma);expected=pack_directional_parameters(p,pixel_max=maximum,chroma_enabled=chroma)
        assert actual==expected,(iso,level,resolution,maximum,chroma,[struct.unpack('<f11i2f',v) for v in actual],[struct.unpack('<f11i2f',v) for v in expected])
        count+=1
    report=dict(scope=__doc__,framework_sha256=original.digest,cases=count,buffers_per_case=2,byte_exact=True,passed=True)
    args.report.write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report,indent=2))


if __name__=='__main__':main()
