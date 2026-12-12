import json
import math
import numpy as np

from lumix_raw_contract import PhotoExifSummary, SensorCrop, normalize_bayer_pattern
from platform_support import exiftool_command, run_tool
from ..models import CropGeometry, SourceRawInfo
from .base import SourceCameraAdapter, extract_libraw_xyz_to_cam


class NikonZfAdapter(SourceCameraAdapter):
    source_id = 'nikon_zf'
    brand = 'Nikon'
    display_name = 'Nikon Zf'
    extensions = ('.nef',)
    default_lens_name = 'Nikon lens'

    def matches_metadata(self, exif):
        return isinstance(exif.get('Model'), str) and exif['Model'].strip() in ('NIKON Z f', 'NIKON Zf')

    def metadata_command(self, home):
        fields = ('Make Model ISO Orientation ExposureTime ExposureProgram FNumber FocalLength '
                  'FocalLengthIn35mmFormat LensModel DateTimeOriginal CreateDate SubSecTimeOriginal '
                  'OffsetTime OffsetTimeOriginal OffsetTimeDigitized ExposureCompensation MeteringMode Flash').split()
        return exiftool_command(home) + ['-config', '', '-charset', 'filename=UTF8', '-j', '-n',
                                        *['-' + field for field in fields]]

    def read_metadata(self, path, *, home):
        cmd = self.metadata_command(home) + [str(path)]
        result = run_tool(cmd, capture_output=True, timeout=45)
        if result.returncode:
            raise ValueError('无法读取拍摄信息：' + result.stderr.strip())
        return self.normalize_metadata(json.loads(result.stdout)[0])

    @staticmethod
    def normalize_metadata(exif):
        iso = exif.get('ISO')
        if isinstance(iso, (int, float)) and math.isfinite(iso) and 1 <= iso <= 1000000:
            exif['ISO'] = int(iso)
        else:
            exif['ISO'] = None
        if exif.get('Orientation') not in range(1, 9):
            exif['Orientation'] = 1
        return exif

    @staticmethod
    def source_levels(raw):
        black = np.asarray(raw.black_level_per_channel, dtype=float)
        if (raw.white_level not in (4095, 16383) or black.shape != (4,) or
                not np.all((black >= 0) & (black < raw.white_level)) or
                not np.array_equal(raw.raw_pattern, [[0, 1], [3, 2]]) or
                normalize_bayer_pattern(raw.raw_pattern, getattr(raw, 'color_desc', b'RGBG')) != 'RGGB' or
                raw.sizes.left_margin % 2 or raw.sizes.top_margin % 2):
            raise ValueError('目前支持 Zf 12 或 14 位 RGGB NEF；请检查排列、边界和黑电平。')
        scale = 4.0 if raw.white_level == 4095 else 1.0
        return black[[0, 1, 3, 2]], scale, float(raw.white_level - black.mean()) * scale

    def read_raw_info(self, raw):
        black, scale, ceiling = self.source_levels(raw)
        return SourceRawInfo(black, raw.white_level, scale, ceiling, 'RGGB',
                             raw.raw_image_visible.shape, list(raw.camera_whitebalance),
                             xyz_to_cam=extract_libraw_xyz_to_cam(raw))

    def compute_crop_geometry(self, sizes, visible_shape, target):
        height, width = visible_shape
        x = sizes.crop_left_margin - sizes.left_margin
        y = sizes.crop_top_margin - sizes.top_margin
        w, h = sizes.crop_width, sizes.crop_height
        if (visible_shape != (sizes.height, sizes.width) or not 4 <= width <= 6064 or
                not 4 <= height <= 4040 or width % 2 or height % 2 or sizes.pixel_aspect != 1):
            raise ValueError('NEF 的 RAW 尺寸或像素比例不受支持。')
        if (x < 0 or y < 0 or x % 2 or y % 2 or not 4 <= w <= 6048 or not 4 <= h <= 4032 or
                x + w > width or y + h > height):
            raise ValueError('NEF 的有效裁切区域缺失或超出 RAW 边界，无法安全转换。')
        aw, ah = target.active_max_size
        ix, iy = target.active_inset
        ow, oh = min(w, aw), min(h, ah)
        if w == h:
            ow = oh = min(ow, oh)
        ow -= ow % 2
        oh -= oh % 2
        ex, ey = x + 2*((w-ow)//4), y + 2*((h-oh)//4)
        mx, my = ix if ow == aw else 0, iy if oh == ah else 0
        optical = dict(x0=max(0, ex-mx), y0=max(0, ey-my),
                       x1=min(width-1, ex+ow+mx-1), y1=min(height-1, ey+oh+my-1))
        return CropGeometry(visible_shape, SensorCrop(sizes.crop_left_margin, sizes.crop_top_margin, w, h),
                            SensorCrop(x, y, w, h), SensorCrop(ex, ey, ow, oh), optical,
                            SensorCrop(ix + 2*((aw-ow)//4), iy + 2*((ah-oh)//4), ow, oh))

    def format_exif_summary(self, exif, path):
        if exif.get('ISO') is None:
            raise ValueError('NEF 中没有有效的 ISO 信息')
        seconds = exif.get('ExposureTime')
        shutter = None
        if seconds and seconds > 0:
            shutter = f'1/{round(1/seconds)} s' if seconds < .5 else f'{seconds:g} s'

        def length(field):
            value = exif.get(field)
            return None if value is None else f'{value:g} mm'

        aperture = exif.get('FNumber')
        return PhotoExifSummary(exif['Model'], exif.get('LensModel'), exif['ISO'], shutter,
                                f'f/{aperture:g}' if aperture else None, length('FocalLength'),
                                length('FocalLengthIn35mmFormat'), exif.get('DateTimeOriginal'),
                                exif['Orientation'], path.suffix.lower()[1:])
