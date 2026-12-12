"""Command-line access to the same backend API available to the desktop APP."""
import argparse
import json
from pathlib import Path
import sys
from .backend import DEFAULT_BUNDLE, Developer, RenderOptions, LUTLayer


def add_render_arguments(parser):
    parser.add_argument('source', type=Path)
    parser.add_argument('-o', '--output', type=Path, required=True, help='Existing output directory')
    parser.add_argument('--style', help='Use the camera default when omitted')
    parser.add_argument('--lut', action='append', type=Path, default=[])
    parser.add_argument('--strength', action='append', type=float, default=[], help='0..1 per LUT; defaults to 1')
    parser.add_argument('--sharpness', type=float, default=50)
    parser.add_argument('--noise-reduction', type=float, default=50)
    parser.add_argument('--exposure', type=float, default=0.0)
    parser.add_argument('--wb-temp', type=float, default=0.0)
    parser.add_argument('--wb-tint', type=float, default=0.0)
    parser.add_argument('--collision', choices=('error', 'rename'), default='error')
    parser.add_argument('--quality', type=int, default=95)
    parser.add_argument('--no-lens-correction', action='store_true')
    parser.add_argument('--bundle', default=DEFAULT_BUNDLE, help='Override the built-in Lumix resource directory')


def render_options(parser, args):
    if len(args.lut) > 2 or (args.strength and len(args.lut) != len(args.strength)):
        parser.error('Use at most two --lut options and one --strength per LUT')
    levels = args.strength or [1.] * len(args.lut)
    return RenderOptions(photo_style=args.style, luts=tuple(LUTLayer(p, s) for p, s in zip(args.lut, levels)),
                         sharpness=args.sharpness, noise_reduction=args.noise_reduction,
                         exposure_ev=args.exposure, wb_temp=args.wb_temp, wb_tint=args.wb_tint,
                         jpeg_quality=args.quality, lens_correction=not args.no_lens_correction)


def main(argv=None):
    parser = argparse.ArgumentParser(description='Lumix RW2 → JPG')
    add_render_arguments(parser)
    args = parser.parse_args(argv)
    if args.source.suffix.lower() != '.rw2':
        parser.error('Expected native Lumix RW2. Run python -m workflow or convert with python -m raw_converter first.')
    options = render_options(parser, args)
    try:
        result = Developer(args.bundle).develop_rw2(args.source, args.output / (args.source.stem + '.jpg'), options,
                                                    collision=args.collision,
                                                    progress=lambda msg: print(msg, file=sys.stderr, flush=True))
    except (ValueError, OSError, RuntimeError) as error:
        print(str(error), file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
