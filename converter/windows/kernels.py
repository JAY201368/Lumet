"""Build CPU entry points from the same scalar-buffer kernels used by Metal."""
from pathlib import Path
import re

HERE = Path(__file__).resolve().parent
SOURCE = HERE.parent / 'raw_developer'
SECTIONS = ('frontend', 'demosaic', 'color', 'chroma', 'nr', 'sharp', 'lens', 'lut')


def generate(destination):
    source = '\n'.join((SOURCE / f'reference_{section}.metal').read_text(encoding='utf-8')
                       for section in SECTIONS)
    source = source.replace('#include <metal_stdlib>', '').replace('using namespace metal;', '')
    # Metal long is 64-bit even on LLP64 hosts. Float-to-unsigned conversion
    # saturates in Metal, notably for sub-threshold highlight masks and lens edges.
    source = re.sub(r'\blong\b', 'int64_t', source)
    source = source.replace('ushort(l-float(p.limit))', 'ushort(max(0.f,l-float(p.limit)))')
    source = re.sub(r'uint\(floor\((s[xy])\)\)', r'uint(max(0.f,floor(\1)))', source)
    wrappers = []
    for name, args in re.findall(r'kernel void (\w+)\((.*?)\)\s*\{', source, re.S):
        params = args.split(',')
        bindings = []
        for index, param in enumerate(params[:-1]):
            match = re.fullmatch(r'\s*(device|constant)\s+((?:const )?\w+)\s*([*&])\w+\s*'
                                 r'\[\[buffer\((\d+)\)\]\]\s*', param)
            if not match or int(match[4]) != index:
                raise ValueError(f'Unsupported {name} buffer: {param}')
            deref = '*' if match[3] == '&' else ''
            bindings.append(f'{deref}static_cast<{match[2]}*>(buffers[{index}])')
        position = params[-1].split()[0]
        coord = {'uint': 'y * width + x', 'uint2': 'uint2(x, y)'}[position]
        wrappers.append(f"""
EXPORT int cpu_{name}(void **buffers, uint count, uint width, uint begin, uint end) {{
    if (count != {len(bindings)}) return -1;
    for (uint y = begin; y < end; ++y)
        for (uint x = 0; x < width; ++x)
            {name}({', '.join(bindings)}, {coord});
    return 0;
}}""")
    if not wrappers:
        raise ValueError('No RAW kernels found')
    source = re.sub(r'\[\[(?:buffer\(\d+\)|thread_position_in_grid)\]\]', '', source)
    prelude = (HERE / 'cpu.hpp').read_text(encoding='utf-8')
    destination.write_text(prelude + '\n' + source + '\n'.join(wrappers), encoding='utf-8')


if __name__ == '__main__':
    import sys
    generate(Path(sys.argv[1]))
