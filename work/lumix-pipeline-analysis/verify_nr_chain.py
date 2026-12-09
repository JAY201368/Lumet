"""Complete six-kernel NR chain under explicit parameters; not host-default parity."""
import argparse,hashlib,itertools,json,struct,subprocess,tempfile
from pathlib import Path
import numpy as np
from reference_nr_parameters import (calculate_nr_parameters, nr_gaussian_weights,
    pack_directional_parameters, pack_second_parameters, pack_fifth_parameters,
    nr_luminance_gains, nr_abs_threshold)


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--report',type=Path,required=True);p.add_argument('--host-parameters',action='store_true');args=p.parse_args()
    here=Path(__file__).parent;lib=Path('/Applications/LUMIX Lab.app/Wrapper/LUMIXLab.app/Frameworks/TECHOR_FilterKit.framework/default.metallib')
    digest=hashlib.sha256(lib.read_bytes()).hexdigest();rng=np.random.default_rng(20261101);jobs=[];cases=[]
    assert digest==json.loads((here/'metal-ir-inventory.json').read_text())['library_sha256']
    stages=(('first','nrFirstProcess','recoveredNRFirst',7),('second','nrSecondProcess','recoveredNRSecond',11),('hlpf','nrSecondHLPFProcess','recoveredNRHLPF',10),('third','nrThirdProcess','recoveredNRThird',10),('fourth','nrFourthProcess','recoveredNRFourth',12),('fifth','nrFifthProcess','recoveredNRFifth',3))
    with tempfile.TemporaryDirectory(prefix='zf2lumix-nr-full-') as d:
        root=Path(d);(root/'unused').write_bytes(struct.pack('<f',4095))
        weights=np.array([np.exp(-(x*x+y*y)/2) for y in (-1,0,1) for x in (-1,0,1)],dtype='<f4');weights.tofile(root/'weights')
        for w,h,pattern in ((1,1,'black'),(2,3,'white'),(17,13,'random'),(32,24,'smooth')):
            a=rng.integers(0,4096,(h,w,3),dtype=np.uint16)
            if pattern=='black':a[:]=0
            if pattern=='white':a[:]=4095
            if pattern=='smooth':a=(np.full((h,w,3),2048)+rng.integers(-50,51,(h,w,3))).astype(np.uint16)
            source=f'in{w}';a.astype('<u2').tofile(root/source);(root/f'size{w}').write_bytes(struct.pack('<2I',w,h))
            settings = itertools.product((.5,1.,2.),(0,3),(0,3),(0,1),(0,3))
            if args.host_parameters:
                settings = [(iso,level,0,1,0) for iso,level in itertools.product((125,800,6400),(10,50))]
            for gamma,sizeL,sizeC,chroma,absSize in settings:
                name=f'case{len(cases)}'
                (root/(name+'first')).write_bytes(struct.pack('<5f2i',4095,.114,.587,.299,gamma,3,500))
                (root/(name+'second')).write_bytes(struct.pack('<f8i',4095,3,5,1,3,chroma,3,2,2))
                (root/(name+'direction')).write_bytes(struct.pack('<f11i2f',4095,200,128,6,1,2,200,128,chroma,6,1,2,1.,1.))
                (root/(name+'fifth')).write_bytes(struct.pack('<2f5i2f',4095,gamma,absSize,400,sizeL,chroma,sizeC,-.228,-.598))
                weights_l=weights_c='weights'
                if args.host_parameters:
                    iso,level=gamma,sizeL
                    host=calculate_nr_parameters(iso,level,level)
                    gamma=host['GammaL'];absSize=host['SizeAvgAbsDiffL']
                    sizeL,wl=nr_gaussian_weights(host['LPFSigma4L'])
                    sizeC,wc=nr_gaussian_weights(host['LPFSigma4C'])
                    weights_l=name+'weightsL';weights_c=name+'weightsC'
                    np.asarray(wl,dtype='<f4').tofile(root/weights_l)
                    np.asarray(wc,dtype='<f4').tofile(root/weights_c)
                    (root/(name+'first')).write_bytes(struct.pack('<5f2i',4095,*nr_luminance_gains(),gamma,0,500))
                    (root/(name+'second')).write_bytes(pack_second_parameters(pixel_max=4095,side_l=sizeL,side_c=sizeC,chroma_enabled=chroma,rpf_sizes=(0,0,0),over_rpf=0,over_hlpf=0))
                    third,fourth=pack_directional_parameters(host,chroma_enabled=chroma)
                    (root/(name+'third')).write_bytes(third);(root/(name+'fourth')).write_bytes(fourth)
                    (root/(name+'fifth')).write_bytes(pack_fifth_parameters(pixel_max=4095,gamma=gamma,abs_size=absSize,abs_max=nr_abs_threshold(host),side_l=sizeL,side_c=sizeC,chroma_enabled=chroma,cb_gain=-.228,cr_gain=-.598))
                for independent in (False,True):
                    previous=source
                    for stage,original,recovered,channels in stages:
                        params='unused' if stage=='hlpf' else name+('direction' if stage in ('third','fourth') and not args.host_parameters else stage)
                        buffers=[previous,'',params]
                        if stage in ('second','fifth'):buffers+=[weights_l,weights_c]
                        buffers+=[f'size{w}'];output=name+str(independent)+stage
                        jobs.append(dict(name=output,kernel=recovered if independent else original,buffers=buffers,output=output,outputBytes=w*h*channels*2,pixels=w*h,gridWidth=w,gridHeight=h));previous=output
                output=name+'isolatedFifth'
                jobs.append(dict(name=output,kernel='recoveredNRFifth',buffers=[name+'Falsefourth','',name+'fifth',weights_l,weights_c,f'size{w}'],output=output,outputBytes=w*h*6,pixels=w*h,gridWidth=w,gridHeight=h))
                cases.append((name,w*h,gamma,sizeL,sizeC,chroma,absSize,pattern))
        (root/'jobs.json').write_text(json.dumps(jobs));exe=root/'oracle'
        subprocess.run(['swiftc',str(here/'metal_oracle.swift'),'-o',str(exe)],check=True,capture_output=True)
        run=subprocess.run([str(exe),str(lib),str(root),str(here/'reference_nr.metal')],capture_output=True,text=True)
        if run.returncode:raise RuntimeError(run.stderr)
        rows=[]
        for name,count,gamma,sizeL,sizeC,chroma,absSize,pattern in cases:
            errors={}
            for stage,_,__,channels in stages:
                a=np.fromfile(root/(name+'False'+stage),dtype='<u2').reshape(-1,channels).astype(np.int32)
                b=np.fromfile(root/(name+'True'+stage),dtype='<u2').reshape(-1,channels).astype(np.int32)
                signed=() if stage=='fifth' else (4,5,*((8,9) if channels>=10 else ()),*(range(10,channels) if stage=='fourth' else ()))
                for c in signed:
                    a[:,c]=np.where(a[:,c]>=32768,a[:,c]-65536,a[:,c]);b[:,c]=np.where(b[:,c]>=32768,b[:,c]-65536,b[:,c])
                errors[stage]=int(np.abs(a-b).max())
            aa=np.fromfile(root/(name+'Falsefifth'),dtype='<u2').astype(np.int32)
            bb=np.fromfile(root/(name+'isolatedFifth'),dtype='<u2').astype(np.int32)
            errors['isolated_fifth']=int(np.abs(aa-bb).max())
            rows.append(dict(case=name,pixels=count,gamma=gamma,sizeL=sizeL,sizeC=sizeC,chroma=chroma,absSize=absSize,pattern=pattern,errors=errors))
    report=dict(scope=__doc__,host_parameter_mode=args.host_parameters,host_scope='Model-9 explicit levels, Gaussian weights, distinct directional buffers; forward gains and absMax; inverse gains and disabled RPF remain explicit, not phone defaults' if args.host_parameters else None,library_sha256=digest,jobs=len(jobs),chains=len(rows),pixels=sum(r['pixels'] for r in rows),max_error=max(max(r['errors'].values()) for r in rows),cases=rows,tolerance=1)
    report['passed']=report['max_error']<=1
    args.report.write_text(json.dumps(report,indent=2)+'\n');print(json.dumps({k:v for k,v in report.items() if k!='cases'}))
    if not report['passed']:raise SystemExit(1)


if __name__=='__main__':main()
