"""Linear, as-shot-WB preview textures and the color tables consumed by Studio."""
from copy import deepcopy
from functools import lru_cache
import json
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
from threading import RLock
import zlib

import cv2
import numpy as np
import rawpy

import converter
from platform_support import encoder_path, exiftool_command, run_tool
from rw2 import root
from .backend import (DEFAULT_BUNDLE, PRELUT_FILE, Developer, RenderOptions, STYLES, _BINARY,
                      _bundle_tone_valid, _calibrated_tone_from_bundle,
                      _effective_lens_options, _sha, _style_paths, _style_tables, adjustment_gains)
from .cube_lut import CubeLUT, apply_layers
from .inspect_raw_metadata import inspect
from .reference_lens import aberration_rates, distortion_rate
from .reference_raw_state import (s5m2_cnv2_brightness, s5m2_style_policy,
                                  s5m2_wb_outputs, style_weight)
from .reference_wb import pack_anchors, parse_wb_info, s5m2_wb_calc


STYLE_GROUPS = {
    'standard': ('standard', 'natural', 'vivid', 'landscape', 'portrait', 'flat'),
    'cinema': ('vlog', '709like', 'cinelike_d2', 'cinelike_v2', 'l_classicneo'),
    'monochrome': ('monochrome', 'l_monochrome', 'l_monochrome_d', 'l_monochrome_s', 'leica_monochrome'),
}


def _orient_array(arr, orientation):
    if orientation not in range(1, 9):
        raise ValueError('EXIF orientation must be 1–8')
    if orientation >= 5:
        arr = arr.swapaxes(0, 1)
    if orientation in (3, 4, 7, 8):
        arr = arr[::-1]
    if orientation in (2, 3, 6, 7):
        arr = arr[:, ::-1]
    return arr


def _file_key(source):
    path = Path(source).expanduser().resolve(strict=True)
    stat = path.stat()
    return path, stat.st_mtime_ns, stat.st_size


@lru_cache(maxsize=16)
def _template(template_id):
    path = converter.HOME / 'assets/templates' / f'{template_id}.prefix.z'
    tags = root(zlib.decompress(path.read_bytes()))
    return tuple(tags.get(i) for i in (24, 25, 26))


def _metadata(key):
    source = key[0]
    kind = source.suffix.lower()
    if kind == '.nef':
        fields = converter.metadata(source)
        tags = {}
    elif kind == '.rw2':
        metadata = inspect(source)
        entries = metadata['root_ifd']
        tags = {int(name.split()[0], 16): v['value'] for name, v in entries.items() if v}
        tags['_sha256'] = metadata['sha256']
        if tags.get(0x110) != 'DC-S5M2' or tags.get(15) != 16383:
            raise ValueError('Expected 14-bit S5M2-compatible RW2')
        command = exiftool_command(converter.HOME) + [
            '-config', '', '-j', '-n', '-ExifIFD:ISO', '-StandardOutputSensitivity', '-PhotoStyle', '-LensModel', '-ExposureTime', '-FNumber',
            '-FocalLength', '-FocalLengthIn35mmFormat', '-DateTimeOriginal', str(source)]
        result = run_tool(command, capture_output=True, timeout=45)
        if result.returncode:
            raise ValueError('无法读取 RW2 拍摄信息：' + result.stderr.strip())
        fields = json.loads(result.stdout)[0]
        if fields.get('PhotoStyle') not in range(28):
            raise ValueError('Missing or unsupported source photo-style metadata')
        exif_iso = fields.get('ISO', tags[0x37])
        if exif_iso == 65535:
            exif_iso = fields.get('StandardOutputSensitivity', exif_iso)
        fields.update(Model=tags[0x110], ISO=exif_iso, Orientation=tags.get(0x112, 1))
    else:
        raise ValueError('Choose a Nikon Zf NEF or S5M2-compatible RW2')
    seconds = fields.get('ExposureTime')
    shutter = None
    if seconds and seconds > 0:
        shutter = f'1/{round(1/seconds)} s' if seconds < 0.5 else f'{seconds:g} s'
    def measure(field, unit):
        value = fields.get(field)
        return None if value is None else f'{value:g} {unit}'
    aperture = fields.get('FNumber')
    summary = dict(camera=fields['Model'], lens=fields.get('LensModel'), iso=fields['ISO'],
                   shutter=shutter, aperture=f'f/{aperture:g}' if aperture else None,
                   focal_length=measure('FocalLength', 'mm'), focal_length_35mm=measure('FocalLengthIn35mmFormat', 'mm'),
                   taken_at=fields.get('DateTimeOriginal'), orientation=fields['Orientation'], source_kind=kind[1:])
    return fields, tags, summary


def _crop_rect(mosaic, crop):
    left, top, width, height = (crop[k] for k in ('left', 'top', 'width', 'height'))
    if min(left, top) < 0 or min(width, height) < 2 or left+width > mosaic.shape[1] or top+height > mosaic.shape[0]:
        raise ValueError('Invalid RAW crop')
    return left, top, width, height


def _quad_rgb(sub, black, clamp_black):
    rgb = np.empty((sub.shape[0]//2, sub.shape[1]//2, 3), dtype=np.float32)
    rgb[..., 0] = sub[::2, ::2]
    np.add(sub[::2, 1::2], sub[1::2, ::2], dtype=np.float32, out=rgb[..., 1])
    rgb[..., 1] *= .5
    rgb[..., 2] = sub[1::2, 1::2]
    rgb -= np.float32(black)
    if clamp_black:
        np.maximum(rgb, 0, out=rgb)
    return rgb


def _quad_preview(mosaic, crop, black, dimensions, *, clamp_black=False):
    left, top, width, height = _crop_rect(mosaic, crop)
    y0, x0 = top & ~1, left & ~1
    y1 = min(mosaic.shape[0], top + height + 1) & ~1
    x1 = min(mosaic.shape[1], left + width + 1) & ~1
    rgb = _quad_rgb(mosaic[y0:y1, x0:x1], black, clamp_black)
    return cv2.resize(rgb, dimensions, interpolation=cv2.INTER_AREA)


def _enabled_lens_blob(tag, length, flag):
    try:
        blob = bytes.fromhex(tag['hex'])
    except (KeyError, TypeError, ValueError):
        return None
    return blob if len(blob) == length and blob[flag] == 1 else None


def _radial_factor(x, y, radius, rates):
    table = np.asarray(rates, dtype=np.float32)
    at = np.sqrt(x*x + y*y)
    at *= len(table) - 1
    at /= np.float32(radius)
    np.minimum(at, len(table) - 1, out=at)
    index = at.astype(np.int32)
    lower = table[index]
    rate = lower + (table[np.minimum(index + 1, len(table) - 1)] - lower) * (at - index.astype(np.float32))
    return 1 + rate


def _rw2_lens_quad_preview(mosaic, crop, black, dimensions, dist_blob, ca_blob):
    """Back-map the crop through LensD and LensA on the full-sensor quad grid."""
    left, top, width, height = _crop_rect(mosaic, crop)
    sh, sw = mosaic.shape
    rgb = _quad_rgb(mosaic[:(sh & ~1), :(sw & ~1)], black, True)
    cx, cy = sw / 2, sh / 2
    radius = np.hypot(cx, cy)
    gx = left + np.arange(0, width, 2, dtype=np.float32)[None, :] + 0.5
    gy = top + np.arange(0, height, 2, dtype=np.float32)[:, None] + 0.5
    if dist_blob and len(dist_blob) == 32 and dist_blob[14] == 1:
        values = struct.unpack('<16h', dist_blob)
        rates = distortion_rate([values[i] for i in (5, 8, 4, 11)])
        dx, dy = gx - cx, gy - cy
        factor = _radial_factor(dx, dy, radius, rates)
        gx, gy = dx * factor + cx, dy * factor + cy

    def remap(image, x, y, site):
        xmap, ymap = np.broadcast_arrays((x - np.float32(site)) * np.float32(0.5),
                                         (y - np.float32(site)) * np.float32(0.5))
        return cv2.remap(image, np.ascontiguousarray(xmap, dtype=np.float32),
                         np.ascontiguousarray(ymap, dtype=np.float32),
                         cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)

    warped = np.empty(((height + 1)//2, (width + 1)//2, 3), dtype=np.float32)
    warped[..., 1] = remap(rgb[..., 1], gx, gy, 0.5)
    if ca_blob and len(ca_blob) == 64 and ca_blob[29] == 1:
        red, blue = aberration_rates(ca_blob, sw, sh)
        dx, dy = gx - cx, gy - cy
        for channel, site, rates in ((0, 0.0, red), (2, 1.0, blue)):
            # Query LensA at quad center (gx, gy), then sample each Bayer lattice (R=0, G=0.5, B=1).
            factor = _radial_factor(dx, dy, radius, rates)
            warped[..., channel] = remap(rgb[..., channel], dx * factor + cx, dy * factor + cy, site)
    else:
        warped[..., 0] = remap(rgb[..., 0], gx, gy, 0.0)
        warped[..., 2] = remap(rgb[..., 2], gx, gy, 1.0)
    return cv2.resize(warped, dimensions, interpolation=cv2.INTER_AREA)


def _nef_mosaic(mosaic, geometry, black, scale, ceiling, matrix):
    encoder = encoder_path(converter.HOME)
    if not encoder.is_file():
        return _nef_mosaic_numpy(mosaic, geometry, black, scale, ceiling, matrix)
    crop = geometry['source_effective_crop']
    w, h = crop['width'], crop['height']
    with TemporaryDirectory(prefix='zf2lumix-preview-') as directory:
        work = Path(directory)
        source, params, output = work/'src.u16', work/'params.txt', work/'mapped.u16'
        np.ascontiguousarray(mosaic).tofile(source)
        converter.write_mapping_params(params, geometry, black, scale, ceiling, matrix, (w, h), (0, 0))
        result = run_tool([encoder, '--map', source, params, output], capture_output=True, timeout=180)
        if result.returncode:
            raise RuntimeError('RAW 预览映射失败：' + result.stderr.strip())
        return np.fromfile(output, dtype=np.uint16).reshape(h, w)


def _nef_mosaic_numpy(mosaic, geometry, black, scale, ceiling, matrix):
    """Map native sites before averaging preview quads, including the two-pixel MHC halo."""
    crop, optical = geometry['source_effective_crop'], geometry['source_optical_bounds']
    w, h = crop['width'], crop['height']

    def indices(origin, length, lo, hi):
        idx = np.arange(origin - 2, origin + length + 2)
        return np.where(idx < lo, lo + (idx & 1), np.where(idx > hi, hi - 1 + (idx & 1), idx))

    xs = indices(crop['left'], w, optical['x0'], optical['x1'])
    ys = indices(crop['top'], h, optical['y0'], optical['y1'])
    output = np.empty((h, w), np.uint16)
    for start in range(0, h, 128):
        end = min(start + 128, h)
        tile = mosaic[np.ix_(ys[start:end+4], xs)].astype(np.float32)
        for phase, level in enumerate(black):
            tile[phase//2::2, phase%2::2] -= np.float32(level)
        tile *= scale
        for phase, col in enumerate((0, 1, 1, 2)):
            y, x = 2 + phase//2, 2 + phase%2
            def tap(dy, dx):
                return tile[y+dy:y+dy+end-start:2, x+dx:x+dx+w:2]
            center = tap(0, 0)
            v2, h2 = tap(-2, 0) + tap(2, 0), tap(0, -2) + tap(0, 2)
            v1, h1 = tap(-1, 0) + tap(1, 0), tap(0, -1) + tap(0, 1)
            diag = tap(-1, -1) + tap(-1, 1) + tap(1, -1) + tap(1, 1)
            def missing(total):
                return np.clip(total * .125, 0, ceiling)
            if col == 1:
                horizontal = missing(5*center + .5*v2 - (h2+diag) + 4*h1)
                vertical = missing(5*center + .5*h2 - (v2+diag) + 4*v1)
                channels = (horizontal, center, vertical) if phase == 1 else (vertical, center, horizontal)
            else:
                green = missing(4*center - (v2+h2) + 2*(v1+h1))
                opposite = missing(6*center - 1.5*(v2+h2) + 2*diag)
                channels = (center, green, opposite) if phase == 0 else (opposite, green, center)
            rgb = np.stack(channels, axis=-1)
            mapped = converter.apply_highlight_rolloff(rgb, matrix, ceiling)[..., col]
            output[start+phase//2:end:2, phase%2::2] = np.clip(np.rint(mapped+512), 0, 16383)
    return output


class PreviewEngine:
    def __init__(self, bundle=None, *, max_full_cache=16, max_thumb_cache=256):
        self._raw_lock = RLock()
        self._style_lock = RLock()
        self._metadata = lru_cache(maxsize=1024)(_metadata)
        self._full = lru_cache(maxsize=max_full_cache)(self._decode)
        self._thumb = lru_cache(maxsize=max_thumb_cache)(self._decode)
        self._style = lru_cache(maxsize=len(STYLES))(self._read_style)
        self._tone = lru_cache(maxsize=3*len(STYLES))(self._read_tone)
        self._framework_hash = lru_cache(maxsize=1)(lambda key: _sha(key[0]))
        self.set_bundle(bundle)

    def set_bundle(self, bundle):
        with self._style_lock:
            self.bundle = DEFAULT_BUNDLE if bundle is None or not str(bundle).strip() else Path(bundle).expanduser()
            for cache in (self._style, self._tone, self._framework_hash):
                cache.cache_clear()

    def bundle_status(self):
        with self._style_lock:
            styles = Developer(self.bundle).styles()
            for style in styles:
                style['group'] = next(k for k, names in STYLE_GROUPS.items() if style['id'] in names)
            valid = _bundle_tone_valid(self.bundle, hash_fn=lambda p: self._framework_hash(_file_key(p)))
            bundled = self.bundle.resolve() == DEFAULT_BUNDLE.resolve()
            return dict(bundle_path=str(self.bundle), bundled=bundled,
                        available=bool(styles), styles=styles, framework_valid=valid,
                        missing_reason=None if styles else f'未在 {self.bundle} 找到 S5M2 照片格调资源')

    def _read_style(self, style_id):
        parts = []
        for table in _style_tables(_style_paths(self.bundle, style_id)):
            values = np.asarray(table.values, dtype='<f4')
            if table.kind == 1:
                packed = np.ones((33**3, 4), dtype='<f4')
                packed[:, :3] = values.reshape(-1, 3)
                values = packed
            parts.append(values.tobytes())
        return b''.join(parts)

    def _read_tone(self, _source_key, iso_name, target):
        tone = _calibrated_tone_from_bundle(
            self.bundle, iso_name, target, hash_fn=lambda p: self._framework_hash(_file_key(p)))
        return np.asarray(tone, dtype='<f4').tobytes()

    def style_pack(self, style_id, *, iso=800, source_style=1):
        if style_id not in STYLES:
            raise ValueError(f'Unknown photo style: {style_id}')
        target = STYLES[style_id][0]
        policy = s5m2_style_policy(int(iso), int(source_style), target)
        enabled = bool(policy['valid_tone_correct'])
        with self._style_lock:
            tables = self._style(style_id)
            if enabled:
                prelut = self.bundle / PRELUT_FILE
                source = prelut if prelut.is_file() else self.bundle / _BINARY
                tone = self._tone(_file_key(source), policy['prelut_iso_name'], target)
            else:
                tone = np.linspace(0, 1, 2048, dtype='<f4').tobytes()
        return dict(style_id=style_id, vlog_clip=policy['vlog_clip'], tone_enabled=enabled,
                    gamma_floats=2048, cube_size=33, tone_floats=2048), tables + tone

    def inspect_photo_meta(self, source):
        with self._raw_lock:
            return self._metadata(_file_key(source))[2].copy()

    def preview_base(self, source, *, profile='auto', size='full'):
        if size not in ('full', 'thumb') or profile not in ('auto', 'daylight', 'lowlight'):
            raise ValueError('Unknown preview size or profile')
        with self._raw_lock:
            cache = self._full if size == 'full' else self._thumb
            meta, data = cache(_file_key(source), profile, 1536 if size == 'full' else 340)
            return deepcopy(meta), data

    def _decode(self, key, profile, max_edge):
        fields, tags, exif = self._metadata(key)
        kind, iso, orientation = exif['source_kind'], exif['iso'], exif['orientation']
        with rawpy.imread(str(key[0])) as raw:
            size = raw.sizes
            if kind == 'nef':
                black, bit_scale, src_ceiling = converter.source_levels(raw)
                visible = raw.raw_image_visible
                geometry = converter.crop_geometry(size, visible.shape)
                out = geometry['output_crop']
                matrix, wb, template, _, _ = converter.choose_profile(iso, raw.camera_whitebalance, profile)
                mosaic = _nef_mosaic(visible, geometry, black, bit_scale, src_ceiling, matrix)
                crop = dict(out, left=0, top=0)
                ctemp, digital = converter.estimate_ctemp_position(wb), _template(template)
                source_style, black_g = 1, 512
                iso = max(100, iso)
            else:
                if raw.raw_pattern is None or bytes(raw.color_desc[i] for i in raw.raw_pattern.flat) != b'RGGB':
                    raise ValueError('Only RGGB RAW mosaics are supported')
                mosaic = raw.raw_image
                crop = out = dict(left=size.crop_left_margin, top=size.crop_top_margin,
                                  width=size.crop_width, height=size.crop_height)
                iso = tags[0x37]
                source_style, black_g, ctemp = fields['PhotoStyle'], tags[29], tags.get(0x11c)
                wb, digital = (tuple(tags[i] for i in indexes) for indexes in ((36, 37, 38), (24, 25, 26)))
            width, height = out['width'], out['height']
            if min(width, height) <= 0:
                raise ValueError('RAW has no valid output crop')
            scale = min(1., max_edge / max(width, height))
            dims = max(16, round(width*scale)), max(16, round(height*scale))
            lens_corrected = False
            if kind == 'rw2' and _effective_lens_options(key[0], tags['_sha256'], RenderOptions())[0].lens_correction:
                dist_blob = _enabled_lens_blob(tags.get(0x119), 32, 14)
                ca_blob = _enabled_lens_blob(tags.get(0x11b), 64, 29)
                lens_corrected = bool(dist_blob or ca_blob)
            if lens_corrected:
                rgb = _rw2_lens_quad_preview(mosaic, crop, black_g, dims, dist_blob, ca_blob)
            else:
                rgb = _quad_preview(mosaic, crop, black_g, dims, clamp_black=True)
        wr, wb, _, green = s5m2_wb_outputs(iso, source_style, tuple(map(int, wb)), digital)
        anchors = parse_wb_info(tags.get(0x27) if kind == 'rw2' else None)
        as_shot_kelvin, as_shot_dbb = s5m2_wb_calc(anchors).wb_to_kelvin(wr, wb)
        _, weight = style_weight(ctemp_tag=ctemp, fallback_kelvin=as_shot_kelvin)
        rgb *= np.array([wr, 1, wb], dtype=np.float32)
        rgb /= np.float32(16383)
        oriented = _orient_array(rgb, orientation)
        rgba = np.ones((*oriented.shape[:2], 4), dtype='<f2')
        rgba[..., :3] = np.clip(oriented, 0, 65000)
        output_size = [height, width] if orientation >= 5 else [width, height]
        return dict(width=rgba.shape[1], height=rgba.shape[0], format='rgba16f', green_gain=green,
                    style_weight=weight, iso=iso, source_style=source_style,
                    ctemp_tag=ctemp, orientation=orientation, output_size=output_size,
                    as_shot_wb=[float(wr), float(wb)], as_shot_kelvin=as_shot_kelvin,
                    as_shot_dbb=as_shot_dbb, wb_anchors=list(pack_anchors(anchors)), lens_corrected=lens_corrected,
                    source_kind=kind, profile=profile, exif=exif), rgba.tobytes()


def render_preview_cpu_rgb8(preview_meta, rgba16f_bytes, style_meta, style_bytes, *,
                            exposure_ev=0., wb_temp=0., wb_tint=0., wb_kelvin=None, wb_dbb=None, luts=()):
    """Reference for sampling the wire textures. luts contains (CubeLUT, strength) pairs."""
    h, w = preview_meta['height'], preview_meta['width']
    rgb = np.frombuffer(rgba16f_bytes, '<f2').reshape(h, w, 4)[..., :3].astype(np.float32)
    tables = np.frombuffer(style_bytes, '<f4')
    n = 33**3*4
    if tables.size != 4096 + 2*n:
        raise ValueError('Invalid photo-style pack length')
    gamma, low, high, tone = np.split(tables, [2048, 2048+n, 2048+2*n])
    weight = np.float32(preview_meta['style_weight'])
    values = (1-weight)*low.reshape(-1, 4)[:, :3] + weight*high.reshape(-1, 4)[:, :3]
    correction = CubeLUT('', values, (0, 0, 0), (1, 1, 1))
    user, wr, wb = adjustment_gains(exposure_ev, wb_temp, wb_tint,
                                    as_shot_wb=preview_meta.get('as_shot_wb'), wb_info=preview_meta.get('wb_anchors'),
                                    wb_kelvin=wb_kelvin, wb_dbb=wb_dbb)
    rgb *= np.asarray((wr, 1, wb), dtype=np.float32)
    rgb = np.clip(np.clip(rgb, 0, 1)*s5m2_cnv2_brightness(user, preview_meta['green_gain']), 0, 1)

    def curve(x, table):
        pos = np.clip(x, 0, 1)*np.float32(2047)
        i = np.minimum(pos.astype(np.int32), 2046)
        return table[i] + (table[i+1]-table[i])*(pos-i.astype(np.float32))

    if style_meta['tone_enabled']:
        y = rgb @ np.array([.299, .587, .114], dtype=np.float32)
        gain = np.divide(curve(y, tone), y, out=np.zeros_like(y), where=y > 0)
        rgb = np.clip(rgb*gain[..., None], 0, 1)
    styled = correction.sample(np.clip(curve(rgb, gamma), 0, 1))
    codes = np.trunc(np.clip(styled, 0, style_meta['vlog_clip']/4095)*4095)
    return np.trunc(apply_layers(codes / np.float32(4095), luts) * np.float32(255)).astype(np.uint8)
