"""Compose independently calibrated camera matrices through CIE XYZ."""
from bisect import bisect_left
from dataclasses import dataclass, field
from functools import lru_cache
import json
from pathlib import Path

import numpy as np

from ..assets_loader import HOME
from ..models import MappingPlan, ModeOption
from .matrix_base import MatrixColorMapper

PCS_VERSION = '1.0.0'
D65_XYZ = np.array([0.95047, 1.0, 1.08883], dtype=float)
D65_KELVIN = 6504.0
STDA_XYZ = np.array([1.09850, 1.0, 0.35585], dtype=float)
STDA_KELVIN = 2856.0
BRADFORD = np.array([[.8951, .2664, -.1614], [-.7502, 1.7135, .0367], [.0389, -.0685, 1.0296]])


def illuminant_white(matrix, wb, kelvin):
    # Approximate the capture light in XYZ, independently of the chart's PCS white.
    if matrix is not None and wb is not None:
        white = np.linalg.solve(_matrix(matrix, 'camera matrix'), 1 / _positive_vector(wb, 'source_wb'))
        if np.all(np.isfinite(white)) and np.all(white > 0):
            return white / white[1]
    # A temperature tag alone cannot describe tint. Interpolate in reciprocal K
    # within the two known standards rather than extrapolating to negative XYZ.
    t = np.clip((1/kelvin - 1/D65_KELVIN) / (1/STDA_KELVIN - 1/D65_KELVIN), 0., 1.)
    return (1-t)*D65_XYZ + t*STDA_XYZ


def _array(value, shape, name):
    try:
        array = np.asarray(value)
        if array.dtype.kind not in 'iuf':
            raise ValueError
        array = array.astype(float)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f'{name} must be a finite numeric array with shape {shape}') from exc
    if array.shape != shape or not np.isfinite(array).all():
        raise ValueError(f'{name} must be a finite numeric array with shape {shape}')
    return array


def _positive_vector(value, name):
    vector = _array(value, (3,), name)
    if np.any(vector <= 0):
        raise ValueError(f'{name} must contain only positive values')
    return vector


def _matrix(value, name):
    matrix = _array(value, (3, 3), name)
    determinant = np.linalg.det(matrix)
    if not np.isfinite(determinant) or abs(determinant) < 1e-8:
        raise ValueError(f'{name} is singular or has an invalid determinant')
    return matrix


@dataclass(frozen=True)
class PcsAnchor:
    xyz_to_cam: np.ndarray
    cam_to_xyz: np.ndarray
    illuminant_kelvin: float
    reference_xyz: np.ndarray
    source_wb: np.ndarray | None = None
    illuminant_xyz: np.ndarray | None = None
    _provided_direction: str | None = field(default=None, repr=False, compare=False)

    @classmethod
    def from_matrices(cls, *, xyz_to_cam=None, cam_to_xyz=None, illuminant_kelvin=D65_KELVIN,
                      reference_xyz=D65_XYZ, source_wb=None, illuminant_xyz=None) -> 'PcsAnchor':
        if xyz_to_cam is None and cam_to_xyz is None:
            raise ValueError('PCS anchor requires xyz_to_cam or cam_to_xyz')
        forward = _matrix(xyz_to_cam, 'xyz_to_cam') if xyz_to_cam is not None else None
        reverse = _matrix(cam_to_xyz, 'cam_to_xyz') if cam_to_xyz is not None else None
        direction = None
        if forward is None:
            forward = np.linalg.inv(reverse)
            direction = 'cam_to_xyz'
        elif reverse is None:
            reverse = np.linalg.inv(forward)
            direction = 'xyz_to_cam'

        kelvin = _array(illuminant_kelvin, (), 'illuminant_kelvin').item()
        if kelvin <= 0:
            raise ValueError('illuminant_kelvin must be positive')
        white = _positive_vector(reference_xyz, 'reference_xyz')
        wb = _positive_vector(source_wb, 'source_wb') if source_wb is not None else None
        if wb is not None:
            wb = _positive_vector(wb / wb[1], 'normalized source_wb')
        light = None
        if illuminant_xyz is not None:
            light = _positive_vector(illuminant_xyz, 'illuminant_xyz')
            light = _positive_vector(light / light[1], 'normalized illuminant_xyz')
        return cls(forward, reverse, kelvin, white, wb, light, direction)

    def effective_wb(self, reference_xyz=None) -> np.ndarray:
        if reference_xyz is None and self.source_wb is not None:
            return self.source_wb.copy()
        reference = self.reference_xyz if reference_xyz is None else _positive_vector(reference_xyz, 'reference_xyz')
        white = _positive_vector(self.xyz_to_cam @ reference, 'PCS camera white')
        wb = 1.0 / white
        return _positive_vector(wb / wb[1], 'effective source_wb')


@dataclass(frozen=True)
class PcsIlluminant:
    default_anchor: PcsAnchor | None = None
    iso_anchors: tuple[int, ...] = ()
    by_iso: dict[int, PcsAnchor] = field(default_factory=dict)

    def __post_init__(self):
        if self.default_anchor is not None:
            if self.iso_anchors or self.by_iso:
                raise ValueError('PCS illuminant cannot mix a default anchor with ISO anchors')
        elif (not self.iso_anchors or tuple(sorted(self.by_iso)) != self.iso_anchors or
              self.iso_anchors[0] <= 0):
            raise ValueError('PCS illuminant requires a default anchor or ordered positive ISO anchors')

    def resolve_anchor(self, iso: int) -> tuple[PcsAnchor, bool]:
        if not self.iso_anchors:
            return self.default_anchor, False

        anchors = self.iso_anchors
        clamped = not anchors[0] <= iso <= anchors[-1]
        iso = min(max(iso, anchors[0]), anchors[-1])
        index = bisect_left(anchors, iso)
        if anchors[index] == iso:
            return self.by_iso[iso], clamped

        lo, hi = anchors[index-1], anchors[index]
        first, second = self.by_iso[lo], self.by_iso[hi]
        weight = np.log2(iso/lo) / np.log2(hi/lo)

        def interpolate(a, b):
            return (1-weight)*a + weight*b

        # Keep the interpolated directions inverse-consistent when both anchors were one-sided.
        direction = None
        if first._provided_direction and second._provided_direction:
            direction = (first._provided_direction if first._provided_direction == second._provided_direction
                         else 'xyz_to_cam')
        matrices = {name: interpolate(getattr(first, name), getattr(second, name))
                    for name in ('xyz_to_cam', 'cam_to_xyz') if direction in (None, name)}
        wb = None
        if first.source_wb is not None and second.source_wb is not None:
            wb = np.exp(interpolate(np.log(first.source_wb), np.log(second.source_wb)))
        light = None
        if first.illuminant_xyz is not None and second.illuminant_xyz is not None:
            light = interpolate(first.illuminant_xyz, second.illuminant_xyz)
        return PcsAnchor.from_matrices(**matrices, source_wb=wb, illuminant_xyz=light,
                                       illuminant_kelvin=interpolate(first.illuminant_kelvin, second.illuminant_kelvin),
                                       reference_xyz=interpolate(first.reference_xyz, second.reference_xyz)), clamped


@dataclass(frozen=True)
class CameraPcsCalibration:
    version: str
    calibration_source: str
    illuminants: dict[str, PcsIlluminant]
    is_measured: bool = True

    def __post_init__(self):
        if 'daylight' not in self.illuminants:
            raise ValueError("PCS illuminants must contain 'daylight'")

    def has_illuminant(self, name: str) -> bool:
        return name in self.illuminants

    def anchor(self, scene: str, iso: int) -> tuple[PcsAnchor, bool]:
        return self.illuminants.get(scene, self.illuminants['daylight']).resolve_anchor(iso)

    @classmethod
    def from_single_matrix(cls, xyz_to_cam, *, calibration_source, is_measured=False,
                           illuminant_kelvin=D65_KELVIN, reference_xyz=D65_XYZ,
                           version=PCS_VERSION) -> 'CameraPcsCalibration':
        anchor = PcsAnchor.from_matrices(xyz_to_cam=xyz_to_cam, illuminant_kelvin=illuminant_kelvin,
                                         reference_xyz=reference_xyz)
        return cls(version, calibration_source, {'daylight': PcsIlluminant(anchor)}, is_measured)


_ANCHOR_FIELDS = {'xyz_to_cam', 'cam_to_xyz', 'kelvin', 'reference_xyz', 'illuminant_xyz', 'source_wb'}


def _check_object(value, name, fields=None):
    if not isinstance(value, dict):
        raise ValueError(f'{name} must be a JSON object')
    if fields is not None and (unknown := value.keys() - fields):
        raise ValueError(f'{name} has unexpected fields: {", ".join(sorted(unknown))}')


def _load_anchor(fields, defaults, name):
    _check_object(fields, name, _ANCHOR_FIELDS)
    for matrix in ('xyz_to_cam', 'cam_to_xyz'):
        if matrix in fields and fields[matrix] is None:
            raise ValueError(f'{name}.{matrix} must be a finite numeric array with shape (3, 3)')
    try:
        return PcsAnchor.from_matrices(
            xyz_to_cam=fields.get('xyz_to_cam'), cam_to_xyz=fields.get('cam_to_xyz'),
            illuminant_kelvin=fields.get('kelvin', defaults['kelvin']),
            reference_xyz=fields.get('reference_xyz', defaults['reference_xyz']),
            illuminant_xyz=fields.get('illuminant_xyz', defaults.get('illuminant_xyz')),
            source_wb=fields.get('source_wb', defaults.get('source_wb')))
    except ValueError as exc:
        raise ValueError(f'{name}: {exc}') from exc


def _load_illuminant(name, fields):
    context = f'illuminants.{name}'
    _check_object(fields, context, _ANCHOR_FIELDS | {'by_iso'})
    kelvin, white = (D65_KELVIN, D65_XYZ) if name == 'daylight' else (STDA_KELVIN, STDA_XYZ)
    defaults = dict(kelvin=kelvin, reference_xyz=white)
    if 'by_iso' not in fields:
        return PcsIlluminant(_load_anchor(fields, defaults, context))
    if fields.keys() & {'xyz_to_cam', 'cam_to_xyz'}:
        raise ValueError(f'{context} must provide a single matrix anchor or by_iso anchors')
    by_iso = fields['by_iso']
    _check_object(by_iso, f'{context}.by_iso')
    if not by_iso:
        raise ValueError(f'{context}.by_iso must contain at least one ISO anchor')
    defaults.update({key: fields[key] for key in ('kelvin', 'reference_xyz', 'illuminant_xyz', 'source_wb') if key in fields})
    anchors = {}
    for key, anchor in by_iso.items():
        if not key.isascii() or not key.isdecimal() or int(key) <= 0:
            raise ValueError(f'{context}.by_iso key {key!r} must be a positive integer ISO')
        iso = int(key)
        if iso in anchors:
            raise ValueError(f'{context}.by_iso repeats ISO {iso}')
        anchors[iso] = _load_anchor(anchor, defaults, f'{context}.by_iso.{key}')
    return PcsIlluminant(iso_anchors=tuple(sorted(anchors)), by_iso=anchors)


@lru_cache(maxsize=32)
def _load_pcs_calibration(path: Path, mtime_ns: int, size: int) -> CameraPcsCalibration:
    try:
        fields = json.loads(path.read_text(encoding='utf-8'))
        _check_object(fields, 'PCS calibration', {'version', 'calibration_source', 'is_measured', 'illuminants'})
        version = fields.get('version')
        if not isinstance(version, str) or not version.strip():
            raise ValueError('version must be a non-empty string')
        source = fields.get('calibration_source')
        if not isinstance(source, str) or not source.strip():
            raise ValueError('calibration_source must be a non-empty string')
        measured = fields.get('is_measured', source not in ('libraw_rgb_xyz', 'dng_color_matrix'))
        if not isinstance(measured, bool):
            raise ValueError('is_measured must be a boolean')
        illuminants = fields.get('illuminants', {})
        _check_object(illuminants, 'illuminants', {'daylight', 'lowlight'})
        if 'daylight' not in illuminants:
            raise ValueError("PCS illuminants must contain 'daylight'")
        return CameraPcsCalibration(version, source, {name: _load_illuminant(name, value)
                                                      for name, value in illuminants.items()}, measured)
    except ValueError as exc:
        raise ValueError(f'{path}: {exc}') from exc


def load_pcs_calibration(path: Path) -> CameraPcsCalibration:
    path = Path(path).resolve()
    stat = path.stat()
    return _load_pcs_calibration(path, stat.st_mtime_ns, stat.st_size)


def compose_pcs_matrix(src_anchor: PcsAnchor, dst_anchor: PcsAnchor) -> np.ndarray:
    matrix = (dst_anchor.xyz_to_cam @ src_anchor.cam_to_xyz).T
    if src_anchor.source_wb is not None:
        neutral_src = 1.0 / src_anchor.source_wb
    else:
        src_white = src_anchor.xyz_to_cam @ src_anchor.reference_xyz
        if not np.isfinite(src_white).all() or src_white[1] <= 0:
            raise ValueError('PCS source reference neutral has invalid green response')
        neutral_src = src_white / src_white[1]
    neutral_dst = neutral_src @ matrix
    if not np.isfinite(neutral_dst).all() or neutral_dst[1] <= 0:
        raise ValueError('PCS target reference neutral has invalid green response')
    return (matrix / neutral_dst[1]).astype(np.float32)


def _estimate_warm(day, peer_day, peer_warm, peer_matrix):
    """Transfer the change of scene illuminant to a daylight-only camera.

    The chart fitter uses D65 for *both* matrix fits. For a missing leg we
    must transform the camera matrix too: changing the projection alone would
    apply the warm cast twice when composing the two cameras.
    """
    if peer_matrix is not None:
        try:
            peer_matrix = _matrix(peer_matrix, 'peer camera matrix')
        except ValueError:
            # An independently fitted chart may be usable without a native profile.
            peer_matrix = None

    def light(anchor):
        if anchor.illuminant_xyz is not None:
            return anchor.illuminant_xyz
        # Pre-existing calibration files do not have illuminant_xyz.
        return illuminant_white(peer_matrix, anchor.source_wb, anchor.illuminant_kelvin)

    start = day.illuminant_xyz
    if start is None:
        start = light(peer_day) if day.source_wb is not None else day.reference_xyz
    end = light(peer_warm)
    cones = BRADFORD @ np.column_stack((start, end))
    if np.any(cones <= 0):
        raise ValueError('Invalid PCS capture illuminant for chromatic adaptation')
    adapt = np.linalg.solve(BRADFORD, (cones[:, 1] / cones[:, 0])[:, None] * BRADFORD)
    if (peer_matrix is not None and day.source_wb is None and day.illuminant_xyz is None
            and peer_warm.source_wb is not None and np.allclose(start, peer_warm.reference_xyz)):
        # A native D65 matrix and a measured chart fit have different systematic
        # errors. Transfer the measured residual in camera RGB, after normalizing
        # the three matrices to the same green response. Adapt only the difference
        # in camera sensitivities. Keep the WB projection independent of fit error.
        native_green = (day.xyz_to_cam @ start)[1]
        peer_green = (peer_matrix @ start)[1]
        warm_green = (peer_matrix @ end)[1]
        fitted_green = (peer_warm.xyz_to_cam @ start)[1]
        if min(native_green, peer_green, warm_green, fitted_green) > 0:
            difference = day.xyz_to_cam/native_green - peer_matrix/peer_green
            fitted = peer_warm.xyz_to_cam/fitted_green * (warm_green/peer_green)
            estimate = difference @ adapt + fitted
            if np.all(estimate @ start > 0) and abs(np.linalg.det(estimate)) >= 1e-8:
                return PcsAnchor.from_matrices(
                    xyz_to_cam=estimate, source_wb=day.effective_wb(reference_xyz=end),
                    illuminant_kelvin=peer_warm.illuminant_kelvin, reference_xyz=start, illuminant_xyz=end)

    return PcsAnchor.from_matrices(
        xyz_to_cam=day.xyz_to_cam @ adapt, cam_to_xyz=np.linalg.solve(adapt, day.cam_to_xyz),
        illuminant_kelvin=peer_warm.illuminant_kelvin, reference_xyz=day.reference_xyz,
        illuminant_xyz=end)


class PcsMatrixMapper(MatrixColorMapper):
    strategy_id = 'pcs_matrix'
    supported_modes = (ModeOption('auto', '自动'), ModeOption('daylight', '日光'), ModeOption('lowlight', '暖光'))

    def __init__(self, *, home: Path | None = None):
        self.home = Path(home or HOME)

    def supports_target(self, writer):
        # The source matrix may only become available after decoding the RAW.
        # The target is known now, before Studio advertises this combination.
        try:
            calibration, _ = self._target_calibration(writer, writer.spec.model_id)
            return isinstance(calibration, CameraPcsCalibration)
        except (OSError, ValueError):
            return False

    def _source_calibration(self, info, source_id):
        calibration = getattr(info, 'pcs_calibration', None)
        if calibration is not None:
            return calibration, 'adapter_profile'
        path = self.home/'assets'/'sources'/source_id/'pcs.json'
        if path.is_file():
            return load_pcs_calibration(path), 'measured_file'
        matrix = getattr(info, 'xyz_to_cam', None)
        if matrix is None:
            raise ValueError(f'源相机 {source_id} 缺少 PCS 色彩矩阵（无实测标定且 RAW 未提供 rgb_xyz_matrix）')
        origin = 'libraw_rgb_xyz'
        return CameraPcsCalibration.from_single_matrix(matrix, calibration_source=origin), origin

    def _target_calibration(self, writer, target_model_id):
        calibration = getattr(writer, 'pcs_calibration', None)
        if calibration is not None:
            return calibration, 'measured_file'
        path = self.home/'assets'/'targets'/target_model_id/'pcs.json'
        if path.is_file():
            return load_pcs_calibration(path), 'measured_file'
        origin = 'target_spec_xyz_to_cam'
        return CameraPcsCalibration.from_single_matrix(writer.spec.xyz_to_cam, calibration_source=origin), origin

    def resolve_plan(self, exif, info, pair, writer, mode) -> MappingPlan:
        if mode not in ('auto', 'daylight', 'lowlight'):
            raise ValueError('无效的转换选项')
        try:
            wb = np.asarray(info.camera_whitebalance[:3], float)
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError('RAW 拍摄白平衡无效') from exc
        if wb.shape != (3,) or not np.all(np.isfinite(wb) & (wb > 0)):
            raise ValueError('RAW 拍摄白平衡无效')
        wb = wb / wb[1]

        src_cal, src_origin = self._source_calibration(info, pair.source_id)
        dst_cal, dst_origin = self._target_calibration(writer, pair.target_model_id)
        iso = exif['ISO']
        src_day, src_day_clamped = src_cal.anchor('daylight', iso)
        dst_day, dst_day_clamped = dst_cal.anchor('daylight', iso)
        m_day = compose_pcs_matrix(src_day, dst_day).astype(float)
        src_has_warm = src_cal.has_illuminant('lowlight')
        dst_has_warm = dst_cal.has_illuminant('lowlight')
        has_dual = src_has_warm or dst_has_warm
        projected_side = None
        warnings = []
        iso_clamped = src_day_clamped or dst_day_clamped
        warm_light_weight = {'auto': None, 'daylight': 0.0, 'lowlight': 1.0}[mode]
        projection = None

        if has_dual:
            src_warm, src_warm_clamped = src_cal.anchor('lowlight', iso)
            dst_warm, dst_warm_clamped = dst_cal.anchor('lowlight', iso)
            iso_clamped = iso_clamped or src_warm_clamped or dst_warm_clamped
            # Older, unadapted profiles express warm XYZ in a distinct space
            # (usually illuminant A). Preserve that convention.
            if not src_has_warm and np.allclose(dst_day.reference_xyz, dst_warm.reference_xyz):
                src_warm = _estimate_warm(src_day, dst_day, dst_warm, writer.spec.xyz_to_cam)
                projected_side = 'source'
            elif not dst_has_warm and np.allclose(src_day.reference_xyz, src_warm.reference_xyz):
                dst_warm = _estimate_warm(dst_day, src_day, src_warm, getattr(info, 'xyz_to_cam', None))
                projected_side = 'target'
            m_warm = compose_pcs_matrix(src_warm, dst_warm).astype(float)
            day_wb = src_day.effective_wb()
            warm_wb = (src_warm.effective_wb() if src_has_warm or projected_side == 'source'
                       else src_day.effective_wb(reference_xyz=dst_warm.reference_xyz))
            a, b = np.log(day_wb[[0, 2]]), np.log(warm_wb[[0, 2]])
            diff = b - a
            denom = float(np.dot(diff, diff))
            projection = float(np.dot(np.log(wb[[0, 2]]) - a, diff) / denom) if denom > 1e-12 else 0.0
            if denom <= 1e-12 and mode == 'auto':
                warnings.append('PCS 日光与暖光白平衡锚点重合，自动模式使用日光矩阵。')
            t = float(np.clip(projection, 0.0, 1.0)) if mode == 'auto' else warm_light_weight
            if t < 1e-10:
                t = 0.0
            if t > 1 - 1e-10:
                t = 1.0
            matrix = ((1.0 - t)*m_day + t*m_warm).astype(np.float32)
            warm_light_weight = t
        else:
            matrix = m_day.astype(np.float32)

        neutral = (1.0 / wb) @ matrix.astype(float)
        if not np.all(np.isfinite(neutral) & (neutral > 0)):
            raise ValueError('当前白平衡超出可计算范围')
        target_wb = 1.0 / neutral
        target_wb /= target_wb[1]
        levels = np.rint(target_wb * 256)
        if not np.all((levels >= 1) & (levels <= 65535)):
            raise ValueError('目标白平衡系数超出 RW2 范围')
        levels = levels.astype(int)

        if src_cal.is_measured and dst_cal.is_measured:
            tier = 'pcs_measured'
        elif src_cal.is_measured or dst_cal.is_measured:
            tier = 'pcs_hybrid'
            warnings.append('当前机型组合部分使用通用 PCS (XYZ) 矩阵中转，色彩精度可能略低于机型对实测校准。')
        else:
            tier = 'pcs_libraw_fallback'
            warnings.append('当前机型组合使用通用 PCS (XYZ) 矩阵中转，色彩精度低于针对机型对的实测校准。')
        if iso_clamped:
            warnings.append('ISO 超出 PCS 校准范围，使用最近边界的转换参数。')
        if iso < writer.spec.min_processing_iso:
            warnings.append(f'RAW 显影使用 ISO {writer.spec.min_processing_iso}，EXIF 保留拍摄 ISO。')

        audit = dict(calibration_tier=tier, pcs_version=PCS_VERSION, source_pcs_origin=src_origin,
                     target_pcs_origin=dst_origin, single_illuminant_pcs=not has_dual,
                     projected_illuminant_side=projected_side,
                     warm_light_weight=warm_light_weight, unclamped_wb_projection=projection,
                     matrix_row_rgb=matrix.tolist())
        return MappingPlan(levels, writer.estimate_ctemp_position(levels), tuple(warnings),
                           {'matrix': matrix}, audit, warm_light_weight=warm_light_weight)
