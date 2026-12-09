"""Execute original ARM64 selector/WB/mixing instruction slices under Unicorn.

Only controlled in-memory states are tested. No RAW parsing, full framework
loading, signing changes, or algorithm hooks are used. memcpy is supplied for
mixing endpoint copies. Function prologues/epilogues and OS stack guard are
outside the selected execution ranges, not patched in the installed file.
"""
import argparse
import hashlib
import json
from pathlib import Path
import struct
import unicorn
from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM, UC_HOOK_CODE
from unicorn.arm64_const import *
from reference_raw_state import s5m2_style_policy, s5m2_wb_outputs, s5m2_brightness_state, PRELUT_ADDRESSES

BUNDLE=Path('/Applications/LUMIX Lab.app/Wrapper/LUMIXLab.app')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--bundle',type=Path,default=BUNDLE)
    parser.add_argument('--report',type=Path,required=True)
    args=parser.parse_args()
    binary=args.bundle/'Frameworks/TECHOR_FilterKit.framework/TECHOR_FilterKit'
    data=binary.read_bytes()
    expected=json.loads(Path(__file__).with_name('installed-3.1.0-report.json').read_text())['filter_binary']['sha256']
    digest=hashlib.sha256(data).hexdigest()
    if digest!=expected: raise ValueError('Framework changed: offsets must be re-audited')
    # Audited __TEXT is VM 0/file offset 0; use only code/constant pages.
    machine=Uc(UC_ARCH_ARM64,UC_MODE_ARM)
    machine.mem_map(0,0x390000);machine.mem_write(0,data[:0x390000])
    # Additional read-only data constant used by ceil adjustment.
    machine.mem_map(0x3b8000,0x1000);machine.mem_write(0x3b8000,data[0x3b8000:0x3b9000])
    obj=0x10000000;machine.mem_map(obj,0x20000);stack=obj+0x1f000
    low=obj+0x10000;high=low+0x100;out=high+0x100;valid=out+0x100;clip=valid+8;gain=clip+8
    machine.mem_write(low,struct.pack('<32f',*([0.0]*32)))
    machine.mem_write(high,struct.pack('<32f',*([1.0]*32)))
    def setregs(pairs):
        for reg,val in pairs: machine.reg_write(reg,val)
    def write(address,fmt,*values): machine.mem_write(address,struct.pack(fmt,*values))
    def read(address,fmt): return struct.unpack(fmt,machine.mem_read(address,struct.calcsize(fmt)))
    def hook(uc,pc,size,_):
        if pc==0x2e2718:
            uc.mem_write(uc.reg_read(UC_ARM64_REG_X0),bytes(uc.mem_read(uc.reg_read(UC_ARM64_REG_X1),uc.reg_read(UC_ARM64_REG_X2))))
            uc.reg_write(UC_ARM64_REG_PC,uc.reg_read(UC_ARM64_REG_LR))
    machine.hook_add(UC_HOOK_CODE,hook,begin=0x2e2718,end=0x2e2718)
    def run(start,end):
        machine.emu_start(start,end,count=20000)
        if machine.reg_read(UC_ARM64_REG_PC)!=end: raise AssertionError('Instruction limit hit')
    selectors=0;wb_cases=0;mix_cases=0;rows=[]
    isos=(49,50,51,63,64,65,79,80,81,99,100,101,125,160,200,319,320,321,400,500,640,800,1600)
    for source in range(28):
        for iso in isos:
            write(obj+0x2e5c,'<I',100);write(obj+0x44c8,'<I',iso);write(obj+0x44e0,'<I',source)
            for target in range(1,26):
                write(obj+0x44d2,'<6H',384,256,512,256,128,128)
                setregs([(UC_ARM64_REG_X0,obj),(UC_ARM64_REG_X1,target),(UC_ARM64_REG_X2,low),(UC_ARM64_REG_X3,2),
                         (UC_ARM64_REG_X4,high),(UC_ARM64_REG_X5,2),(UC_ARM64_REG_X6,out),
                         (UC_ARM64_REG_X19,valid),(UC_ARM64_REG_X20,target),(UC_ARM64_REG_X21,obj),
                         (UC_ARM64_REG_X22,clip),(UC_ARM64_REG_X24,gain),(UC_ARM64_REG_SP,stack)])
                run(0x1c3630,0x1c3b50)
                policy=s5m2_style_policy(iso,source,target)
                assert machine.reg_read(UC_ARM64_REG_X8)==PRELUT_ADDRESSES.get(policy['prelut_iso_name'],0)
                assert machine.reg_read(UC_ARM64_REG_X9)==int(policy['prelut_iso_name'] is None)
                assert policy['valid_tone_correct']==int(machine.reg_read(UC_ARM64_REG_X8)!=0) # flag is set after curve generation
                assert read(clip,'<I')[0]==policy['vlog_clip']
                assert read(gain,'<f')[0]==policy['photo_style_change_gain']
                assert read(out,'<32f')==tuple([.5]*32)
                selectors+=1
            # Enter S5M2 WB branch after virtual ISO getter; stop after four outputs.
            for levels in ((588,256,353),(526,256,415),(700,512,400)):
                r,g,b=levels
                double_bits=lambda x:struct.unpack('<Q',struct.pack('<d',x))[0]
                setregs([(UC_ARM64_REG_X25,obj),(UC_ARM64_REG_W0,iso),(UC_ARM64_REG_W28,r),(UC_ARM64_REG_W27,g),(UC_ARM64_REG_W26,b),
                         (UC_ARM64_REG_D8,double_bits(1.0)),(UC_ARM64_REG_D9,double_bits(g/256)),
                         (UC_ARM64_REG_X22,out),(UC_ARM64_REG_X21,out+8),(UC_ARM64_REG_X20,out+16),(UC_ARM64_REG_X19,out+24)])
                run(0x1c0650,0x1c09b8)
                expected_wb=s5m2_wb_outputs(iso,source,levels)
                assert read(out,'<4d')==expected_wb,(iso,source,read(out,'<4d'),expected_wb)
                wb_cases+=1
    # Execute the complete internal mixing function for both copy branches and interior.
    for p in (0,255,256,257,384,511,512,513,1125,65535):
        write(obj+0x44d2,'<6H',p,256,512,256,(p-256)&65535,(512-p)&65535)
        setregs([(UC_ARM64_REG_X0,obj),(UC_ARM64_REG_X1,low),(UC_ARM64_REG_X2,2),(UC_ARM64_REG_X3,high),
                 (UC_ARM64_REG_X4,2),(UC_ARM64_REG_X5,out),(UC_ARM64_REG_LR,0x500000),(UC_ARM64_REG_SP,stack)])
        run(0x1c3534,0x500000)
        expected_mix=max(0,min(1,(p-256)/256))
        assert read(out,'<32f')==tuple([expected_mix]*32)
        rows.append({'position':p,'high_weight':expected_mix});mix_cases+=1
    digital_cases = 0
    for levels in ((588,256,353),(526,256,415),(1,1,1),(65535,32767,255)):
        for gains in ((0,0,0),(256,256,256),(128,512,257),(1,255,511)):
            write(stack+0x64,'<3I',*levels)
            write(stack+8,'<I',gains[0]);write(stack+0x14,'<I',gains[1]);write(stack+0x10,'<I',gains[2])
            setregs([(UC_ARM64_REG_SP,stack)])
            run(0x1c03f0,0x1c045c)
            corrected=tuple(x*y//256 if y else x for x,y in zip(levels,gains))
            assert read(stack+0x64,'<3I')==corrected
            # Compare public model through the downstream WB ratios as well.
            if corrected[1]:
                assert s5m2_wb_outputs(800,0,levels,gains)==(corrected[0]/corrected[1],corrected[2]/corrected[1],1.0,corrected[1]/256)
            digital_cases+=1
    brightness_cases=0
    # Camera-100 jump table lands at 0x1c18e4; enter after the ISO getter.
    assert 0x1c1850+4*struct.unpack_from('<H',data,0x338354+2*(100-51))[0]==0x1c18e4
    for source in range(28):
        for iso in (50,100,199,200,640,800):
            for base in (.5,1.0,2.0,8.0):
                for maximum in (0,16383,65535):
                    write(obj+0x3908,'<3d',base,.98,1.0)
                    write(obj+0x3924,'<I',maximum)
                    setregs([(UC_ARM64_REG_X19,obj),(UC_ARM64_REG_W27,source),(UC_ARM64_REG_W0,iso)])
                    run(0x1c18f4,0x1c1b18)
                    factor,green,limit=s5m2_brightness_state(iso,source,base,.98,maximum)
                    assert read(obj+0x3918,'<d')[0]==factor
                    assert read(obj+0x3910,'<d')[0]==green
                    assert read(obj+0x3924,'<I')[0]==limit
                    brightness_cases+=1
    report={'framework_sha256':digest,'unicorn':unicorn.__version__,
            'scope':'Controlled instruction slices; not RAW decoding or a full framework run',
            'selector_cases':selectors,'wb_output_cases':wb_cases,'mix_cases':mix_cases,
            'digital_gain_cases':digital_cases,'brightness_cases':brightness_cases,
            'digital_gain_preprocessing':'Arithmetic slice after successful getter; version/tag parsing not executed',
            'mix_boundary_results':rows,'passed':True}
    args.report.write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report,indent=2))


if __name__=='__main__':main()
