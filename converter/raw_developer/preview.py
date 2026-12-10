"""Linear, as-shot-WB preview textures and the color tables consumed by Studio."""
from copy import deepcopy
from functools import lru_cache
from pathlib import Path
import struct
from threading import RLock

import cv2
import numpy as np
from lumix_raw_contract import LumixRawFrame, bayer_phase_xor
from . import rw2_reader
from .backend import DEFAULT_BUNDLE, Developer, _sha, _style_tables, adjustment_gains
from .cube_lut import CubeLUT, apply_layers
from .reference_lens import aberration_rates, distortion_rate
from .reference_raw_state import style_weight
from .reference_wb import pack_anchors
from .registry import default_model_registry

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


def _crop_rect(mosaic, crop):
    left, top, width, height = (crop[k] for k in ('left', 'top', 'width', 'height'))
    if min(left, top) < 0 or min(width, height) < 2 or left+width > mosaic.shape[1] or top+height > mosaic.shape[0]:
        raise ValueError('Invalid RAW crop')
    return left, top, width, height


def _quad_rgb(sub, black, clamp_black, bayer_xor=0):
    rgb = np.empty((sub.shape[0]//2, sub.shape[1]//2, 3), dtype=np.float32)
    if bayer_xor == 0:
        rgb[..., 0] = sub[::2, ::2]
        np.add(sub[::2, 1::2], sub[1::2, ::2], dtype=np.float32, out=rgb[..., 1])
        rgb[..., 1] *= .5
        rgb[..., 2] = sub[1::2, 1::2]
    else:
        sites = (sub[::2, ::2], sub[::2, 1::2], sub[1::2, ::2], sub[1::2, 1::2])
        rgb[..., 0] = sites[bayer_xor]
        np.add(sites[1 ^ bayer_xor], sites[2 ^ bayer_xor], dtype=np.float32, out=rgb[..., 1])
        rgb[..., 1] *= .5
        rgb[..., 2] = sites[3 ^ bayer_xor]
    rgb -= np.float32(black)
    if clamp_black:
        np.maximum(rgb, 0, out=rgb)
    return rgb


def _quad_preview(mosaic, crop, black, dimensions, *, clamp_black=False, bayer_xor=0):
    left, top, width, height = _crop_rect(mosaic, crop)
    y0, x0 = top & ~1, left & ~1
    y1 = min(mosaic.shape[0], top + height + 1) & ~1
    x1 = min(mosaic.shape[1], left + width + 1) & ~1
    rgb = _quad_rgb(mosaic[y0:y1, x0:x1], black, clamp_black, bayer_xor)
    return cv2.resize(rgb, dimensions, interpolation=cv2.INTER_AREA)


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


def _rw2_lens_quad_preview(mosaic, crop, black, dimensions, dist_blob, ca_blob, bayer_xor=0):
    """Back-map the crop through LensD and LensA on the full-sensor quad grid."""
    left, top, width, height = _crop_rect(mosaic, crop)
    sh, sw = mosaic.shape
    rgb = _quad_rgb(mosaic[:(sh & ~1), :(sw & ~1)], black, True, bayer_xor)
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
        sx, sy = site
        xmap, ymap = np.broadcast_arrays((x - np.float32(sx)) * np.float32(0.5),
                                         (y - np.float32(sy)) * np.float32(0.5))
        return cv2.remap(image, np.ascontiguousarray(xmap, dtype=np.float32),
                         np.ascontiguousarray(ymap, dtype=np.float32),
                         cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)

    red_site = bayer_xor & 1, bayer_xor >> 1
    blue_site = 1 - red_site[0], 1 - red_site[1]
    warped = np.empty(((height + 1)//2, (width + 1)//2, 3), dtype=np.float32)
    warped[..., 1] = remap(rgb[..., 1], gx, gy, (0.5, 0.5))
    if ca_blob and len(ca_blob) == 64 and ca_blob[29] == 1:
        red, blue = aberration_rates(ca_blob, sw, sh)
        dx, dy = gx - cx, gy - cy
        for channel, site, rates in ((0, red_site, red), (2, blue_site, blue)):
            # Query LensA at quad center (gx, gy), then sample each Bayer lattice (R=0, G=0.5, B=1).
            factor = _radial_factor(dx, dy, radius, rates)
            warped[..., channel] = remap(rgb[..., channel], dx * factor + cx, dy * factor + cy, site)
    else:
        warped[..., 0] = remap(rgb[..., 0], gx, gy, red_site)
        warped[..., 2] = remap(rgb[..., 2], gx, gy, blue_site)
    return cv2.resize(warped, dimensions, interpolation=cv2.INTER_AREA)


class PreviewEngine:
    def __init__(self, bundle=None, *, registry=None, max_full_cache=16, max_thumb_cache=256):
        self.registry = registry or default_model_registry()
        self._raw_lock = RLock()
        self._style_lock = RLock()
        self._metadata = lru_cache(maxsize=1024)(lambda key: rw2_reader.read_rw2_metadata(key[0], registry=self.registry))
        self._full = lru_cache(maxsize=max_full_cache)(self._decode)
        self._thumb = lru_cache(maxsize=max_thumb_cache)(self._decode)
        self._style = lru_cache(maxsize=64)(self._read_style)
        self._tone = lru_cache(maxsize=192)(self._read_tone)
        self._framework_hash = lru_cache(maxsize=1)(lambda key: _sha(key[0]))
        self.set_bundle(bundle)

    def set_bundle(self, bundle):
        with self._style_lock:
            self.bundle = DEFAULT_BUNDLE if bundle is None or not str(bundle).strip() else Path(bundle).expanduser()
            for cache in (self._style, self._tone, self._framework_hash):
                cache.cache_clear()

    def bundle_status(self, camera_model=None):
        profile = self.registry.get(camera_model or self.registry.default_model_id())
        with self._style_lock:
            styles = Developer(self.bundle, registry=self.registry).styles(profile.model_id)
            valid = profile.bundle_tone_valid(self.bundle, hash_fn=lambda p: self._framework_hash(_file_key(p)))
            bundled = self.bundle.resolve() == DEFAULT_BUNDLE.resolve()
            return dict(model_id=profile.model_id, display_name=profile.display_name, bundle_path=str(self.bundle),
                        bundled=bundled, available=bool(styles), styles=styles, style_groups=profile.style_groups,
                        framework_valid=valid, missing_reason=None if styles else
                        f'未在 {self.bundle} 找到 {profile.display_name} 照片格调资源')

    def _read_style(self, model_id, style_id):
        parts = []
        for table in _style_tables(self.registry.get(model_id).style_paths(self.bundle, style_id)):
            values = np.asarray(table.values, dtype='<f4')
            if table.kind == 1:
                packed = np.ones((33**3, 4), dtype='<f4')
                packed[:, :3] = values.reshape(-1, 3)
                values = packed
            parts.append(values.tobytes())
        return b''.join(parts)

    def _read_tone(self, model_id, _source_key, iso_name, target):
        tone = self.registry.get(model_id).low_iso_tone(
            self.bundle, iso_name, target, hash_fn=lambda p: self._framework_hash(_file_key(p)))
        return np.asarray(tone, dtype='<f4').tobytes()

    def style_pack(self, style_id, *, camera_model=None, iso=800, source_style=1):
        profile = self.registry.get(camera_model or self.registry.default_model_id())
        if style_id not in profile.styles:
            raise ValueError(f'Unknown photo style: {style_id}')
        target = profile.styles[style_id][0]
        policy = profile.style_policy(int(iso), int(source_style), target)
        enabled = bool(policy['valid_tone_correct'])
        with self._style_lock:
            tables = self._style(profile.model_id, style_id)
            if enabled:
                source = profile.low_iso_tone_source(self.bundle)
                tone = self._tone(profile.model_id, _file_key(source), policy['prelut_iso_name'], target)
            else:
                tone = np.linspace(0, 1, 2048, dtype='<f4').tobytes()
        return dict(style_id=style_id, vlog_clip=policy['vlog_clip'], tone_enabled=enabled,
                    gamma_floats=2048, cube_size=33, tone_floats=2048), tables + tone

    @staticmethod
    def _rw2_key(source):
        key = _file_key(source)
        try:
            sidecar = _file_key(key[0].with_suffix('.json'))
        except FileNotFoundError:
            sidecar = None
        return (*key, sidecar)

    def inspect_rw2_meta(self, source):
        with self._raw_lock:
            info = self._metadata(self._rw2_key(source))
            return dict(info['exif'].as_dict(), camera_model=info['camera_model'])

    def preview_rw2(self, source, *, size='full'):
        if size not in ('full', 'thumb'):
            raise ValueError('Unknown preview size')
        with self._raw_lock:
            cache = self._full if size == 'full' else self._thumb
            meta, data = cache(self._rw2_key(source), size)
            return deepcopy(meta), data

    def _decode(self, key, size):
        frame = rw2_reader.read_rw2_frame(key[0], registry=self.registry, metadata=self._metadata(key))
        return self.preview_from_frame(frame, size=size)

    def preview_from_frame(self, frame: LumixRawFrame, *, size='full'):
        if size not in ('full', 'thumb'):
            raise ValueError('Unknown preview size')
        meta = frame.metadata
        profile = self.registry.get(meta.camera_model)
        phase = bayer_phase_xor(meta.bayer_pattern)
        iso, source_style, orientation, ctemp = meta.iso, meta.source_style, meta.orientation, meta.ctemp_tag
        width, height = meta.crop.width, meta.crop.height
        crop = meta.crop.as_dict()
        _crop_rect(frame.mosaic, crop)
        max_edge = 1536 if size == 'full' else 340
        scale = min(1., max_edge / max(width, height))
        dims = max(16, round(width*scale)), max(16, round(height*scale))
        lens = meta.lens
        dist, ca = lens.distortion_blob, lens.aberration_blob
        lens_corrected = bool(profile.lens_correction_supported and lens.correction_allowed and
                              ((dist and len(dist) == 32 and dist[14] == 1) or (ca and len(ca) == 64 and ca[29] == 1)))
        if lens_corrected:
            rgb = _rw2_lens_quad_preview(frame.mosaic, crop, meta.black_level, dims, dist, ca, phase)
        else:
            rgb = _quad_preview(frame.mosaic, crop, meta.black_level, dims, clamp_black=True, bayer_xor=phase)
        wr, wb, _, green = profile.wb_outputs(iso, source_style, meta.wb_levels, meta.digital_gains)
        anchors = profile.parse_wb_info(meta.wb_info)
        as_shot_kelvin, as_shot_dbb = profile.wb_calc(anchors).wb_to_kelvin(wr, wb)
        _, weight = style_weight(ctemp_tag=ctemp, fallback_kelvin=as_shot_kelvin)
        rgb *= np.array([wr, 1, wb], dtype=np.float32)
        rgb /= np.float32(profile.pixel_max)
        oriented = _orient_array(rgb, orientation)
        rgba = np.ones((*oriented.shape[:2], 4), dtype='<f2')
        rgba[..., :3] = np.clip(oriented, 0, 65000)
        output_size = [height, width] if orientation >= 5 else [width, height]
        return dict(width=rgba.shape[1], height=rgba.shape[0], format='rgba16f', green_gain=green,
                    style_weight=weight, iso=iso, source_style=source_style,
                    ctemp_tag=ctemp, orientation=orientation, output_size=output_size,
                    as_shot_wb=[float(wr), float(wb)], as_shot_kelvin=as_shot_kelvin,
                    as_shot_dbb=as_shot_dbb, wb_anchors=list(pack_anchors(anchors)), lens_corrected=lens_corrected,
                    source_kind=meta.exif.source_kind, camera_model=profile.model_id, exif=meta.exif.as_dict()), rgba.tobytes()


def render_preview_cpu_rgb8(preview_meta, rgba16f_bytes, style_meta, style_bytes, *,
                            exposure_ev=0., wb_temp=0., wb_tint=0., wb_kelvin=None, wb_dbb=None, luts=(), registry=None):
    """Reference for sampling the wire textures. luts contains (CubeLUT, strength) pairs."""
    registry = registry or default_model_registry()
    profile = registry.get(preview_meta.get('camera_model') or 'DC-S5M2')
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
                                    wb_kelvin=wb_kelvin, wb_dbb=wb_dbb, camera_model=profile.model_id, registry=registry)
    rgb *= np.asarray((wr, 1, wb), dtype=np.float32)
    rgb = np.clip(np.clip(rgb, 0, 1)*profile.cnv2_brightness(user, preview_meta['green_gain']), 0, 1)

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
