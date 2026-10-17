"""Re-encode the supplied S5M2 sample; not a general-purpose RW2 writer.

Preserves all pre-RAW bytes (including previews and private metadata), updates
payload pointers and bit lengths, and writes new RawFormat=8 stripe payloads.
"""
from pathlib import Path
import hashlib
import json
import struct
import subprocess
import numpy as np
import rawpy

ROOT = Path(__file__).resolve().parent.parent
WORK = ROOT / 'work'
OUT = ROOT / 'outputs'
SOURCE = Path('/Users/jay/Downloads/panasonic_lumix_s5ii_04.rw2')

def sha(b): return hashlib.sha256(b).hexdigest()

def parse_ifd(b):
    assert b[:4] == b'IIU\x00', 'Expected little-endian RW2 header'
    start, = struct.unpack_from('<I', b, 4)
    n, = struct.unpack_from('<H', b, start)
    result = {}
    for i in range(n):
        p = start + 2 + 12*i
        tag, typ, count, value = struct.unpack_from('<HHII', b, p)
        length = {1:1, 2:1, 3:2, 4:4, 5:8, 7:1, 9:4, 10:8}[typ]*count
        result[tag] = (p+8 if length<=4 else value, length, typ, count)
    return result

def run():
    original = SOURCE.read_bytes()
    tags = parse_ifd(original)
    def short(tag): return struct.unpack_from('<H', original, tags[tag][0])[0]
    def long(tag): return struct.unpack_from('<I', original, tags[tag][0])[0]
    def values(tag, fmt):
        p = tags[tag][0]
        n, = struct.unpack_from('<H',original,p)
        return list(struct.unpack_from('<'+fmt*n,original,p+2))
    assert short(0x2d)==8 and short(0xa)==14
    assert all(short(t)==0 for t in range(0x3c,0x40)), 'nonzero predictor unsupported'
    assert all(x==0 for x in values(0x41,'H')), 'lossy delta coding unsupported'
    assert all((x&31)==0 for x in values(0x39,'I'))
    assert all(x==0 for x in values(0x3a,'I')), 'nonidentity linearization unsupported'
    assert short(0x3b)==65535
    width,height=short(2),short(3)
    count=short(0x42)
    offsets=values(0x44,'I'); lefts=values(0x45,'I')
    bitcounts=values(0x46,'I'); widths=values(0x47,'H'); heights=values(0x48,'H')
    assert len(offsets)==count and count==len(widths)==len(lefts)
    assert sum(widths)==width and all(y==height for y in heights)
    assert lefts==list(np.cumsum([0]+widths[:-1]))
    raw_offset=long(0x118)
    assert raw_offset==min(offsets)
    huff=values(0x40,'I')
    (WORK/'huff.txt').write_text(''.join(f'{v&65535} {v>>16}\n' for v in huff))
    with rawpy.imread(str(SOURCE)) as raw:
        mosaic=raw.raw_image.copy()
    assert mosaic.shape==(height,width)
    report={'source_sha256':sha(original),'source_bytes':len(original),
            'raw_shape':[height,width],'raw_samples':int(mosaic.size),
            'raw_format':8,'source_raw_offset':raw_offset,
            'source_stripe_bits':bitcounts,'source_stripe_offsets':offsets,
            'rawpy_version':rawpy.__version__,'libraw_version':list(rawpy.libraw_version),
            'outputs':{}}
    for variant, name in [('roundtrip','01_reencoded_control.rw2'),('marker','02_raw_marker.rw2')]:
        target=mosaic.copy()
        if variant=='marker':
            # Darken a central horizontal band by two stops about black=512.
            # Both original embedded JPEG previews are intentionally unchanged.
            y0,y1,x0,x1=1600,2400,600,5400
            region=target[y0:y1,x0:x1].astype(np.int32)
            target[y0:y1,x0:x1]=np.clip(512+np.rint((region-512)/4),0,65535).astype(np.uint16)
        rawpath=WORK/f'{variant}.u16'
        target.astype('<u2').tofile(rawpath)
        # Shift payload by 4096 bytes to exercise offset handling and make the
        # control a structurally distinct file even if compressed bits match.
        rebuilt=bytearray(original[:raw_offset])+bytearray(4096)
        new_offsets=[]; new_bits=[]; encoded_matches=[]
        for i,(left,sw) in enumerate(zip(lefts,widths)):
            binary=WORK/f'{variant}-stripe{i}.bin'; bitsfile=WORK/f'{variant}-stripe{i}.bits'
            subprocess.run([str(WORK/'encode_pana8'),str(rawpath),str(width),str(height),str(left),str(sw),str(WORK/'huff.txt'),str(binary),str(bitsfile)],check=True)
            meaningful_bits=int(bitsfile.read_text()); payload=binary.read_bytes()
            # Include the 64-bit decoder lookahead guard in the stream length.
            bits=len(payload)*8
            while len(rebuilt)%16:rebuilt.append(0)
            new_offsets.append(len(rebuilt));new_bits.append(bits)
            rebuilt.extend(payload)
            size=(bitcounts[i]+7)//8
            old=np.unpackbits(np.frombuffer(original[offsets[i]:offsets[i]+size],dtype=np.uint8),bitorder='little')[:meaningful_bits]
            new=np.unpackbits(np.frombuffer(payload,dtype=np.uint8),bitorder='little')[:meaningful_bits]
            encoded_matches.append(bool(np.array_equal(old,new)))
        for tag,vals in [(0x44,new_offsets),(0x46,new_bits)]:
            struct.pack_into('<'+'I'*count,rebuilt,tags[tag][0]+2,*vals)
        struct.pack_into('<I',rebuilt,tags[0x118][0],new_offsets[0])
        outpath=OUT/name
        outpath.write_bytes(rebuilt)
        with rawpy.imread(str(outpath)) as raw:
            recovered=raw.raw_image.copy()
        delta=recovered.astype(np.int32)-target.astype(np.int32)
        assert np.array_equal(recovered,target), f'{name}: reconstruction mismatch'
        metadata_changed=[i for i,(a,b) in enumerate(zip(original[:raw_offset],rebuilt[:raw_offset])) if a!=b]
        info={'sha256':sha(rebuilt),'bytes':len(rebuilt),'stripe_offsets':new_offsets,
              'stripe_bits':new_bits,'encoded_meaningful_bits_match_original_prefix':encoded_matches,
              'decoded_mismatch_count':int(np.count_nonzero(delta)),
              'max_absolute_sample_error':int(np.abs(delta).max()),
              'changed_samples_vs_source':int(np.count_nonzero(recovered!=mosaic)),
              'changed_prefix_byte_offsets':metadata_changed,
              'embedded_previews_preserved':all(original[tags[t][0]:tags[t][0]+tags[t][1]]==rebuilt[tags[t][0]:tags[t][0]+tags[t][1]] for t in [0x2e,0x127])}
        if variant=='marker':info['marker_sensor_rect_xyxy']=[x0,y0,x1,y1]
        report['outputs'][name]=info
    assert sha(SOURCE.read_bytes())==report['source_sha256']
    (WORK/'verification.json').write_text(json.dumps(report,indent=2))
    print(json.dumps(report,indent=2))

if __name__=='__main__':run()
