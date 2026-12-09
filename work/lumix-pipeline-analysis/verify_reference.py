"""Compare a research CPU reference against installed original GPU kernels.

No RAW decoding, host table selection, JPEG or full Lab equivalence is tested.
Only synthetic pixels and explicitly supplied tables/parameters are exercised.
"""
import argparse
import hashlib
import itertools
import json
from pathlib import Path
import random
import struct
import subprocess
import tempfile

from reference_style import read_psl1, apply_style, apply_dual


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--bundle', type=Path, default=Path('/Applications/LUMIX Lab.app/Wrapper/LUMIXLab.app'))
    parser.add_argument('--report', type=Path, required=True)
    args = parser.parse_args()
    library = args.bundle / 'Frameworks/TECHOR_FilterKit.framework/default.metallib'
    rng = random.Random(20261030)
    samples = list(itertools.product((0, 32768, 65535), repeat=3))
    samples += [(rng.randrange(65536), rng.randrange(65536), rng.randrange(65536)) for _ in range(229)]
    pixels = [tuple(x / 65535 for x in rgb) for rgb in samples]
    identity = tuple(v / 32 for b in range(33) for g in range(33) for r in range(33) for v in (r, g, b))
    first = tuple(v for b in range(33) for g in range(33) for r in range(33)
                  for v in ((r / 32) ** 2, (g / 32) ** 2, 1 - b / 32))
    second = tuple(v for b in range(33) for g in range(33) for r in range(33)
                   for v in (g / 32, .25 + .5 * b / 32, .8 * r / 32))
    jobs, expectations = [], []
    with tempfile.TemporaryDirectory(prefix='zf2lumix-metal-oracle-') as directory:
        root = Path(directory)
        def write(name, data):
            (root / name).write_bytes(data)
            return name
        def floats(name, values):
            return write(name, struct.pack('<' + 'f' * len(values), *values))
        def cube_buffer(name, values):
            padded = [v for i in range(0, len(values), 3) for v in (*values[i:i+3], 0.0)]
            return floats(name, padded)
        write('input', struct.pack('<'+'H'*(len(samples)*3), *(v for rgb in samples for v in reversed(rgb))))
        write('size', struct.pack('<II', len(samples), 1))
        floats('curve', (0.0, 1.0))
        cube_buffer('identity', identity)
        cube_buffer('first', first)
        cube_buffer('second', second)
        def add_style(name, gamma, correction, *, clip=4095, colorspace=0, tone=None):
            params = bytearray(400)
            for off, value in ((0,1),(8,1),(12,1),(16,1),(20,.5),(24,1),(52,1),(268,65535)):
                struct.pack_into('<f', params, off, value)
            for matrix in (272, 320):
                for i in range(3): struct.pack_into('<f', params, matrix + i*16 + i*4, 1.0)
            for off,value in ((252,int(tone is not None)),(256,clip),(260,colorspace),(264,1),(368,33),(372,2),(376,2),(380,2),(384,2)):
                struct.pack_into('<I', params, off, value)
            prefix = str(len(jobs))
            case_samples = [tuple(round(13107 + .6*x) for x in p) for p in samples] if colorspace == 2 else samples
            case_pixels = [tuple(x/65535 for x in p) for p in case_samples]
            input_name = write(prefix+'input', struct.pack('<'+'H'*(len(case_samples)*3), *(v for p in case_samples for v in reversed(p))))
            buffers = [input_name,'',write(prefix+'params',params),'size','identity','curve','curve','curve','curve',
                       floats(prefix+'gamma',gamma),cube_buffer(prefix+'style',correction),floats(prefix+'tone',tone or (0.0,1.0))]
            jobs.append(dict(name=name,kernel='cnvProcess',buffers=buffers,output=prefix+'out',outputBytes=len(samples)*3,pixels=len(samples)))
            expected = []
            for p in case_pixels:
                # The tone IR's 0/0 at black is outside the reference's defined domain.
                expected.append(None if tone is not None and p == (0,0,0) else apply_style(p,gamma,correction,vlog_clip=clip,colorspace=colorspace,tone=tone))
            expectations.append((expected,255,1,'RGB8'))
        styles = args.bundle / 'photoStyleLUT/S5M2'
        assets = {}
        for path in sorted(styles.glob('*.bin')):
            assets[path.name] = read_psl1(path)
        for name, table in assets.items():
            if table.kind != 0: continue
            stem = name[:-4]
            low = assets[stem+'_low.bin'].values
            high = assets[stem+'_high.bin'].values
            for weight in (0.0,.5,1.0):
                mixed = tuple((1-weight)*a + weight*b for a,b in zip(low,high))
                add_style(f'{stem}/weight={weight}',table.values,mixed)
        linear = tuple(i/2047 for i in range(2048))
        add_style('identity/bypass-other-adjustments',linear,identity)
        add_style('identity/vlog-clip-2952',linear,identity,clip=2952)
        # Grayscale/positive inputs avoid out-of-domain values in colorspace=2.
        add_style('identity/colorspace-2',linear,identity,colorspace=2)
        add_style('identity/tone-correction',linear,identity,tone=tuple((i/2047)**.8 for i in range(2048)))
        for a,b in itertools.product((0.0,.37,1.0),repeat=2):
            params=bytearray(400)
            for off,value in ((0,65535),(4,65535),(24,1),(28,.5),(32,1),(48,1),(352,a),(356,b)):
                struct.pack_into('<f',params,off,value)
            struct.pack_into('<I',params,360,33)
            prefix=str(len(jobs))
            jobs.append(dict(name=f'dual/{a}/{b}',kernel='backendProcess48',
                             buffers=['input','',write(prefix+'params',params),'size','first','curve','curve','curve','curve','second'],
                             output=prefix+'out',outputBytes=len(samples)*6,pixels=len(samples)))
            expectations.append(([apply_dual(p,first,a,second,b) for p in pixels],65535,3,'BGR16'))
        write('jobs.json',json.dumps(jobs).encode())
        result = subprocess.run(['swift',str(Path(__file__).with_name('metal_oracle.swift')),str(library),str(root)],capture_output=True,text=True,timeout=120,check=True)
        records=[]
        for job,(expected,scale,tolerance,fmt) in zip(jobs,expectations):
            data=(root/job['output']).read_bytes()
            actual=list(data) if fmt=='RGB8' else struct.unpack('<'+'H'*(len(data)//2),data)
            errors=[]
            for index,p in enumerate(expected):
                if p is None: continue
                got=actual[index*3:index*3+3]
                if fmt=='BGR16': got=got[::-1]
                errors.extend(abs(got[c]-int(p[c]*scale)) for c in range(3))
            records.append(dict(name=job['name'],samples=sum(p is not None for p in expected),max_code_error=max(errors),
                                tolerance=tolerance,passed=max(errors)<=tolerance))
        report={'scope':'Synthetic shader-stage equivalence only; not RAW/JPEG/full Lab acceptance',
                'metallib_sha256':hashlib.sha256(library.read_bytes()).hexdigest(),
                'original_gpu_run':result.stdout.strip(),'parsed_resources':len(assets),
                'tone_black_excluded':True,'cases':records,'passed':all(x['passed'] for x in records)}
        args.report.write_text(json.dumps(report,indent=2)+'\n')
        print(json.dumps({k:v for k,v in report.items() if k!='cases'},indent=2))
        for x in records:
            if not x['passed']: print(x)
        if not report['passed']: raise SystemExit(1)


if __name__=='__main__': main()
