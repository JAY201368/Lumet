"""Inspect unmodified installed Metal AIR bitcode with llvmlite.

Writes an inventory JSON to stdout. --ir-dir optionally writes textual IR outside
this repository for inspection; no app binary patching or runtime loading.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import struct


def main():
    from llvmlite import binding as llvm
    import llvmlite
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--library', type=Path, default=Path('/Applications/LUMIX Lab.app/Wrapper/LUMIXLab.app/Frameworks/TECHOR_FilterKit.framework/default.metallib'))
    parser.add_argument('--ir-dir', type=Path)
    args = parser.parse_args()
    data = args.library.read_bytes()
    items, offset = [], 0
    if args.ir_dir: args.ir_dir.mkdir(parents=True, exist_ok=True)
    while (offset := data.find(b'\xde\xc0\x17\x0b', offset)) >= 0:
        if offset + 20 > len(data): raise ValueError('Truncated bitcode wrapper')
        _, version, start, size, _ = struct.unpack_from('<5I', data, offset)
        if version != 0 or start < 20 or offset + start + size > len(data):
            raise ValueError('Unsupported bitcode wrapper')
        payload = data[offset + start:offset + start + size]
        module = llvm.parse_bitcode(payload)
        ir = str(module)
        functions = [f.name for f in module.functions if not f.is_declaration]
        items.append(dict(index=len(items), offset=offset, bitcode_bytes=size,
                          sha256=hashlib.sha256(payload).hexdigest(), functions=functions,
                          target=module.triple))
        if args.ir_dir:
            name = re.sub(r'[^A-Za-z0-9_-]', '_', functions[0])
            (args.ir_dir / f'{len(items)-1:02d}-{name}.ll').write_text(ir)
        offset += start + size
    print(json.dumps(dict(library_sha256=hashlib.sha256(data).hexdigest(),
                         llvmlite=llvmlite.__version__, modules=items),indent=2))


if __name__ == '__main__': main()
