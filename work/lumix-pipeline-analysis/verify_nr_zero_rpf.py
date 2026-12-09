"""RPF level zero: original calibration outputs and GPU threshold assembly.

Full resolution only. Original C++ calculation supplies four outputs; original
host threshold arithmetic executes with Swift access/min and powf supplied.
"""
import argparse,itertools,json,struct
from pathlib import Path
from unicorn.arm64_const import *
from verify_nr_parameters import OriginalNR
from verify_nr_gain_threshold import OriginalThreshold
from reference_nr_parameters import calculate_nr_parameters,nr_luminance_gains,nr_zero_rpf_parameters


class OriginalRPF(OriginalThreshold):
    def hook(self,m,pc,size,user):
        if pc==0x2e2214 and m.reg_read(UC_ARM64_REG_LR)==0x2a4480:
            values=[struct.unpack('<f',m.mem_read(m.reg_read(r),4))[0] for r in (UC_ARM64_REG_X0,UC_ARM64_REG_X1)]
            m.mem_write(m.reg_read(UC_ARM64_REG_X8),struct.pack('<f',min(values)))
            m.reg_write(UC_ARM64_REG_PC,m.reg_read(UC_ARM64_REG_LR));return
        super().hook(m,pc,size,user)

    def parameters(self,gamma,maximum):
        m=self.m;m.mem_write(self.stack,bytes(0x2000))
        m.reg_write(UC_ARM64_REG_SP,self.stack);m.reg_write(UC_ARM64_REG_X29,self.stack+0x1800)
        m.reg_write(UC_ARM64_REG_X20,self.obj);m.reg_write(UC_ARM64_REG_W8,maximum)
        for off,fmt,v in ((0x768,'Q',self.obj),(0x80c,'i',maximum)):
            m.mem_write(self.stack+off,struct.pack('<'+fmt,v))
        m.mem_write(self.stack+0x628,struct.pack('<3f',*nr_luminance_gains()))
        for off,v in ((0xbc,gamma),(0xfc,.8),(0x10c,.2),(0x110,.2)):
            m.mem_write(self.obj+off,struct.pack('<f',v))
        self.run(0x2a43c8,0x2a4c00)
        return tuple(struct.unpack('<i',m.mem_read(self.stack+off,4))[0] for off in (0x638,0x4b4,0x324))


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--report',type=Path,required=True);args=parser.parse_args()
    calc=OriginalNR();host=OriginalRPF();count=0
    for iso,level,maximum in itertools.product((125,800,6400,25600),(0,50,150),(4095,16383)):
        calc.calculate(iso,level,0)
        assert bytes(calc.m.mem_read(calc.out+60,16))==struct.pack('<fiff',.8,1,.2,.2)
        gamma=calculate_nr_parameters(iso,level,0)['GammaL']
        result=nr_zero_rpf_parameters(gamma,pixel_max=maximum)
        assert host.parameters(gamma,maximum)==tuple(result[k] for k in ('limit','over_rpf','over_hlpf'))
        count+=1
    report=dict(scope=__doc__,framework_sha256=calc.digest,cases=count,passed=True,byte_exact=True)
    args.report.write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report,indent=2))


if __name__=='__main__':main()
