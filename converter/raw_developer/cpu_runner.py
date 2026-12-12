"""Execute the Studio render graph on a CPU, sharing the Metal buffer layouts."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import ctypes
from functools import lru_cache
import os
import struct

import numpy as np


@lru_cache(maxsize=1)
def _library(path):
    return ctypes.CDLL(str(path))


def run_jobs(library, root, jobs):
    dll = _library(library)
    width, height = struct.unpack('<2I', (root / 'size').read_bytes())
    workers = max(1, min(os.cpu_count() or 1, 32, height))
    # Each task reads the entire preceding pass, including neighbors across row
    # boundaries. Finish all rows before releasing any input or starting a pass.
    rows = max(1, (height + workers * 4 - 1) // (workers * 4))
    uses = Counter(name for job in jobs for name in job['buffers'] if name)
    buffers = {}
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for job in jobs:
            names = job['buffers']
            if job['pixels'] != width * height or names[job['outputBufferIndex']] != '':
                raise ValueError('Incompatible CPU render job')
            kernel = getattr(dll, 'cpu_' + job['kernel'])
            kernel.argtypes = [ctypes.POINTER(ctypes.c_void_p)] + [ctypes.c_uint] * 4
            kernel.restype = ctypes.c_int
            for name in names:
                if name and name not in buffers:
                    buffers[name] = np.fromfile(root / name, dtype=np.uint8)
            buffers[''] = np.empty(job['outputBytes'], np.uint8)
            pointers = (ctypes.c_void_p * len(names))(*(buffers[n].ctypes.data for n in names))
            futures = [pool.submit(kernel, pointers, len(names), width, y, min(height, y + rows))
                       for y in range(0, height, rows)]
            for task in futures:
                if task.result():
                    raise RuntimeError('CPU buffer mismatch: ' + job['kernel'])
            buffers[job['output']] = buffers.pop('')
            for name in names:
                if name:
                    uses[name] -= 1
                    if not uses[name]:
                        del buffers[name]
    output = jobs[-1]['output']
    buffers[output].tofile(root / output)
    return f'CPU ({workers} threads)'
