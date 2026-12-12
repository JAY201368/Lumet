"""Host math for calibration, using the Universal CRT on Windows."""
import ctypes
import sys

_libm = ctypes.CDLL('ucrtbase.dll' if sys.platform == 'win32' else None)
fma = _libm.fma
fma.argtypes = (ctypes.c_double,) * 3
fma.restype = ctypes.c_double
expf = _libm.expf
expf.argtypes = (ctypes.c_float,)
expf.restype = ctypes.c_float
powf = _libm.powf
powf.argtypes = (ctypes.c_float,) * 2
powf.restype = ctypes.c_float
