"""Parameter files and process boundary for the native Pana8 engine."""
from contextlib import contextmanager
from pathlib import Path
import tempfile
import numpy as np

from platform_support import encoder_path, run_tool
from .models import CropGeometry


def write_mapping_params(path, geometry, black, scale, ceiling, matrix, dst_size, inset, stripes=(), *,
                         src_bayer_xor=0, dst_bayer_xor=0, src_white=None, dst_max=16383,
                         target_ceiling=15871, pedestal=512):
    if isinstance(geometry, CropGeometry):
        geometry = geometry.to_report_dict()
    height, width = geometry['source_visible_shape']
    src = geometry['source_effective_crop']
    opt = geometry['source_optical_bounds']
    rows = []
    if (src_bayer_xor, dst_bayer_xor, dst_max) != (0, 0, 16383) or scale not in (1, 4) or src_white is not None:
        white = {1: 16383, 4: 4095}.get(scale, 65535) if src_white is None else src_white
        rows.append(['V2', src_bayer_xor, dst_bayer_xor, white, dst_max])
    rows.extend([[width, height, *dst_size], [src['left'], src['top'], src['width'], src['height'], *inset],
                 [opt[k] for k in ('x0', 'y0', 'x1', 'y1')], black, [scale, ceiling, target_ceiling, pedestal],
                 matrix.ravel(), [len(stripes)], *stripes])
    path.write_text(''.join(' '.join(map(str, row))+'\n' for row in rows), encoding='ascii')


def _run(home, *args):
    result = run_tool([encoder_path(home), *args], capture_output=True, timeout=180)
    if result.returncode:
        raise RuntimeError('RAW 编码失败：' + result.stderr.strip())
    return dict(field.split('=') for field in result.stdout.split())


@contextmanager
def _source_file(mosaic, directory):
    if isinstance(mosaic, Path):
        yield mosaic
        return
    if mosaic.dtype != np.uint16 or mosaic.ndim != 2:
        raise ValueError('Expected a 2D uint16 mosaic')
    # A plug-in may return a memory map backed by another file in this directory.
    with tempfile.NamedTemporaryFile(dir=directory, suffix='.u16', delete_on_close=False) as source:
        mosaic.tofile(source)
        source.close()
        yield Path(source.name)


def _stripe_files(codec, directory):
    table = directory/'huff.txt'
    table.write_text(''.join(f'{v & 65535} {v >> 16}\n' for v in codec.huffman_table), encoding='ascii')
    stripes = list(zip(codec.stripe_lefts, codec.stripe_widths, strict=True))
    bins = [directory/f'{i}.bin' for i in range(len(stripes))]
    outputs = [p for path in bins for p in (path, path.with_suffix('.bits'))]
    return table, stripes, bins, outputs


def encode_pana8_stripes(mosaic, codec_params, work_dir, *, home):
    height, width = mosaic.shape
    table, stripes, bins, outputs = _stripe_files(codec_params, work_dir)
    params = work_dir/'encode_params.txt'
    params.write_text(f'{width} {height}\n{len(stripes)}\n' +
                      ''.join(f'{left} {w}\n' for left, w in stripes), encoding='ascii')
    with _source_file(mosaic, work_dir) as source:
        _run(home, '--encode', source, params, table, *outputs)
    return [p.read_bytes() for p in bins]


def map_mosaic_native(mosaic, geometry, black, scale, ceiling, matrix, dst_size, inset, work_dir, *, home, **signal):
    params, mapped = work_dir/'params.txt', work_dir/'mosaic.u16'
    write_mapping_params(params, geometry, black, scale, ceiling, matrix, dst_size, inset, **signal)
    with _source_file(mosaic, work_dir) as source:
        _run(home, '--map', source, params, mapped)
    return np.fromfile(mapped, dtype=np.uint16).reshape(dst_size[::-1])


def convert_and_encode_native(mosaic, geometry, black, scale, ceiling, matrix, dst_size, inset, codec_params,
                              work_dir, *, home, **signal):
    table, stripes, bins, outputs = _stripe_files(codec_params, work_dir)
    params, mapped = work_dir/'params.txt', work_dir/'mosaic.u16'
    write_mapping_params(params, geometry, black, scale, ceiling, matrix, dst_size, inset, stripes, **signal)
    with _source_file(mosaic, work_dir) as source:
        counts = _run(home, '--convert', source, params, table, mapped, *outputs)
    crop = geometry.output_crop.as_dict() if isinstance(geometry, CropGeometry) else geometry['output_crop']
    total = int(counts['active_samples'])
    if total != crop['width']*crop['height']:
        raise RuntimeError('编码器有效区域不符')
    result = np.fromfile(mapped, dtype=np.uint16).reshape(dst_size[::-1])
    return result, [p.read_bytes() for p in bins], int(counts['neg_count'])/total, int(counts['high_count'])/total
