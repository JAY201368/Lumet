"""File LUT Metal vs independent CPU; two domains and independent strengths."""
import argparse,json,struct,subprocess,tempfile
from pathlib import Path
import numpy as np
from cube_lut import CubeLUT,apply_layers,metal_buffers,read_cube


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--report',type=Path,required=True);args=p.parse_args();here=Path(__file__).parent
    rng=np.random.default_rng(20261101)
    rgb=rng.integers(0,4096,(17,31,3),dtype=np.uint16);rgb[0,:3]=[[0,0,0],[4095,4095,4095],[4095,0,2048]]
    axis=np.linspace(0,1,33,dtype=np.float32);b,g,r=np.meshgrid(axis,axis,axis,indexing='ij')
    values=np.stack((r*r,1-g,b*.8+.1),axis=-1).reshape(-1,3)
    rows=[]
    with tempfile.TemporaryDirectory(prefix='zf2lumix-file-lut-') as directory:
        root=Path(directory)
        # Parse actual text, including non-default domains, before GPU packing.
        file=root/'test.cube';file.write_text('LUT_3D_SIZE 33\nDOMAIN_MIN -0.1 0.2 0\nDOMAIN_MAX 1.1 0.8 1\n'+'\n'.join(' '.join(map(str,row)) for row in values))
        first=read_cube(file)
        second=CubeLUT('second',values[:,[1,2,0]],(0.,0.,0.),(1.,1.,1.))
        jobs=[];cases=[]
        rgb[:,:,::-1].astype('<u2').tofile(root/'input');(root/'size').write_bytes(struct.pack('<2I',31,17))
        for a,b in ((0,0),(.37,0),(1,0),(0,.63),(.37,.63),(1,1)):
            layers=[(first,a),(second,b)];name=str(len(cases))
            params,lut1,lut2=metal_buffers(layers)
            for suffix,data in (('params',params),('first',lut1),('second',lut2)):(root/(name+suffix)).write_bytes(data)
            jobs.append(dict(name=name,kernel='recoveredFileLUT',buffers=['input','',name+'params','size',name+'first',name+'second'],output=name,outputBytes=rgb.size*2,pixels=31*17,gridWidth=31,gridHeight=17))
            cases.append((name,a,b,(apply_layers(rgb.astype(np.float32)/4095,layers)*np.float32(16383)).astype(np.uint16)))
        (root/'jobs.json').write_text(json.dumps(jobs));source=root/'reference.metal'
        source.write_text((here/'reference_color.metal').read_text()+'\n'+(here/'reference_lut.metal').read_text())
        exe=root/'runner';subprocess.run(['swiftc',str(here/'metal_oracle.swift'),'-o',str(exe)],check=True,capture_output=True)
        run=subprocess.run([str(exe),'-',str(root),str(source)],check=True,capture_output=True,text=True)
        for name,a,b,expected in cases:
            actual=np.fromfile(root/name,dtype='<u2').reshape(rgb.shape)[:,:,::-1]
            error=int(np.abs(actual.astype(np.int32)-expected.astype(np.int32)).max())
            rows.append(dict(strengths=[a,b],max_error=error))
    report=dict(scope=__doc__,cases=rows,pixels=31*17*len(rows),max_error=max(r['max_error'] for r in rows),tolerance=1,gpu=run.stdout.strip())
    report['passed']=report['max_error']<=1
    args.report.write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report,indent=2))
    if not report['passed']:raise SystemExit(1)


if __name__=='__main__':main()
