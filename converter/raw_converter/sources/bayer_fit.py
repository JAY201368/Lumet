"""Opt-in full-field downsampling for large Bayer sources with square pixels."""
from dataclasses import replace
from math import ceil

import numpy as np
from PIL import Image

from lumix_raw_contract import SensorCrop
from ..models import CropGeometry

BAYER_FIT = 'bayer_lanczos3_by_site'


def fit_bayer_geometry(visible_shape, sensor_crop, visible_crop, target):
    """Fit the effective sensor rectangle inside the target without upscaling.

    Caller verifies square pixels and supplies the same rectangle in absolute
    sensor coordinates and relative to the visible Bayer origin respectively.
    """
    h, w = visible_shape
    x, y, width, height = visible_crop.left, visible_crop.top, visible_crop.width, visible_crop.height
    aw, ah = target.active_max_size
    ix, iy = target.active_inset
    if (min(width, height, aw, ah) < 4 or min(x, y, ix, iy) < 0 or
            (x | y | width | height | aw | ah | ix | iy) & 1 or
            x + width > w or y + height > h or
            (width, height) != (sensor_crop.width, sensor_crop.height) or
            ix + aw > target.coded_size[0] or iy + ah > target.coded_size[1]):
        raise ValueError('Invalid Bayer crop, phase or target bounds')
    scale = min(1., aw / width, ah / height)
    ow, oh = (2*round(side*scale/2) for side in (width, height))
    if min(ow, oh) < 4:
        raise ValueError('Target is too small for this Bayer aspect ratio')
    output = SensorCrop(ix + 2*((aw-ow)//4), iy + 2*((ah-oh)//4), ow, oh)
    bounds = dict(x0=x, y0=y, x1=x+width-1, y1=y+height-1)
    geometry = CropGeometry(visible_shape, sensor_crop, visible_crop, visible_crop, bounds, output)
    if (width, height) == (ow, oh):
        return geometry
    return replace(geometry, resampling=BAYER_FIT)


def prepare_bayer(mosaic, geometry, white_level):
    """Keep the recorded geometry, supplying the encoder a temporary 1:1 grid."""
    if geometry.resampling != BAYER_FIT:
        return mosaic, geometry
    src, dst = geometry.source_effective_crop, geometry.output_crop
    if (mosaic.ndim != 2 or mosaic.dtype != np.uint16 or mosaic.shape != geometry.source_visible_shape or
            min(dst.width, dst.height) < 4 or min(src.left, src.top) < 0 or
            (src.left | src.top | src.width | src.height | dst.width | dst.height) & 1 or
            src.left + src.width > mosaic.shape[1] or src.top + src.height > mosaic.shape[0] or
            dst.width > src.width or dst.height > src.height):
        raise ValueError('Invalid Bayer downsampling geometry')
    output = np.empty((dst.height, dst.width), np.uint16)
    sx, sy = src.width/dst.width, src.height/dst.height
    pad = ceil(3*max(sx, sy))
    # Keep the two greens separate: sites may have different black offsets.
    # For parity p the desired input coordinate on the half-size plane is
    # j*s + (p+.5)*(s-1)/2. A centered resize alone displaces R and B oppositely.
    for y in range(2):
        for x in range(2):
            plane = mosaic[src.top+y:src.top+src.height:2, src.left+x:src.left+src.width:2]
            left = pad + (2*x-1)*(sx-1)/4
            top = pad + (2*y-1)*(sy-1)/4
            box = (left, top, left+plane.shape[1], top+plane.shape[0])
            image = Image.fromarray(np.pad(plane, pad, mode='edge'))
            reduced = image.resize((dst.width//2, dst.height//2), Image.Resampling.LANCZOS, box=box)
            output[y::2, x::2] = np.asarray(reduced)
    np.minimum(output, white_level, out=output)
    active = SensorCrop(0, 0, dst.width, dst.height)
    bounds = dict(x0=0, y0=0, x1=dst.width-1, y1=dst.height-1)
    grid = CropGeometry(output.shape, active, active, active, bounds, dst)
    return output, grid
