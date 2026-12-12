"""Compare paired ColorChecker RAWs through the actual full-resolution JPEG path."""
import argparse
from dataclasses import asdict
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from PIL import Image

from calibrate_pcs import PATCH_NAMES, WHITE_D65, _locate_chart, _mask_for_quad, _verify_patch_order
from raw_converter import PcsMatrixMapper, default_registry, sha
from raw_developer import RenderOptions
from workflow import PhotoWorkflow


def lab_d65(srgb):
    rgb = np.where(srgb <= .04045, srgb/12.92, ((srgb+.055)/1.055)**2.4)
    xyz = rgb @ np.array([[.4124564, .2126729, .0193339],
                          [.3575761, .7151522, .1191920],
                          [.1804375, .0721750, .9503041]]) / WHITE_D65
    d = 6/29
    x, y, z = np.where(xyz > d**3, np.cbrt(xyz), xyz/(3*d*d) + 4/29).T
    return np.stack((116*y - 16, 500*(x-y), 200*(y-z)), axis=-1)


def delta_e_2000(first, second):
    """CIEDE2000 with unit parametric factors, including the zero-chroma cases."""
    l1, a1, b1 = np.asarray(first, dtype=float).T
    l2, a2, b2 = np.asarray(second, dtype=float).T

    def chroma_factor(c):
        return np.sqrt(c**7 / (c**7 + 25**7))

    def cos(deg):
        return np.cos(np.deg2rad(deg))

    c_avg = (np.hypot(a1, b1) + np.hypot(a2, b2))/2
    scale = 1 + .5*(1 - chroma_factor(c_avg))
    a1, a2 = a1*scale, a2*scale
    c1, c2 = np.hypot(a1, b1), np.hypot(a2, b2)
    h1, h2 = (np.rad2deg(np.arctan2(b, a)) % 360 for a, b in ((a1, b1), (a2, b2)))
    achromatic = c1*c2 == 0
    diff = h2 - h1
    dh = np.where(achromatic, 0., np.where(abs(diff) <= 180, diff, diff - np.sign(diff)*360))
    hue_sum = h1+h2
    hue = np.where(achromatic, hue_sum, np.where(abs(diff) <= 180, hue_sum/2,
                   (hue_sum + np.where(hue_sum < 360, 360., -360.))/2))
    t = 1 - .17*cos(hue-30) + .24*cos(2*hue) + .32*cos(3*hue+6) - .2*cos(4*hue-63)
    c = (c1 + c2)/2
    l_sq = ((l1 + l2)/2-50)**2
    dl = (l2-l1)/(1 + .015*l_sq/np.sqrt(20+l_sq))
    dc = (c2-c1)/(1 + .045*c)
    dh = 2*np.sqrt(c1*c2)*np.sin(np.deg2rad(dh/2))/(1 + .015*c*t)
    rt = -2*chroma_factor(c)*np.sin(np.deg2rad(60*np.exp(-((hue-275)/25)**2)))
    return np.sqrt(dl**2 + dc**2 + dh**2 + rt*dc*dh)


def read_chart(path):
    with Image.open(path) as image:
        rgb = np.asarray(image.convert('RGB'))
    _, quads, detection = _locate_chart(rgb)
    rows, clipped = [], []
    for name, quad in zip(PATCH_NAMES, quads, strict=True):
        region, mask = _mask_for_quad(.5*(quad+quad.mean(axis=0)), rgb.shape[:2], name)
        pixels = rgb[region][mask]
        rows.append(pixels.mean(axis=0)/255.)
        clipped.append(float(np.mean(((pixels == 0) | (pixels == 255)).any(axis=1))))
    srgb = np.array(rows)
    _verify_patch_order(srgb, srgb)
    return dict(detection=detection, srgb=srgb.tolist(), lab=lab_d65(srgb).tolist(),
                clipped_fraction=clipped)


def metrics(chart, reference):
    measured, target = (np.array(c['lab']) for c in (chart, reference))
    delta = delta_e_2000(measured, target)
    return dict(median=float(np.median(delta)), p90=float(np.percentile(delta, 90)),
                worst=PATCH_NAMES[delta.argmax()], maximum=float(delta.max()),
                skin_mean=float(delta[:2].mean()), cyan=float(delta[17]),
                gray_delta_l=float(np.mean(measured[18:, 0] - target[18:, 0])),
                by_patch=dict(zip(PATCH_NAMES, delta.tolist(), strict=True)))


def evaluate_pair(flow, source, target, modes, options, model, *, pcs_home=None):
    if not flow.requires_conversion(source) or flow.classify_path(target) != 'native_lumix':
        raise ValueError('请按源 RAW 和原生 Lumix RW2 的顺序提供样片')
    inputs = [flow.inspect_photo_meta(raw) for raw in (source, target)]
    src, dst = inputs
    if dst['camera_model'] != model or src['iso'] != dst['iso']:
        raise ValueError('配对原片的 ISO 或目标机型不一致')
    differences = [key for key in ('aperture', 'shutter') if src[key] != dst[key]]
    if differences:
        print(f'{source} 与 {target} 拍摄参数不同，报告保留原始亮度差异 {differences}', flush=True)

    def render(raw, mode):
        workflow = flow
        if mode == 'pcs_matrix':
            # Keep the explicit override and its frame cache separate from auto.
            reg = default_registry()
            if pcs_home is not None:
                reg.register_mapper(PcsMatrixMapper(home=pcs_home))
                reg.get_target(model).pcs_calibration = None
            reg.register_pair(reg.resolve_pair(src['source_camera'], model, strategy_id='pcs_matrix'))
            workflow = PhotoWorkflow(converter_registry=reg)
            mode = 'auto'
        with TemporaryDirectory() as directory:
            result = workflow.process_file(raw, directory, options, target_model=model, profile=mode,
                                           output_mode='jpg_only')
            chart = read_chart(result['jpg_output'])
            audit = result.get('conversion', {})
            keys = ('target_wb_levels', 'warm_light_weight', 'profile_version', 'match_strength',
                    'match_exposure_ev', 'match_wb_delta_ev', 'calibration_tier', 'projected_illuminant_side',
                    'source_pcs_origin', 'target_pcs_origin', 'strategy')
            chart['conversion'] = {key: audit[key] for key in keys if key in audit}
            return chart

    reference = render(target, 'auto')
    variants = {}
    for mode in modes:
        chart = render(source, mode)
        scores = metrics(chart, reference)
        variants[mode] = dict(chart=chart, delta_e_2000=scores)
        print(f"{source} {mode}  median {scores['median']:.3f}  P90 {scores['p90']:.3f}  "
              f"skin {scores['skin_mean']:.3f}  cyan {scores['cyan']:.3f}  gray ΔL* {scores['gray_delta_l']:+.3f}",
              flush=True)
    return dict(source=str(source), target=str(target), source_sha256=sha(source), target_sha256=sha(target),
                inputs=inputs, exposure_differences=differences, reference=reference, variants=variants)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--pair', type=Path, nargs=2, action='append', required=True, metavar=('SOURCE_RAW', 'NATIVE_RW2'))
    parser.add_argument('--profiles', nargs='+', default=['auto', 'match'],
                        help='Conversion modes or pcs_matrix to force automatic PCS composition')
    parser.add_argument('--pcs-home', type=Path, help='Isolated root containing assets/{sources,targets}/…/pcs.json')
    parser.add_argument('--target')
    parser.add_argument('-o', '--output', type=Path, required=True)
    args = parser.parse_args()
    flow = PhotoWorkflow()
    args.target = args.target or flow.default_target_model()
    options = RenderOptions().for_camera(flow.developer_registry.get(args.target))
    pairs = [evaluate_pair(flow, source, target, args.profiles, options, args.target, pcs_home=args.pcs_home)
             for source, target in args.pair]
    report = dict(target_model=args.target, options=asdict(options), patch_names=PATCH_NAMES, pairs=pairs)
    args.output.write_text(json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False)+'\n', encoding='utf-8')


if __name__ == '__main__':
    main()
