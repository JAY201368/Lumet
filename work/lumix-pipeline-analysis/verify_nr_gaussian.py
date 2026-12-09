"""Verify positive-sigma NR Gaussian size, weight and normalization arithmetic.

Execute original size helper and original per-element arithmetic slices; supply
Swift scalar conversions and system pow only. Swift array iteration/allocation
is replaced with explicit row-major iteration; no Metal or UI routing covered.
"""
import argparse, json, math, struct
from pathlib import Path
from unicorn.arm64_const import *
from verify_nr_parameters import OriginalNR
from reference_nr_parameters import nr_gaussian_weights, f32


class OriginalGaussian(OriginalNR):
    def scalar(self, reg, fmt):
        return struct.unpack('<'+fmt, self.m.reg_read(reg).to_bytes(struct.calcsize(fmt),'little'))[0]

    def setscalar(self, reg, fmt, value):
        self.m.reg_write(reg,int.from_bytes(struct.pack('<'+fmt,value),'little'))

    def hook(self,m,pc,size,user):
        if pc==0x253b30: pass
        elif pc==0x2e1efc:
            self.setscalar(UC_ARM64_REG_D0,'d',struct.unpack('<i',m.mem_read(m.reg_read(UC_ARM64_REG_X0),4))[0])
        elif pc==0x2e1ef0:
            self.setscalar(UC_ARM64_REG_D0,'d',self.scalar(UC_ARM64_REG_S0,'f'))
        elif pc==0x2e1f2c:
            self.setscalar(UC_ARM64_REG_S0,'f',self.scalar(UC_ARM64_REG_D0,'d'))
        elif pc==0x2e27fc:
            self.setscalar(UC_ARM64_REG_D0,'d',math.pow(self.scalar(UC_ARM64_REG_D0,'d'),self.scalar(UC_ARM64_REG_D1,'d')))
        elif 0x2e1e00<=pc<0x2e2c00: raise RuntimeError(f'Unexpected external {pc:x}')
        else:return
        m.reg_write(UC_ARM64_REG_PC,m.reg_read(UC_ARM64_REG_LR))

    def run(self,start,end):
        self.m.emu_start(start,end,count=100000)
        assert self.m.reg_read(UC_ARM64_REG_PC)==end

    def weights(self,sigma):
        m=self.m
        m.reg_write(UC_ARM64_REG_SP,self.stack)
        m.reg_write(UC_ARM64_REG_LR,0x500000)
        m.reg_write(UC_ARM64_REG_W0,0)
        for reg,v in ((UC_ARM64_REG_D0,f32(sigma)),(UC_ARM64_REG_D1,1e-10),(UC_ARM64_REG_D2,math.e)):
            self.setscalar(reg,'d',v)
        self.run(0x28e864,0x500000)
        side=m.reg_read(UC_ARM64_REG_W0)
        frame=self.stack+0x1000
        m.reg_write(UC_ARM64_REG_X29,frame)
        m.mem_write(frame-0x158,struct.pack('<f',sigma))
        self.run(0x28f3e0,0x28f3fc)
        factor=self.scalar(UC_ARM64_REG_D0,'d')
        weights=[]
        for y in range(side):
            for x in range(side):
                m.mem_write(frame-0x168,struct.pack('<d',factor))
                m.mem_write(frame-0x1e0,struct.pack('<d',float((y-side//2)**2)))
                m.mem_write(frame-0x218,struct.pack('<d',float(x-side//2)))
                self.run(0x28f8f4,0x28f954)
                weights.append(self.scalar(UC_ARM64_REG_S0,'f'))
        total=0.
        m.reg_write(UC_ARM64_REG_X0,self.out)
        m.reg_write(UC_ARM64_REG_X1,self.out+4)
        m.reg_write(UC_ARM64_REG_X8,self.out+8)
        for v in weights:
            m.mem_write(self.out,struct.pack('<2f',total,v))
            self.run(0x28fbac,0x28fbd0)
            # Slice includes stack adjustment; restore before next call.
            m.reg_write(UC_ARM64_REG_SP,self.stack)
            total=struct.unpack('<f',m.mem_read(self.out+8,4))[0]
        normalized=[]
        for v in weights:
            m.mem_write(self.out,struct.pack('<2f',v,total))
            self.run(0x28fbd8,0x28fc00)
            m.reg_write(UC_ARM64_REG_SP,self.stack)
            normalized.append(struct.unpack('<f',m.mem_read(self.out+8,4))[0])
        return side,normalized


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report',type=Path,required=True);args=parser.parse_args()
    original=OriginalGaussian();count=0;elements=0
    for sigma in (.01,.05,.1,.165,.33,.39,.5,.78,1.,1.568,2.,3.,4.):
        actual=original.weights(sigma);expected=nr_gaussian_weights(sigma)
        assert actual==expected,(sigma,actual[0],expected[0],max(abs(a-b) for a,b in zip(actual[1],expected[1])))
        count+=1;elements+=len(actual[1])
    report=dict(scope=__doc__,framework_sha256=original.digest,cases=count,weights=elements,byte_exact=True,passed=True)
    args.report.write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report,indent=2))


if __name__=='__main__':main()
