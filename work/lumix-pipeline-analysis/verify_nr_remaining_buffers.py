"""Verify second/fifth host buffer assembly for explicit upstream parameters.

Original Gaussian generation is separately verified. Skip allocation and Metal;
execute packing plus second-stage caller-maximum overwrite. UI routing, gain
matrix construction, RPF and absMax calculation are outside this check.
"""
import argparse,itertools,json,struct
from pathlib import Path
from unicorn.arm64_const import *
from verify_nr_directional_host import OriginalDirectional
from reference_nr_parameters import pack_second_parameters,pack_fifth_parameters


class OriginalBuffers(OriginalDirectional):
    def pack_buffer(self,stage,values):
        m=self.m;frame=self.stack
        m.mem_write(frame,bytes(0x2000))
        m.reg_write(UC_ARM64_REG_SP,frame)
        m.reg_write(UC_ARM64_REG_X29,frame+0x1000)
        def put(offset,fmt,value):m.mem_write(frame+offset,struct.pack('<'+fmt,value))
        if stage==2:
            offsets=((0x578,'Q',self.obj),(0x5c8,'i',values['pixel_max']),
                     (0x6fc,'i',values['side_l']),(0x6ec,'i',values['side_c']),
                     (0x5dc,'i',values['rpf_sizes'][0]),(0x5e0,'i',values['rpf_sizes'][1]),
                     (0x5e4,'i',values['rpf_sizes'][2]),(0x5e8,'i',values['over_rpf']),
                     (0x5ec,'i',values['over_hlpf']))
            start,end,out=0x292444,0x292510,0x6c8
        else:
            offsets=((0x538,'Q',self.obj),(0x588,'i',values['pixel_max']),
                     (0x594,'f',values['gamma']),(0x5a8,'i',values['abs_size']),
                     (0x5ac,'i',values['abs_max']),(0x6bc,'i',values['side_l']),
                     (0x6ac,'i',values['side_c']),(0x58c,'f',values['cb_gain']),
                     (0x590,'f',values['cr_gain']))
            start,end,out=0x29fdb0,0x29fe68,0x688
        for v in offsets:put(*v)
        m.mem_write(self.obj+0xdc,struct.pack('<i',values['chroma_enabled']))
        m.emu_start(start,end,count=100000)
        assert m.reg_read(UC_ARM64_REG_PC)==end
        return bytes(m.mem_read(frame+out,36))


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--report',type=Path,required=True);args=parser.parse_args()
    original=OriginalBuffers();count=0
    for maximum,side_l,side_c,chroma in itertools.product((4095,16383),(1,5,13),(1,9,19),(0,1)):
        common=dict(pixel_max=maximum,side_l=side_l,side_c=side_c,chroma_enabled=chroma)
        second=dict(**common,rpf_sizes=(5,3,1),over_rpf=32,over_hlpf=64)
        fifth=dict(**common,gamma=2.144,abs_size=4,abs_max=51,cb_gain=-.45,cr_gain=-.27)
        assert original.pack_buffer(2,second)==pack_second_parameters(**second)
        assert original.pack_buffer(5,fifth)==pack_fifth_parameters(**fifth)
        count+=1
    report=dict(scope=__doc__,framework_sha256=original.digest,cases=count,buffers_per_case=2,byte_exact=True,passed=True)
    args.report.write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report,indent=2))


if __name__=='__main__':main()
