"""Verify fixed forward gains and host luminance/absMax threshold arithmetic.

Runs original gain construction, threshold helper and final threshold assembly.
Inverse matrix, RPF and UI routing remain outside this check.
"""
import argparse,ctypes,itertools,json,struct
from pathlib import Path
from unicorn.arm64_const import *
from verify_nr_directional_host import OriginalDirectional
from reference_nr_parameters import (calculate_nr_parameters,nr_luminance_gains,
                                    nr_encoded_luminance,nr_abs_threshold)


class OriginalThreshold(OriginalDirectional):
    def hook(self,m,pc,size,user):
        if pc==0x2e2730:
            m.mem_write(m.reg_read(UC_ARM64_REG_X0),bytes([m.reg_read(UC_ARM64_REG_W1)&255])*m.reg_read(UC_ARM64_REG_X2))
        elif pc==0x2e1f20:pass
        elif pc==0x2e2808:
            powf=ctypes.CDLL(None).powf;powf.argtypes=[ctypes.c_float,ctypes.c_float];powf.restype=ctypes.c_float
            values=[struct.unpack('<f',m.reg_read(r).to_bytes(4,'little'))[0] for r in (UC_ARM64_REG_S0,UC_ARM64_REG_S1)]
            m.reg_write(UC_ARM64_REG_S0,int.from_bytes(struct.pack('<f',powf(*values)),'little'))
        else:return super().hook(m,pc,size,user)
        m.reg_write(UC_ARM64_REG_PC,m.reg_read(UC_ARM64_REG_LR))

    def run(self,start,end):
        self.m.emu_start(start,end,count=100000)
        assert self.m.reg_read(UC_ARM64_REG_PC)==end

    def gains(self,wb):
        m=self.m;m.reg_write(UC_ARM64_REG_SP,self.stack);m.reg_write(UC_ARM64_REG_X29,self.stack+0x10a0)
        for r,v in zip((UC_ARM64_REG_S0,UC_ARM64_REG_S1),wb):m.reg_write(r,int.from_bytes(struct.pack('<f',v),'little'))
        self.run(0x2a3c6c,0x2a4084)
        return struct.unpack('<3f',m.mem_read(self.stack+0x6d0,12))

    def luminance(self,bgr,maximum,gamma):
        m=self.m;m.reg_write(UC_ARM64_REG_SP,self.stack);m.reg_write(UC_ARM64_REG_LR,0x500000)
        m.reg_write(UC_ARM64_REG_W0,maximum)
        for i,v in enumerate((*bgr,*nr_luminance_gains(),gamma)):
            m.reg_write(UC_ARM64_REG_S0+i,int.from_bytes(struct.pack('<f',v),'little'))
        self.run(0x2a1e38,0x500000)
        return m.reg_read(UC_ARM64_REG_W0)

    def threshold(self,p,maximum):
        m=self.m;m.mem_write(self.stack,bytes(0x2000))
        m.reg_write(UC_ARM64_REG_SP,self.stack);m.reg_write(UC_ARM64_REG_X29,self.stack+0x1800)
        m.reg_write(UC_ARM64_REG_X20,self.obj)
        for offset,fmt,v in ((0x768,'Q',self.obj),(0x80c,'i',maximum),(0x4a0,'Q',2)):
            m.mem_write(self.stack+offset,struct.pack('<'+fmt,v))
        m.mem_write(self.stack+0x628,struct.pack('<3f',*nr_luminance_gains()))
        for offset,fmt,v in ((0xbc,'f',p['GammaL']),(0xf0,'f',p['DiffLPFT']),(0xf4,'i',p['SizeAvgAbsDiffL'])):
            m.mem_write(self.obj+offset,struct.pack('<'+fmt,v))
        self.run(0x2a55fc,0x2a58f4)
        return struct.unpack('<i',m.mem_read(self.stack+0x164,4))[0]


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--report',type=Path,required=True);args=parser.parse_args()
    original=OriginalThreshold()
    for wb in ((1,1),(1.4140625,3.8203125),(2.296875,1.37890625)):
        assert original.gains(wb)==nr_luminance_gains()
    count=0
    for maximum,gamma,fractions in itertools.product((4095,16383),(.5,1.,2.144,4.),((0,0,0),(1,1,1),(.001,.002,.003),(.2,.4,.7))):
        bgr=tuple(maximum*f for f in fractions)
        assert original.luminance(bgr,maximum,gamma)==nr_encoded_luminance(bgr,pixel_max=maximum,gamma=gamma)
        count+=1
    threshold_count=0
    for iso,level,maximum in itertools.product((125,800,6400,25600),(0,50,150),(4095,16383)):
        p=calculate_nr_parameters(iso,level,level)
        assert original.threshold(p,maximum)==nr_abs_threshold(p,pixel_max=maximum)
        threshold_count+=1
    report=dict(scope=__doc__,framework_sha256=original.digest,gain_cases=3,luminance_cases=count,threshold_cases=threshold_count,byte_exact=True,passed=True)
    args.report.write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report,indent=2))


if __name__=='__main__':main()
