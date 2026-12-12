"""Fit a single camera's measured PCS anchors from ColorChecker Classic RAWs."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile

import cv2
import numpy as np
from PIL import Image
import rawpy

from raw_converter import load_pcs_calibration
from raw_converter.mappers.pcs_matrix import BRADFORD, D65_KELVIN, D65_XYZ, PCS_VERSION, STDA_KELVIN, illuminant_white
from raw_converter.sources.base import extract_libraw_xyz_to_cam

PATCH_NAMES = (
    'Dark Skin', 'Light Skin', 'Blue Sky', 'Foliage', 'Blue Flower', 'Bluish Green',
    'Orange', 'Purplish Blue', 'Moderate Red', 'Purple', 'Yellow Green', 'Orange Yellow',
    'Blue', 'Green', 'Red', 'Yellow', 'Magenta', 'Cyan',
    'White', 'Neutral 8', 'Neutral 6.5', 'Neutral 5', 'Neutral 3.5', 'Black',
)
# Pascale (2006), Table 3 lower half, BabelColor average of 20 charts.
# https://babelcolor.com/index_htm_files/RGB%20Coordinates%20of%20the%20Macbeth%20ColorChecker.pdf#page=6
REFERENCE_LAB_D50 = np.array([
    [38.358, 13.802, 14.646], [66.056, 17.737, 17.848], [50.090, -4.407, -22.512],
    [43.204, -13.464, 21.730], [55.356, 8.891, -24.824], [70.700, -32.892, -0.240],
    [62.559, 35.135, 58.050], [40.178, 9.551, -44.289], [51.711, 47.694, 16.857],
    [30.375, 21.131, -20.309], [72.492, -23.462, 57.078], [71.963, 19.486, 67.998],
    [28.653, 15.600, -50.520], [55.046, -38.088, 31.617], [42.182, 54.893, 28.785],
    [82.230, 4.048, 79.844], [51.820, 49.787, -13.904], [50.555, -27.973, -28.139],
    [96.387, -0.404, 2.238], [81.014, -0.570, 0.180], [66.297, -0.434, -0.079],
    [50.830, -0.687, -0.268], [35.724, -0.521, -0.468], [20.706, 0.025, -0.447],
])
WHITE_D50 = np.array([0.9642119944211994, 1.0, 0.8251882845188288])
WHITE_D65 = D65_XYZ.copy()
SRGB_LUMINANCE = np.array([.212671, .715160, .072169])


def reference_xyz_d65() -> np.ndarray:
    """Return the 24 Macbeth patch references as D65/2° XYZ with white Y=1."""
    lightness, a, b = REFERENCE_LAB_D50.T
    fy = (lightness + 16) / 116
    fxyz = np.column_stack((fy + a / 500, fy, fy - b / 200))
    delta = 6 / 29
    xyz_d50 = WHITE_D50 * np.where(fxyz > delta, fxyz**3, 3 * delta**2 * (fxyz - 4 / 29))
    cone_scale = (BRADFORD @ WHITE_D65) / (BRADFORD @ WHITE_D50)
    adaptation = np.linalg.solve(BRADFORD, cone_scale[:, None] * BRADFORD)
    return xyz_d50 @ adaptation.T


REFERENCE_XYZ = reference_xyz_d65()
REFERENCE_XYZ.setflags(write=False)


def fit_weighted_matrix(source: np.ndarray, target: np.ndarray) -> tuple[np.ndarray, dict]:
    """Fit target = matrix @ source with target-norm weighting and unweighted RMSE."""
    source, target = np.asarray(source, dtype=float), np.asarray(target, dtype=float)
    if (source.ndim != 2 or source.shape != target.shape or source.shape[1] != 3
            or not np.isfinite(source).all() or not np.isfinite(target).all()):
        raise ValueError('Fit requires matching finite N x 3 source and target samples')
    weights = 1.0 / np.maximum(np.linalg.norm(target, axis=1), 0.025)
    row_matrix, _, rank, svals = np.linalg.lstsq(source * weights[:, None],
                                               target * weights[:, None], rcond=None)
    if rank != 3:
        raise ValueError('Rank-deficient PCS fit. Check that all 24 distinct patches were sampled.')
    determinant = float(np.linalg.det(row_matrix))
    if not np.isfinite(row_matrix).all() or not np.isfinite(determinant) or abs(determinant) < 1e-8:
        raise ValueError('Singular PCS matrix. Check chart alignment, exposure and lighting.')
    residual = source @ row_matrix - target
    return row_matrix.T, {
        'weights': weights.tolist(),
        'rank': int(rank),
        'design_singular_values': svals.tolist(),
        'determinant': determinant,
        'condition_number': float(np.linalg.cond(row_matrix)),
        'rmse_by_channel': np.sqrt(np.mean(residual**2, axis=0)).tolist(),
    }


def _convex_quad(points, label):
    if points.shape != (4, 2) or not np.isfinite(points).all():
        raise ValueError(f'{label} requires four finite [x, y] points')
    contour = points.astype(np.float32)
    if not cv2.isContourConvex(contour) or cv2.contourArea(contour, oriented=True) <= 0:
        raise ValueError(f'{label} must be a convex quad in clockwise image order (TL, TR, BR, BL)')


def project_corners_to_quads(corners: np.ndarray) -> np.ndarray:
    """Map the canonical 6 × 4 grid to outer corners in Macbeth orientation."""
    corners = np.asarray(corners, dtype=float)
    _convex_quad(corners, 'Chart corners')
    grid = np.array([[0, 0], [6, 0], [6, 4], [0, 4]], dtype=np.float32)
    transform = cv2.getPerspectiveTransform(grid, corners.astype(np.float32), cv2.DECOMP_SVD)
    origins = np.array([(col, row) for row in range(4) for col in range(6)], dtype=float)
    quads = origins[:, None, :] + np.array([[0, 0], [1, 0], [1, 1], [0, 1]])
    return cv2.perspectiveTransform(quads.reshape(1, -1, 2), transform).reshape(24, 4, 2)


def _locate_chart(preview):
    mcc = getattr(cv2, 'mcc', None)
    if not hasattr(mcc, 'CCheckerDetector_create'):
        raise ValueError('OpenCV MCC detector unavailable. Supply --corners-json with the four RAW chart corners.')
    height, width = preview.shape[:2]
    for long_side in (1200, 1800, 2400):
        size = tuple(round(side * long_side / max(width, height)) for side in (width, height))
        resized = cv2.resize(preview, size, interpolation=cv2.INTER_AREA)
        detector = mcc.CCheckerDetector_create()
        if not detector.process(cv2.cvtColor(resized, cv2.COLOR_RGB2BGR)):
            continue
        checker = detector.getBestColorChecker()
        flat_quads = np.asarray(checker.getColorCharts(), dtype=float)
        if flat_quads.shape != (96, 2):
            continue
        scale = np.array([width, height]) / size
        quads = ((flat_quads + 0.5) * scale - 0.5).reshape(24, 4, 2)
        outer = (np.asarray(checker.getBox(), dtype=float) + 0.5) * scale - 0.5
        return outer, quads, {'method': 'opencv_mcc', 'detector_size_wh': list(size),
                              'mcc_cost': float(checker.getCost())}
    raise ValueError('OpenCV MCC could not find 24 ColorChecker Classic patches. Supply --corners-json.')


def _patch_label(index):
    return f'#{index + 1} {PATCH_NAMES[index]}'


def _mask_for_quad(quad, shape, label):
    _convex_quad(quad, label)
    height, width = shape
    if np.any(quad < 0) or np.any(quad > [width - 1, height - 1]):
        raise ValueError(f'{label} leaves the visible RAW image. Check chart corners.')
    if cv2.contourArea(quad.astype(np.float32)) < 100:
        raise ValueError(f'{label} area is below 100 pixels. Move closer or increase --inner-scale.')
    x, y = np.floor(quad.min(axis=0)).astype(int)
    right, bottom = np.ceil(quad.max(axis=0)).astype(int) + 1
    selected = np.zeros((bottom - y, right - x), np.uint8)
    local = np.rint((quad - [x, y]) * 256).astype(np.int32)
    cv2.fillConvexPoly(selected, local, 1, shift=8)
    return np.s_[y:bottom, x:right], selected.astype(bool)


def _sample_patches(mosaic, colors, preview, inner_quads, channels, black, white, bit_scale):
    rgb_channels = [[i for i, (_, letter) in enumerate(channels) if letter == rgb] for rgb in 'RGB']
    rgb_means, preview_means, counts, clips = [], [], [], []
    for index, quad in enumerate(inner_quads):
        label = _patch_label(index)
        bounds, mask = _mask_for_quad(quad, mosaic.shape, label)
        block, color_block = mosaic[bounds], colors[bounds]
        means, patch_counts, patch_clips = [], [], []
        for channel, letter in channels:
            values = block[mask & (color_block == channel)]
            if values.size < 25:
                raise ValueError(f'{label} has {values.size} pixels for channel {channel} ({letter}). '
                                 'Move closer or increase --inner-scale to reach 25 pixels per channel.')
            means.append((values.mean() - black[channel]) * bit_scale / 16384.0)
            patch_counts.append(values.size)
            patch_clips.append(int(np.count_nonzero(values >= white[channel])))
        rgb_means.append([np.mean([means[i] for i in indices]) for indices in rgb_channels])
        preview_means.append(preview[bounds][mask].mean(axis=0) / 255.0)
        counts.append(patch_counts)
        clips.append(patch_clips)
    return np.array(rgb_means), np.array(preview_means), counts, clips


def _verify_patch_order(rgb, srgb):
    invalid = np.flatnonzero(~np.all(np.isfinite(rgb) & (rgb > 0), axis=1))
    if invalid.size:
        labels = ', '.join(_patch_label(i) for i in invalid)
        raise ValueError(f'Non-positive or non-finite RAW means in {labels}. Check exposure and black levels.')
    if not np.all(np.diff(rgb[18:, 1]) < 0):
        raise ValueError('RAW neutral green ramp (#19–#24) must strictly decrease. Check chart order and glare.')
    linear = np.where(srgb <= .04045, srgb / 12.92, ((srgb + .055) / 1.055)**2.4)
    neutral_y = linear[18:] @ SRGB_LUMINANCE
    if not np.all(np.diff(neutral_y) < 0):
        raise ValueError('Preview neutral luminance (#19–#24) must strictly decrease. Check chart order and glare.')
    primaries = srgb[12:15]
    ranked = np.sort(primaries, axis=1)
    if not np.array_equal(primaries.argmax(axis=1), [2, 1, 0]) or np.any(ranked[:, -1] == ranked[:, -2]):
        raise ValueError('Preview patches #13 Blue, #14 Green and #15 Red must be dominated by B, G and R. '
                         'Check the chart orientation, lighting and --corners-json.')
    return neutral_y


def _save_overlay(path, preview, outer, inner, clipped):
    canvas = preview.copy()
    thickness = max(1, round(max(canvas.shape[:2]) / 1500))
    cv2.polylines(canvas, [np.rint(outer).astype(np.int32)], True, (255, 210, 0), thickness, cv2.LINE_AA)
    for index, (quad, count) in enumerate(zip(inner, clipped), 1):
        color = (255, 40, 40) if count else (0, 255, 0)
        cv2.polylines(canvas, [np.rint(quad).astype(np.int32)], True, color, thickness, cv2.LINE_AA)
        center = tuple(np.rint(quad.mean(axis=0)).astype(int))
        cv2.putText(canvas, str(index), center, cv2.FONT_HERSHEY_SIMPLEX, thickness * 0.4,
                    (0, 0, 0), thickness + 2, cv2.LINE_AA)
        cv2.putText(canvas, str(index), center, cv2.FONT_HERSHEY_SIMPLEX, thickness * 0.4,
                    color, thickness, cv2.LINE_AA)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(canvas).save(path, format='PNG')


def _validate_inner_scale(inner_scale):
    if not 0.1 < inner_scale <= 0.9:
        raise ValueError('--inner-scale must be in (0.1, 0.9]')


def _metadata_values(array):
    """Encode unavailable LibRaw metadata values as JSON null."""
    if array is None:
        return None
    return np.where(np.isfinite(array), array, None).tolist()


def extract_raw_chart_samples(path: Path, *, inner_scale=0.5, corners=None,
                              allow_clipped=False, overlay_path=None) -> dict:
    """Sample the 24 patches in visible, unrotated RAW coordinates."""
    _validate_inner_scale(inner_scale)
    with rawpy.imread(str(path)) as raw:
        # LibRaw postprocess merges the two Bayer green indices in its live buffers.
        mosaic = raw.raw_image_visible.copy()
        colors = raw.raw_colors_visible.copy()
        color_desc = raw.color_desc
        pattern = getattr(raw, 'raw_pattern', None)
        pattern = None if pattern is None else pattern.copy().tolist()
        black = np.asarray(raw.black_level_per_channel, dtype=float).copy()
        white_level = int(raw.white_level)
        white_per_ch = raw.camera_white_level_per_channel
        white_per_ch = list(white_per_ch) if white_per_ch is not None else []
        camera_wb = [float(x) for x in raw.camera_whitebalance[:3]]
        libraw_matrix = getattr(raw, 'rgb_xyz_matrix', None)
        libraw_matrix = None if libraw_matrix is None else np.asarray(libraw_matrix, dtype=float).copy()
        libraw_xyz_to_cam = extract_libraw_xyz_to_cam(raw)
        preview = raw.postprocess(use_camera_wb=True, no_auto_bright=False, output_bps=8,
                                  half_size=False, user_flip=0)

    if mosaic.ndim != 2 or colors.shape != mosaic.shape or preview.shape != (*mosaic.shape, 3):
        raise ValueError('RAW and unrotated sRGB preview must share a 1:1 visible pixel grid.')
    desc = color_desc.decode('ascii', errors='ignore')
    channels = [(int(c), desc[c]) for c in np.unique(colors) if 0 <= c < len(desc) and desc[c] in 'RGB']
    if {letter for _, letter in channels} != set('RGB'):
        raise ValueError(f'RAW must contain mosaic sites for all of R, G and B. Found CFA {desc!r}.')
    if white_level <= 0 or any(c >= len(black) or not np.isfinite(black[c]) for c, _ in channels):
        raise ValueError('Invalid LibRaw black or white levels for this CFA.')
    white = {c: white_per_ch[c] if c < len(white_per_ch) and white_per_ch[c] > 0 else white_level
             for c, _ in channels}
    bit_scale = 4.0 if white_level <= 4095 else min(1.0, 16383.0 / white_level)

    if corners is None:
        outer, quads, detection = _locate_chart(preview)
    else:
        outer = np.asarray(corners, dtype=float)
        quads = project_corners_to_quads(outer)
        detection = {'method': 'manual_corners'}
    if (outer.shape != (4, 2) or not np.isfinite(outer).all() or np.any(outer < 0)
            or np.any(outer > np.array(mosaic.shape[::-1]) - 1)):
        raise ValueError('Outer chart corners must lie inside the visible RAW image.')
    centers = quads.mean(axis=1, keepdims=True)
    inner = centers + inner_scale * (quads - centers)
    rgb, srgb, counts, clips = _sample_patches(mosaic, colors, preview, inner, channels, black, white, bit_scale)
    clipped = [sum(per_channel) for per_channel in clips]
    if overlay_path is not None:
        _save_overlay(overlay_path, preview, outer, inner, clipped)
    warnings = []
    if any(clipped):
        patches = ', '.join(f'{_patch_label(i)} ({count} clipped pixels)'
                            for i, count in enumerate(clipped) if count)
        if not allow_clipped:
            raise ValueError(f'{patches}. Reduce exposure or pass --allow-clipped.')
        warnings.append(f'Accepted clipped samples: {patches}.')
    neutral_y = _verify_patch_order(rgb, srgb)
    source_wb = np.median(rgb[18:22, 1:2] / rgb[18:22], axis=0)

    return {
        'raw_shape_hw': list(mosaic.shape),
        'raw_pattern': pattern,
        'color_desc': desc,
        'channel_indices': [c for c, _ in channels],
        'black_levels': black.tolist(),
        'white_level': white_level,
        'camera_white_level_per_channel': white_per_ch or None,
        'bit_scale_to_14bit': bit_scale,
        'camera_whitebalance': _metadata_values(camera_wb),
        'rgb_xyz_matrix': _metadata_values(libraw_matrix),
        'libraw_xyz_to_cam': None if libraw_xyz_to_cam is None else libraw_xyz_to_cam.tolist(),
        'detection': detection,
        'outer_corners': outer.tolist(),
        'patch_quads': quads.tolist(),
        'inner_quads': inner.tolist(),
        'pixel_counts': counts,
        'clipped_counts': clips,
        'clipped_pixels': sum(clipped),
        'cam_rgb_norm': rgb.tolist(),
        'preview_srgb': srgb.tolist(),
        'preview_neutral_y': neutral_y.tolist(),
        'source_wb': source_wb.tolist(),
        'warnings': warnings,
    }


def _parse_inputs(items, scene):
    """Normalize CLI-style inputs to a mapping of ISO (or None) to Path."""
    if isinstance(items, (str, os.PathLike)):
        items = [items]
    parsed = {}
    for item in items or ():
        path = os.fspath(item)
        iso = None
        if isinstance(item, str) and '=' in item:
            key, path = item.split('=', 1)
            if not (key.isascii() and key.isdecimal() and int(key) > 0):
                raise ValueError(f'--{scene} ISO must be a positive integer: {key!r}')
            iso = int(key)
        if not path.strip():
            raise ValueError(f'--{scene} requires a RAW file path')
        if iso in parsed:
            detail = 'multiple bare paths' if iso is None else f'duplicate ISO {iso}'
            raise ValueError(f'--{scene} has {detail}. Use one bare path or one path per ISO.')
        parsed[iso] = Path(path).expanduser()
    if None in parsed and len(parsed) > 1:
        raise ValueError(f'--{scene} cannot mix bare PATH and ISO=PATH inputs')
    return dict(sorted(parsed.items()))


def _corners_for(mapping, path, scene, iso):
    keys = [str(path.resolve()), str(path), path.name]
    if iso is not None:
        keys.append(f'{scene}:{iso}')
    keys.append(scene)
    for key in keys:
        if key in mapping:
            return mapping[key]
    return None


def _verify_calibration(path, expected):
    calibration = load_pcs_calibration(path)
    if not calibration.is_measured or calibration.illuminants.keys() != expected.keys():
        raise ValueError(f'{path}: PCS did not reload with the expected measured illuminants')
    for scene, fields in expected.items():
        anchors = calibration.illuminants[scene]
        expected_isos = tuple(map(int, fields['by_iso'])) if 'by_iso' in fields else ()
        if anchors.iso_anchors != expected_isos:
            raise ValueError(f'{path}: unexpected {scene} ISO anchors after reload')
        for iso in expected_isos or (100,):
            anchor, clamped = calibration.anchor(scene, iso)
            if clamped or not np.isfinite(anchor.cam_to_xyz).all():
                raise ValueError(f'{path}: invalid {scene} anchor at ISO {iso}')


def _write_json(path, payload, *, verify=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent,
                                     prefix=f'.{path.name}.', suffix='.tmp', delete=False) as stream:
        staged = Path(stream.name)
        try:
            json.dump(payload, stream, indent=2, allow_nan=False)
            stream.write('\n')
            stream.close()
            if verify is not None:
                verify(staged, payload['illuminants'])
            os.replace(staged, path)
        finally:
            staged.unlink(missing_ok=True)
    if verify is not None:
        verify(path, payload['illuminants'])


def calibrate_pcs(daylight_inputs, lowlight_inputs, output_path, *, fit_direction='xyz_to_cam',
                  daylight_kelvin=D65_KELVIN, lowlight_kelvin=STDA_KELVIN,
                  calibration_source='measured_colorchecker', inner_scale=0.5, allow_clipped=False,
                  corners_json=None, debug_overlay=None, report_path=None) -> dict:
    """Write measured PCS JSON and return diagnostics for each input RAW."""
    if fit_direction not in ('xyz_to_cam', 'both'):
        raise ValueError('fit_direction must be xyz_to_cam or both')
    if not isinstance(calibration_source, str) or not calibration_source.strip():
        raise ValueError('--calibration-source must be a non-empty string')
    _validate_inner_scale(inner_scale)
    scenes = {'daylight': _parse_inputs(daylight_inputs, 'daylight'),
              'lowlight': _parse_inputs(lowlight_inputs, 'lowlight')}
    if not scenes['daylight']:
        raise ValueError('At least one --daylight input is required')
    kelvin = {'daylight': float(daylight_kelvin), 'lowlight': float(lowlight_kelvin)}
    for scene, value in kelvin.items():
        if not np.isfinite(value) or value <= 0:
            raise ValueError(f'--{scene}-kelvin must be finite and positive')
    output_path = Path(output_path).expanduser()
    report_path = Path(report_path).expanduser() if report_path is not None else None
    corners_json = Path(corners_json).expanduser() if corners_json is not None else None
    protected = {path.resolve() for inputs in scenes.values() for path in inputs.values()}
    if corners_json is not None:
        protected.add(corners_json.resolve())
    destinations = [path.resolve() for path in (output_path, report_path) if path is not None]
    if len(set(destinations)) != len(destinations) or set(destinations) & protected:
        raise ValueError('Output and report paths must be distinct and must not overwrite inputs')

    corners = {} if corners_json is None else json.loads(corners_json.read_text(encoding='utf-8'))
    if not isinstance(corners, dict):
        raise ValueError('--corners-json must contain an object mapping RAW names to four corners')
    for key, value in corners.items():
        try:
            _convex_quad(np.asarray(value, dtype=float), f'--corners-json {key!r}')
        except (TypeError, ValueError) as exc:
            raise ValueError(f'Invalid --corners-json entry {key!r}: {exc}') from exc

    illuminants = {}
    report = {
        'output_path': str(output_path.resolve()),
        'calibration_source': calibration_source,
        'fit_direction': fit_direction,
        'inner_scale': inner_scale,
        'allow_clipped': allow_clipped,
        'reference_white_xyz_d65': WHITE_D65.tolist(),
        'reference_xyz': REFERENCE_XYZ.tolist(),
        'patch_names': list(PATCH_NAMES),
        'inputs': [],
        'warnings': [],
    }
    for scene, inputs in scenes.items():
        anchors = {}
        for iso, path in inputs.items():
            label = scene if iso is None else f'{scene}:{iso}'
            overlay = None
            if debug_overlay is not None:
                name = label.replace(':', '_') + f'_{path.stem}.png'
                overlay = Path(debug_overlay).expanduser() / name
                if overlay.resolve() in protected or overlay.resolve() in destinations:
                    raise ValueError(f'Debug overlay would overwrite an input or another output: {overlay}')
            try:
                with path.open('rb') as stream:
                    digest = hashlib.file_digest(stream, 'sha256').hexdigest()
                samples = extract_raw_chart_samples(path, inner_scale=inner_scale,
                                                    corners=_corners_for(corners, path, scene, iso),
                                                    allow_clipped=allow_clipped, overlay_path=overlay)
                rgb = np.asarray(samples['cam_rgb_norm'])
                matrix, fit = fit_weighted_matrix(REFERENCE_XYZ, rgb)
                light = illuminant_white(samples['libraw_xyz_to_cam'], samples['source_wb'], kelvin[scene])
                samples['illuminant_xyz'] = light.tolist()
                anchor = {'xyz_to_cam': matrix.tolist(), 'kelvin': kelvin[scene],
                          'illuminant_xyz': light.tolist(),
                          'reference_xyz': WHITE_D65.tolist(), 'source_wb': samples['source_wb']}
                fits = {'xyz_to_cam': fit}
                if fit_direction == 'both':
                    reverse, reverse_fit = fit_weighted_matrix(rgb, REFERENCE_XYZ)
                    anchor['cam_to_xyz'] = reverse.tolist()
                    fits['cam_to_xyz'] = reverse_fit
            except (ValueError, OSError, cv2.error, rawpy.LibRawError, np.linalg.LinAlgError) as exc:
                raise ValueError(f'{label} ({path}): {exc}') from exc

            for direction, diagnostics in fits.items():
                condition = diagnostics['condition_number']
                if condition > 20.0:
                    samples['warnings'].append(f'{direction} condition number {condition:.2f} exceeds 20. '
                                               'Check lighting, exposure and patch alignment.')
            for warning in samples['warnings']:
                message = f'{label} ({path}): {warning}'
                report['warnings'].append(message)
                print(f'Warning: {message}', file=sys.stderr)
            report['inputs'].append(dict(samples, path=str(path.resolve()), sha256=digest, illuminant=scene,
                                         iso=iso, kelvin=kelvin[scene], fits=fits,
                                         overlay_path=None if overlay is None else str(overlay.resolve())))
            anchors[iso] = anchor
        if anchors:
            illuminants[scene] = (anchors[None] if None in anchors else
                                   {'by_iso': {str(iso): anchor for iso, anchor in anchors.items()}})

    payload = {'version': PCS_VERSION, 'calibration_source': calibration_source,
               'is_measured': True, 'illuminants': illuminants}
    _write_json(output_path, payload, verify=_verify_calibration)
    if report_path is not None:
        _write_json(report_path, report)
    return report


def cli(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--daylight', action='append', required=True, metavar='PATH|ISO=PATH',
                        help='Daylight RAW, or repeat with one ISO=PATH entry per ISO.')
    parser.add_argument('--lowlight', action='append', metavar='PATH|ISO=PATH',
                        help='Optional warm-light RAW, or repeat with ISO=PATH entries.')
    parser.add_argument('-o', '--output', type=Path, required=True, metavar='PATH',
                        help='Write the measured pcs.json here.')
    parser.add_argument('--fit-direction', choices=('xyz_to_cam', 'both'), default='xyz_to_cam',
                        help='Fit XYZ to camera (default) or fit both directions independently.')
    parser.add_argument('--daylight-kelvin', type=float, default=D65_KELVIN, help='Daylight tag (default: 6504 K).')
    parser.add_argument('--lowlight-kelvin', type=float, default=STDA_KELVIN, help='Warm-light tag (default: 2856 K).')
    parser.add_argument('--calibration-source', default='measured_colorchecker', help='Calibration provenance label.')
    parser.add_argument('--inner-scale', type=float, default=0.5, help='Fraction of each patch sampled (default: 0.5).')
    parser.add_argument('--allow-clipped', action='store_true', help='Allow clipped RAW pixels with a warning.')
    parser.add_argument('--corners-json', type=Path, metavar='PATH',
                        help='Manual chart corners keyed by path, basename, illuminant or illuminant:ISO.')
    parser.add_argument('--debug-overlay', type=Path, metavar='DIR', help='Save numbered PNG overlays to this directory.')
    parser.add_argument('--report', type=Path, metavar='PATH', help='Write JSON diagnostics here.')
    args = parser.parse_args(argv)
    try:
        report = calibrate_pcs(args.daylight, args.lowlight, args.output, fit_direction=args.fit_direction,
                               daylight_kelvin=args.daylight_kelvin, lowlight_kelvin=args.lowlight_kelvin,
                               calibration_source=args.calibration_source, inner_scale=args.inner_scale,
                               allow_clipped=args.allow_clipped, corners_json=args.corners_json,
                               debug_overlay=args.debug_overlay, report_path=args.report)
    except (ValueError, OSError) as exc:
        print(f'Calibration failed: {exc}', file=sys.stderr)
        return 2

    print(f"PCS fit direction: {report['fit_direction']}")
    for entry in report['inputs']:
        iso_mode = 'ISO-invariant' if entry['iso'] is None else f"by_iso {entry['iso']}"
        fit = entry['fits']['xyz_to_cam']
        rmse = ', '.join(f"{value:.5g}" for value in fit['rmse_by_channel'])
        wb = ', '.join(f"{value:.4f}" for value in entry['source_wb'])
        print(f"  {entry['illuminant']} ({entry['kelvin']:g} K, {iso_mode}): "
              f"condition {fit['condition_number']:.2f}, RMSE [{rmse}], "
              f"gray WB [{wb}], {entry['clipped_pixels']} clipped pixels")
    print(f"Verified measured PCS: {report['output_path']}")
    return 0


if __name__ == '__main__':
    raise SystemExit(cli())
