"""Explicit neutral full-frame reconstruction against user-supplied phone JPGs.

No fitted color transform or registration warp is applied; NR is available for the audited normal RAW edit branch.
Installed photo-style data remain a runtime dependency, not bundled assets.
"""
import argparse
import hashlib
import json
import math
from pathlib import Path
import struct
import subprocess
import sys
import numpy as np
import rawpy
import cv2
from inspect_raw_metadata import inspect
from reference_frontend import f32, front_end_params, pack_params
from reference_raw_state import s5m2_wb_outputs
from reference_cnv2 import pack_neutral_params
from reference_style import read_psl1
from reference_lens import distortion_rate, pack_lens, aberration_rates
from reference_detail import sharpness_factor
from reference_chroma import normal_raw_chroma_params
from reference_nr_parameters import normal_raw_nr_buffers
from cube_lut import read_cube, metal_buffers


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def metrics(a, b):
    d = a.astype(np.float32) - b.astype(np.float32)
    return dict(mae=float(np.abs(d).mean()), rmse=float(np.sqrt((d*d).mean())),
                mean_bgr=d.mean(axis=(0, 1),dtype=np.float64).tolist(),
                p95=float(np.percentile(np.abs(d), 95)))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('sample', type=Path)
    p.add_argument('--standard', type=Path, required=True)
    p.add_argument('--natural', type=Path, required=True)
    p.add_argument('--sharpness', type=float, default=0., help='Explicit UI value 0..100; default 0 isolates the color path')
    p.add_argument('--noise-reduction', type=float, default=None, help='Explicit normal RAW UI NR value 0..100; omitted isolates the non-NR path')
    p.add_argument('--lut', type=Path, action='append', default=[], help='33-grid cube in application order; at most two')
    p.add_argument('--lut-strength', type=float, action='append', default=[], help='0..1 per --lut; default 1 for all if omitted')
    p.add_argument('--jpeg-output', type=Path, help='Publish standard.jpg/natural.jpg here without overwriting')
    p.add_argument('--backend-max', type=int, choices=(4095,16383,65535), default=4095, help='Explicit output scale before lens; 4095 skips neutral backend isolation step')
    p.add_argument('--aberration', action='store_true', help='Apply CA before distortion using full-sensor radius (research path)')
    p.add_argument('--chroma', action='store_true', help='Apply audited fresh neutral RAW chroma defaults')
    p.add_argument('--lens', action='store_true', help='Apply recovered metadata-based distortion; no fitted geometry')
    p.add_argument('--output', type=Path, required=True)
    p.add_argument('--bundle', type=Path, default=Path('/Applications/LUMIX Lab.app/Wrapper/LUMIXLab.app'))
    args = p.parse_args()
    if not math.isfinite(args.sharpness) or not 0<=args.sharpness<=100:
        p.error('sharpness must be in [0,100]')
    if args.aberration and not args.lens:
        p.error('--aberration requires --lens')
    if len(args.lut)>2 or (args.lut_strength and len(args.lut_strength)!=len(args.lut)):
        p.error('Use at most two LUTs and one strength per LUT')
    strengths=args.lut_strength or [1.]*len(args.lut)
    if any(not math.isfinite(v) or not 0<=v<=1 for v in strengths):p.error('LUT strengths must be in [0,1]')
    layers=[(read_cube(path),v) for path,v in zip(args.lut,strengths)]
    if args.noise_reduction is not None and (not math.isfinite(args.noise_reduction) or not 0<=args.noise_reduction<=100):
        p.error('noise reduction must be in [0,100]')
    if args.jpeg_output:
        args.jpeg_output.mkdir(parents=True,exist_ok=True)
        for style in ('standard','natural'):
            dest=args.jpeg_output/(style+'.jpg')
            if dest.exists() or dest.is_symlink():raise FileExistsError(dest)
    here = Path(__file__).parent
    root = args.output.resolve()
    if any(root == path.resolve().parent or root in path.resolve().parents for path in (args.sample,args.standard,args.natural)):
        raise ValueError('Output must be separate from source photo directories')
    root.mkdir(parents=True, exist_ok=True)
    metadata = inspect(args.sample); tags = metadata['root_ifd']
    def tag(n):
        return next(v['value'] for k, v in tags.items() if k.startswith(f'0x{n:04x}') and v is not None)
    black = tag(29); maxima = tuple(tag(i) for i in (14,15,16))
    wr, wb, _, _ = s5m2_wb_outputs(100,0,tuple(tag(i) for i in (36,37,38)),tuple(tag(i) for i in (24,25,26)))
    with rawpy.imread(str(args.sample)) as raw:
        if bytes(raw.color_desc[i] for i in raw.raw_pattern.flatten()) != b'RGGB':
            raise ValueError('This research harness requires RGGB')
        h,w = raw.raw_image.shape
        np.maximum(raw.raw_image.astype(np.int32)-black,0).astype('<u2').tofile(root/'input')
        crop = raw.sizes._asdict()
    (root/'size').write_bytes(struct.pack('<2I',w,h))
    (root/'front').write_bytes(pack_params(front_end_params(wr,wb,(0,0,0),maxima,0)))
    (root/'demosaic').write_bytes(struct.pack('<3fI',819.,f32(math.log(819)),f32((f32(math.log(17199))-f32(math.log(819)))/4095),0))
    params = dict(pixel_max=16383,brightness=1.,wb_r=1.,wb_b=1.,style_enabled=True,valid_ycc=args.chroma)
    (root/'color').write_bytes(pack_neutral_params(**params))
    np.array([0.,1.],dtype='<f4').tofile(root/'tone')
    (root/'sharp_params').write_bytes(struct.pack('<2f',4095.,sharpness_factor(args.sharpness)))
    (root/'chroma_params').write_bytes(struct.pack('<3f4i',*normal_raw_chroma_params()))
    backend=bytearray(400)
    struct.pack_into('<2f',backend,0,4095.,float(args.backend_max))
    (root/'backend_params').write_bytes(backend)
    (root/'empty_cube').write_bytes(bytes(16))
    if layers:
        packed,first,second=metal_buffers(layers,output_max=args.backend_max)
        for name,data in (('file_lut_params',packed),('file_lut_first',first),('file_lut_second',second)):(root/name).write_bytes(data)
    final_outputs={}
    jobs=[]; previous='input'
    for name, channels in (('FrontEnd',1),('PreProcess',7),('FirstProcess',3),('SecondProcess',3)):
        job=dict(name=name,kernel='recovered'+name,buffers=[previous,'','front' if name=='FrontEnd' else 'demosaic','size'],output=name,outputBytes=w*h*channels*2,pixels=w*h)
        if name!='FrontEnd':job.update(gridWidth=w,gridHeight=h)
        jobs.append(job); previous=name
    nr_info=None
    if args.noise_reduction is not None:
        buffers,nr_info=normal_raw_nr_buffers(int(tag(0x37)),args.noise_reduction)
        for name,data in buffers.items():(root/('nr_'+name)).write_bytes(data)
    resources={}
    lens_info=None
    if args.lens:
        blob=bytes.fromhex(tag(0x119)['hex']); vals=struct.unpack('<16h',blob)
        if blob[14]!=1:raise ValueError('Lens correction is not enabled in metadata')
        coefficients=[vals[i] for i in (5,8,4,11)]
        lens_info=dict(coefficients=coefficients,normalization_pixels=vals[12])
        np.asarray(distortion_rate(coefficients),dtype='<f4').tofile(root/'rates')
        (root/'lensparams').write_bytes(pack_lens(w,h,pixel_max=args.backend_max))
        if args.aberration:
            ca_blob=bytes.fromhex(tag(0x11b)['hex'])
            red,blue=aberration_rates(ca_blob,w,h)
            np.asarray(red,dtype='<f4').tofile(root/'ca_red')
            np.asarray(blue,dtype='<f4').tofile(root/'ca_blue')
            ca_params=bytearray(pack_lens(w,h,pixel_max=args.backend_max));struct.pack_into('<i',ca_params,44,1)
            (root/'ca_params').write_bytes(ca_params)
            lens_info['aberration']=dict(radius_dimensions=[w,h],metadata_sha256=hashlib.sha256(ca_blob).hexdigest(),order='before distortion')
    for style in ('standard','natural'):
        base=args.bundle/'photoStyleLUT/S5M2'/('lut_'+style+'.bin')
        correction=base.with_name(base.stem+'_high.bin')
        np.asarray(read_psl1(base).values,dtype='<f4').tofile(root/(style+'gamma'))
        values=np.asarray(read_psl1(correction).values,dtype='<f4').reshape(-1,3)
        np.column_stack((values,np.zeros(len(values),dtype='<f4'))).astype('<f4').tofile(root/(style+'cube'))
        resources[style]={str(q):sha(q) for q in (base,correction)}
        jobs.append(dict(name=style,kernel='recoveredCnv2Neutral',buffers=[previous,'','color','size',style+'gamma',style+'cube','tone'],output=style+'12',outputBytes=w*h*6,pixels=w*h,gridWidth=w,gridHeight=h))
        color_output=style+'12'
        if args.chroma:
            original=color_output
            for stage in ('H','V','Finish'):
                output=style+'Chroma'+stage
                buffers=([color_output,original,'','chroma_params','size'] if stage=='Finish'
                         else [color_output,'','chroma_params','size'])
                jobs.append(dict(name=output,kernel='recoveredChroma'+stage,buffers=buffers,
                                 output=output,outputBufferIndex=2 if stage=='Finish' else 1,
                                 outputBytes=w*h*6,pixels=w*h,gridWidth=w,gridHeight=h))
                color_output=output
        if args.noise_reduction is not None:
            for stage,kernel,channels in (('first','First',7),('second','Second',11),('hlpf','HLPF',10),('third','Third',10),('fourth','Fourth',12),('fifth','Fifth',3)):
                output=style+'NR'+stage
                buffers=[color_output,'','nr_'+stage]
                if stage in ('second','fifth'):buffers+=['nr_weightsL','nr_weightsC']
                buffers+=['size']
                jobs.append(dict(name=output,kernel='recoveredNR'+kernel,buffers=buffers,output=output,outputBytes=w*h*channels*2,pixels=w*h,gridWidth=w,gridHeight=h))
                color_output=output
        if args.sharpness>0:
            for stage,channels in (('SharpPre',6),('Sharp',3)):
                output=style+stage
                jobs.append(dict(name=output,kernel='recovered'+stage,buffers=[color_output,'','sharp_params','size'],output=output,outputBytes=w*h*channels*2,pixels=w*h,gridWidth=w,gridHeight=h))
                color_output=output
        if layers:
            output=style+'fileLUT'
            jobs.append(dict(name=output,kernel='recoveredFileLUT',buffers=[color_output,'','file_lut_params','size','file_lut_first','file_lut_second'],output=output,outputBytes=w*h*6,pixels=w*h,gridWidth=w,gridHeight=h))
            color_output=output
        elif args.backend_max!=4095:
            output=style+'backend'
            jobs.append(dict(name=output,kernel='recoveredDualNeutral',buffers=[color_output,'','backend_params','size','empty_cube','tone','tone','tone','tone','empty_cube'],output=output,outputBytes=w*h*6,pixels=w*h,gridWidth=w,gridHeight=h))
            color_output=output
        if args.lens:
            if args.aberration:
                output=style+'aberration12'
                jobs.append(dict(name=output,kernel='recoveredLensA',buffers=[color_output,'','ca_params','size','ca_red','ca_blue'],output=output,outputBytes=w*h*6,pixels=w*h,gridWidth=w,gridHeight=h))
                color_output=output
            jobs.append(dict(name=style+'lens',kernel='recoveredLensD',buffers=[color_output,'','lensparams','size','rates'],output=style+'lens12',outputBytes=w*h*6,pixels=w*h,gridWidth=w,gridHeight=h))
        if args.lens:color_output=style+'lens12'
        final_outputs[style]=color_output
    (root/'jobs.json').write_text(json.dumps(jobs))
    source=root/'reference.metal'
    source.write_text('\n'.join((here/f'reference_{n}.metal').read_text() for n in ('frontend','demosaic','color','lens','sharp','nr','chroma','lut')))
    exe=root/'runner'
    subprocess.run(['swiftc',str(here/'metal_oracle.swift'),'-o',str(exe)],check=True)
    run=subprocess.run([str(exe),'-',str(root),str(source),'--prune-intermediates'],capture_output=True,text=True)
    if run.returncode:
        raise RuntimeError(f'GPU runner failed ({run.returncode}): {run.stderr}')
    report=dict(sample=str(args.sample.resolve()),sample_sha256=metadata['sha256'],crop=crop,
                settings=params,black=black,front_wb=[wr,wb],clip=0,style_table='high',
                chroma_params=normal_raw_chroma_params() if args.chroma else None,
                omitted=[*(['chroma reduction'] if not args.chroma else []),*(['noise reduction'] if args.noise_reduction is None else []),*(['sharpening'] if args.sharpness==0 else []),*(['chromatic aberration'] if not args.aberration else []),'lens shading'],
                lut_layers=[dict(path=str(path.resolve()),sha256=sha(path),strength=v) for path,v in zip(args.lut,strengths)],
                backend_output_max=args.backend_max,noise_reduction=nr_info,sharpness_ui=args.sharpness,sharpness_factor=sharpness_factor(args.sharpness),lens=lens_info,resources=resources,gpu=run.stdout.strip(),comparisons={})
    for style in ('standard','natural'):
        reference_path=getattr(args,style)
        ref=cv2.imread(str(reference_path),cv2.IMREAD_COLOR)
        expected=(crop['crop_height'],crop['crop_width'],3)
        if ref is None or ref.shape!=expected:raise ValueError(f'Expected {expected}: {reference_path}')
        raw=np.memmap(root/final_outputs[style],dtype='<u2',mode='r',shape=(h,w,3))
        y,x=crop['crop_top_margin'],crop['crop_left_margin']
        out=np.rint(raw[y:y+ref.shape[0],x:x+ref.shape[1]].astype(np.float32)*(255/args.backend_max)).clip(0,255).astype(np.uint8)
        cv2.imwrite(str(root/(style+'.png')),out)
        if args.jpeg_output:
            sys.path.insert(0,str(here.parent/'converter'))
            from jpeg_export import export_jpeg
            orientation_tag=tags.get('0x0112 orientation')
            orientation=orientation_tag['value'] if orientation_tag else 1
            dest=export_jpeg(raw[y:y+ref.shape[0],x:x+ref.shape[1],::-1],args.jpeg_output/(style+'.jpg'),pixel_max=args.backend_max,orientation=orientation)
            report.setdefault('jpeg_outputs',{})[style]=dict(path=str(dest),sha256=sha(dest))
        # Blur before reduction: suppress demosaic/NR/JPEG detail without color fitting.
        small=lambda a: cv2.resize(cv2.GaussianBlur(a.astype(np.float32),(0,0),8),(750,500),interpolation=cv2.INTER_AREA)
        a,b=small(out),small(ref)
        shift,response=cv2.phaseCorrelate(cv2.cvtColor(a,cv2.COLOR_BGR2GRAY),cv2.cvtColor(b,cv2.COLOR_BGR2GRAY))
        report['comparisons'][style]=dict(reference=str(reference_path),sha256=sha(reference_path),
            full=metrics(out,ref),low_frequency=metrics(a,b),
            phase_shift_full_pixels=[v*8 for v in shift],phase_response=response)
        preview=np.concatenate((cv2.resize(ref,(900,600)),cv2.resize(out,(900,600))),axis=1)
        cv2.imwrite(str(root/(style+'-comparison.jpg')),preview)
    report['original_unchanged']=sha(args.sample)==metadata['sha256']
    (root/'report.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(report,indent=2))


if __name__=='__main__':main()
