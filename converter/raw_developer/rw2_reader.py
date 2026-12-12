"""Read native RW2 metadata and unpack its unmodified sensor mosaic."""
import json
from pathlib import Path
import sys

import rawpy

from lumix_raw_contract import (LensCalibrationData, LumixRawFrame, LumixRawMetadata, PhotoExifSummary,
                                SensorCrop, normalize_bayer_pattern, verify_neutral_conversion_sidecar)
from platform_support import exiftool_command, run_tool
from .inspect_raw_metadata import inspect
from .registry import default_model_registry


def metadata_command(home):
    return exiftool_command(home) + [
        '-config', '', '-j', '-n', '-ExifIFD:ISO', '-StandardOutputSensitivity', '-PhotoStyle', '-LensModel', '-ExposureTime', '-FNumber',
        '-FocalLength', '-FocalLengthIn35mmFormat', '-DateTimeOriginal']


def read_rw2_metadata(source: Path, *, registry=None, home=None, fields=None) -> dict:
    source = Path(source).expanduser().resolve()
    if source.suffix.lower() != '.rw2':
        raise ValueError('Expected a native Lumix RW2')
    registry = registry or default_model_registry()
    home = Path(home or getattr(sys, '_MEIPASS', Path(__file__).resolve().parents[1]))
    metadata = inspect(source)
    entries = metadata['root_ifd']
    tags = {int(name.split()[0], 16): v['value'] for name, v in entries.items() if v}
    model = tags.get(0x110)
    if not isinstance(model, str) or not registry.has(model):
        raise ValueError(f'不支持的松下机身：{model or "未知机型"}')
    profile = registry.get(model)
    if tags.get(15) != profile.pixel_max:
        raise ValueError(f'Unexpected RAW sampling maximum for {profile.model_id}')
    if fields is None:
        result = run_tool(metadata_command(home) + [str(source)], capture_output=True, timeout=45)
        if result.returncode:
            raise ValueError('无法读取 RW2 拍摄信息：' + result.stderr.strip())
        fields = json.loads(result.stdout)[0]
    if type(fields.get('PhotoStyle')) is not int:
        raise ValueError('Missing or unsupported source photo-style metadata')
    exif_iso = fields.get('ISO', tags[0x37])
    if exif_iso == 65535:
        exif_iso = fields.get('StandardOutputSensitivity', exif_iso)
    fields.update(Model=tags[0x110], ISO=exif_iso, Orientation=tags.get(0x112, 1))
    seconds = fields.get('ExposureTime')
    shutter = None
    if seconds and seconds > 0:
        shutter = f'1/{round(1/seconds)} s' if seconds < 0.5 else f'{seconds:g} s'
    def measure(field, unit):
        value = fields.get(field)
        return None if value is None else f'{value:g} {unit}'
    aperture = fields.get('FNumber')
    summary = PhotoExifSummary(camera=fields['Model'], lens=fields.get('LensModel'), iso=fields['ISO'],
                   shutter=shutter, aperture=f'f/{aperture:g}' if aperture else None,
                   focal_length=measure('FocalLength', 'mm'), focal_length_35mm=measure('FocalLengthIn35mmFormat', 'mm'),
                   taken_at=fields.get('DateTimeOriginal'), orientation=fields['Orientation'], source_kind='rw2')

    def blob(tag):
        entry = tags.get(tag)
        return bytes.fromhex(entry['hex']) if isinstance(entry, dict) and 'hex' in entry else None

    neutral = verify_neutral_conversion_sidecar(source, metadata['sha256'])
    lens = LensCalibrationData(blob(0x119), blob(0x11b), not neutral,
                               'verified-neutral-conversion' if neutral else None)
    return dict(camera_model=profile.model_id, black_level=tags[29], maxima=tuple(tags[i] for i in (14, 15, 16)),
                iso=tags[0x37], source_style=fields['PhotoStyle'], wb_levels=tuple(tags[i] for i in (36, 37, 38)),
                digital_gains=tuple(tags[i] for i in (24, 25, 26)), wb_info=blob(0x27), ctemp_tag=tags.get(0x11c),
                orientation=summary.orientation, exif=summary, lens=lens, source_sha256=metadata['sha256'],
                source_path=source)


def read_rw2_frame(source: Path, *, registry=None, home=None, progress=None, metadata=None) -> LumixRawFrame:
    registry = registry or default_model_registry()
    if metadata is None:
        if progress:
            progress('读取 RAW 与格调')
        metadata = read_rw2_metadata(source, registry=registry, home=home)
    profile = registry.get(metadata['camera_model'])
    if progress:
        progress('解包 RAW')
    with rawpy.imread(str(source)) as raw:
        pattern = normalize_bayer_pattern(raw.raw_pattern, raw.color_desc)
        if pattern != profile.bayer_pattern:
            raise ValueError(f'Unexpected {pattern} Bayer pattern for {profile.model_id}')
        mosaic = raw.raw_image.copy()
        size = raw.sizes
        crop = SensorCrop(size.crop_left_margin, size.crop_top_margin, size.crop_width, size.crop_height)
    height, width = mosaic.shape
    return LumixRawFrame(LumixRawMetadata(**metadata, width=width, height=height, crop=crop,
                                          bayer_pattern=pattern), mosaic)
