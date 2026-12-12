"""Legacy Nikon Zf → S5M2 API backed by the standalone conversion package."""
import rawpy  # Shared module retained for callers patching rawpy.imread through this facade.

from platform_support import encoder_path, exiftool_command, run_tool
from raw_converter import (HOME, VERSION, STAGE_FRACTIONS, ConversionOptions, collect_sources,
                           convert_to_rw2, default_registry, probe_source, sha)
from raw_converter.__main__ import cli
from raw_converter.assets_loader import load_profile
from raw_converter.mappers import dual_illuminant_matrix as calibration
from raw_converter.mappers.dual_illuminant_matrix import apply_highlight_rolloff
from raw_converter.native_engine import convert_and_encode_native, write_mapping_params as _write_params
from raw_converter.pipeline import publish as _publish
from raw_converter.sources.nikon_zf import NikonZfAdapter
from raw_converter.targets.s5m2 import S5M2Rw2Writer, SRGB_LUT, XYZ_TO_SRGB, cropped_preview, verify_crop
from rw2 import assemble, codec_parameters, kelvin_position, prepare_metadata

PROFILES = load_profile(HOME/'assets/profiles.json')
_source = NikonZfAdapter()
_writer = S5M2Rw2Writer()
CAM_TO_XYZ = _writer.cam_to_xyz
CAM_TO_SRGB = _writer.cam_to_srgb
estimate_ctemp_position = _writer.estimate_ctemp_position
browsing_preview = _writer.browsing_preview
source_levels = _source.source_levels


def metadata(path):
    return probe_source(path, home=HOME)[1]


def anchors(iso):
    return calibration.anchors(iso, PROFILES)


def scene_profile(scene, iso):
    return calibration.scene_profile(scene, iso, PROFILES)


def choose_profile(iso, wb, mode='auto'):
    return calibration.choose_profile(iso, wb, mode, PROFILES)


def crop_geometry(size, shape):
    return _source.compute_crop_geometry(size, shape, _writer.spec).to_report_dict()


def publish(tmp, output_dir, stem, report):
    return _publish(tmp, output_dir, stem, report, _writer.spec.short_name)


def write_mapping_params(path, geometry, black, scale, ceiling, matrix, dst_size, inset, stripes=()):
    return _write_params(path, geometry, black, scale, ceiling, matrix, dst_size, inset, stripes)


def encode_mosaic(td, geometry, black, scale, ceiling, matrix, prefix):
    crop = geometry['output_crop']
    return convert_and_encode_native(td/'src.u16', geometry, black, scale, ceiling, matrix,
                                     _writer.spec.coded_size, (crop['left'], crop['top']),
                                     _writer.codec_parameters(prefix), td, home=HOME)


def convert(source, output_dir, mode='auto', lens_policy='neutral', status=lambda s: None, include_previews=True):
    registry = default_registry(HOME)
    # Keep the two legacy interception points local to this conversion.
    registry.sources['nikon_zf'].read_metadata = lambda path, *, home: metadata(path)
    registry.get_target('DC-S5M2').assemble_rw2 = assemble
    options = ConversionOptions(mode=mode, lens_policy=lens_policy, include_previews=include_previews)
    return convert_to_rw2(source, output_dir, options, registry=registry, status=status, home=HOME)


def collect(paths):
    return collect_sources(paths)


if __name__ == '__main__':
    raise SystemExit(cli())
