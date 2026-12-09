"""Original CalcNRParam vs independent 15-field model-9 NR calculation.

Original curve construction, interpolation and arithmetic execute in Unicorn.
Only allocation, C++ static guards, atexit and pointer relocation are supplied.
No UI routing, GPU packing, RPF output or RAW file decoding is covered here.
"""
import argparse
import hashlib
import itertools
import json
from pathlib import Path
import struct
from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM, UC_HOOK_CODE
from unicorn.arm64_const import *
from reference_nr_parameters import calculate_nr_parameters, PARAMETER_NAMES, INTEGER_PARAMETERS


class OriginalNR:
    def __init__(self):
        binary = Path('/Applications/LUMIX Lab.app/Wrapper/LUMIXLab.app/Frameworks/TECHOR_FilterKit.framework/TECHOR_FilterKit')
        data = binary.read_bytes()
        self.digest = hashlib.sha256(data).hexdigest()
        assert self.digest == '73eacb857a1c722226a1e1ff8c7c6af5b6535e4e64d0e363a1a6236a081fadc6'
        m = self.m = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
        m.mem_map(0, 0x600000)
        offset = 32
        for _ in range(struct.unpack_from('<I', data, 16)[0]):
            command, size = struct.unpack_from('<II', data, offset)
            if command == 0x19:
                name, va, _, file_offset, file_size = struct.unpack_from('<16s4Q', data, offset+8)
                if file_size and not name.startswith(b'__LINKEDIT'):
                    m.mem_write(va, data[file_offset:file_offset+file_size])
            offset += size
        # Model pointer arrays use chained rebases with a next-link field.
        # Only known in-image polyline-object targets are normalized here.
        for address in range(0x390000, 0x3d0000, 8):
            value = struct.unpack('<Q', m.mem_read(address, 8))[0]
            if value >> 48 in (0x10, 0x20) and 0x490000 <= (value & 0xffffffff) < 0x49d600:
                m.mem_write(address, struct.pack('<Q', value & 0xffffffff))
        self.obj = 0x10000000
        self.stack = self.obj+0x20000
        self.out = self.obj+0x30000
        self.heap = self.obj+0x40000
        m.mem_map(self.obj, 0x1000000)
        m.mem_write(0x3901d8, struct.pack('<Q', self.obj+0x3f000))
        for i in range(12):
            self.construct(self.obj+0x44f0+i*0x218)
        m.hook_add(UC_HOOK_CODE, self.hook)

    def construct(self, pointer):
        self.m.mem_write(pointer, bytes(0x218))
        self.m.mem_write(pointer+0x38, struct.pack('<Q', self.heap))
        self.m.mem_write(pointer+0x140, struct.pack('<i', -1))
        self.heap += 0x1000

    def hook(self, m, pc, size, user):
        if pc == 0x1600b4:
            # Preallocate the exact requested size; original SetPoint still
            # copies/sorts the points and original ConvertInternal interpolates.
            m.mem_write(m.reg_read(UC_ARM64_REG_X0)+0x34,
                        struct.pack('<I', m.reg_read(UC_ARM64_REG_W2)))
            return
        if pc == 0x2c8c0:
            self.construct(m.reg_read(UC_ARM64_REG_X0))
        elif pc == 0x2e2490:
            m.reg_write(UC_ARM64_REG_W0, 1)
        elif pc == 0x2e249c:
            m.mem_write(m.reg_read(UC_ARM64_REG_X0), b'\1')
        elif pc == 0x2e2454:
            pass
        elif 0x2e1e00 <= pc < 0x2e2c00:
            raise RuntimeError(f'Unexpected external call {pc:x}')
        else:
            return
        m.reg_write(UC_ARM64_REG_PC, m.reg_read(UC_ARM64_REG_LR))

    def calculate(self, iso, luminance, chroma, random_level=0, resolution=1):
        m = self.m
        m.mem_write(self.out, bytes(19*4))
        for i, value in enumerate((self.obj, luminance, random_level, chroma, 0, resolution, self.out, self.out+4)):
            m.reg_write(UC_ARM64_REG_X0+i, value)
        for i in range(17):
            m.mem_write(self.stack+i*8, struct.pack('<Q', self.out+8+i*4))
        m.mem_write(self.obj+0x44c8, struct.pack('<I', iso))
        m.reg_write(UC_ARM64_REG_SP, self.stack)
        m.reg_write(UC_ARM64_REG_LR, 0x500000)
        m.emu_start(0x1c725c, 0x500000, count=5000000)
        assert m.reg_read(UC_ARM64_REG_PC) == 0x500000
        assert m.reg_read(UC_ARM64_REG_W0) == 0
        return bytes(m.mem_read(self.out, 15*4))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report', type=Path, required=True)
    args = parser.parse_args()
    original = OriginalNR()
    count = 0
    examples = []
    for iso, luminance, chroma, random_level, resolution in itertools.product(
            (50, 125, 800, 1000, 6400, 25600, 51200), (0, 10, 50, 100, 150),
            (0, 50, 150), (0, 25), (1, 2, 4)):
        actual = original.calculate(iso, luminance, chroma, random_level, resolution)
        expected = calculate_nr_parameters(iso, luminance, chroma,
                                           random_level=random_level, resolution=resolution)
        packed = b''.join(struct.pack('<i' if i in INTEGER_PARAMETERS else '<f', expected[name])
                          for i, name in enumerate(PARAMETER_NAMES))
        assert actual == packed, (iso, luminance, chroma, random_level, resolution,
                                   struct.unpack('<15I', actual), struct.unpack('<15I', packed))
        count += 1
        if iso == 800 and luminance == chroma == 50 and random_level == 0 and resolution == 1:
            examples.append(dict(inputs=[iso, luminance, chroma, random_level, resolution], parameters=expected))
    report = dict(scope=__doc__,framework_sha256=original.digest,cases=count,
                  fields_per_case=15,byte_exact=True,passed=True,examples=examples)
    args.report.write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(report,indent=2))


if __name__ == '__main__':
    main()
