import json
from pathlib import Path

import cv2
import numpy as np
from PIL import Image
import rawpy

from lumix_raw_contract import SensorCrop, kelvin_position, normalize_bayer_pattern
from ..assets_loader import HOME
from ..mappers.pcs_matrix import load_pcs_calibration
from ..models import CodecParameters
from . import rw2_container as container
from .base import TargetLumixSpec, TargetLumixWriter
from .templates import Rw2TemplateProvider, S5M2TemplateProvider, S5M2_ASSETS

XYZ_TO_SRGB = np.array([[3.2404542, -1.5371385, -.4985314], [-.969266, 1.8760108, .041556],
                        [.0556434, -.2040259, 1.0572252]])


def _srgb_lut():
    x = np.minimum(np.arange(65536), 4095) / 4095.
    return np.rint(255*np.where(x <= .0031308, 12.92*x, 1.055*x**(1/2.4)-.055)).astype(np.uint8)


SRGB_LUT = _srgb_lut()


def cropped_preview(preview, size, crop):
    if preview.shape[:2] == (size.height, size.width):
        x = crop['left'] - size.left_margin
        y = crop['top'] - size.top_margin
        preview = preview[y:y+crop['height'], x:x+crop['width']]
    if preview.shape[:2] != (crop['height'], crop['width']):
        raise RuntimeError('RAW 预览裁切越界，未保存输出')
    return preview


def verify_crop(size, crop):
    if (size.crop_left_margin, size.crop_top_margin, size.crop_width, size.crop_height) != (
            crop['left'], crop['top'], crop['width'], crop['height']):
        raise RuntimeError('RAW 裁切信息回读校验失败，未保存输出')


class S5M2Rw2Writer(TargetLumixWriter):
    def __init__(self, *, spec_path: Path | None = None, template_provider: Rw2TemplateProvider | None = None,
                 home: Path | None = None, pcs_calibration=None):
        path = spec_path or Path(home or HOME)/S5M2_ASSETS/'spec.json'
        fields = json.loads(path.read_text(encoding='utf-8'))
        iso_anchors = tuple(fields.pop('iso_anchors'))
        for key in ('coded_size', 'active_max_size', 'active_inset'):
            fields[key] = tuple(fields[key])
        xyz = fields['xyz_to_cam'] = np.asarray(fields['xyz_to_cam'])
        self.spec = TargetLumixSpec(**fields)
        pcs_path = path.parent/'pcs.json'
        self.pcs_calibration = (load_pcs_calibration(pcs_path) if pcs_calibration is None and pcs_path.is_file()
                                else pcs_calibration)
        self.template_provider = (template_provider if template_provider is not None
                                  else S5M2TemplateProvider(home=home, iso_anchors=iso_anchors))
        self.cam_to_xyz = np.linalg.inv(xyz)
        self.cam_to_srgb = XYZ_TO_SRGB @ self.cam_to_xyz
        self.cam_to_srgb /= self.cam_to_srgb.sum(axis=1, keepdims=True)

    def estimate_ctemp_position(self, wb_levels):
        wb = np.asarray(wb_levels, dtype=float)
        if wb.shape != (3,) or not np.all(np.isfinite(wb) & (wb > 0)):
            raise ValueError('无效的目标白平衡')
        xyz = self.cam_to_xyz @ (wb[1]/wb)
        total = xyz.sum()
        kelvin = 5000.
        if total > 0:
            x, y = xyz[:2]/total
            if abs(.1858-y) >= 1e-6:
                n = (x-.3320)/(.1858-y)
                kelvin = np.clip(((449*n+3525)*n+6823.3)*n+5520.33, 1800., 25000.)
        return kelvin_position(kelvin)

    def browsing_preview(self, mosaic, crop, wb):
        if isinstance(crop, dict):
            crop = SensorCrop(**crop)
        x, y = crop.left, crop.top
        active = np.ascontiguousarray(mosaic[y:y+crop.height, x:x+crop.width])
        rgb = cv2.cvtColor(active, cv2.COLOR_BayerRGGB2RGB_EA)
        linear = self.cam_to_srgb*(np.asarray(wb)/wb[1])*(4095./self.spec.target_ceiling)
        affine = np.column_stack((linear, -self.spec.pedestal*linear.sum(axis=1))).astype(np.float32)
        return Image.fromarray(cv2.LUT(cv2.transform(rgb, affine), SRGB_LUT))

    def prepare_metadata(self, prefix, app, exif, wb, lens_policy, crop, ctemp_position, *, default_lens_name):
        container.prepare_metadata(prefix, app, exif, wb, lens_policy, crop, ctemp_position,
                                   coded_size=self.spec.coded_size, active_inset=self.spec.active_inset,
                                   min_processing_iso=self.spec.min_processing_iso, default_lens_name=default_lens_name)

    def codec_parameters(self, prefix):
        return CodecParameters(*container.codec_parameters(prefix, expected_size=self.spec.coded_size,
                                                            expected_bits=self.spec.bit_depth))

    assemble_rw2 = staticmethod(container.assemble)

    def verify_rw2(self, path, mosaic, crop, wb):
        with rawpy.imread(str(path)) as raw:
            if not np.array_equal(raw.raw_image, mosaic):
                raise RuntimeError('RAW 回读校验失败，未保存输出')
            if not np.allclose(raw.camera_whitebalance[:3], wb, atol=.01, rtol=0):
                raise RuntimeError('白平衡回读校验失败')
            verify_crop(raw.sizes, crop.as_dict())
            return normalize_bayer_pattern(raw.raw_pattern, raw.color_desc)
