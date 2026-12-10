import argparse
import sys

from . import ConversionOptions, collect_sources, convert_to_rw2, default_registry


def cli(argv=None):
    registry = default_registry()
    parser = argparse.ArgumentParser(description='Convert camera RAW files to Lumix RW2')
    parser.add_argument('inputs', nargs='+')
    parser.add_argument('-o', '--output', required=True)
    parser.add_argument('--target', choices=registry.targets, default=registry.default_target_model())
    modes = dict.fromkeys(mode.id for mapper in registry.mappers.values() for mode in mapper.supported_modes)
    parser.add_argument('--profile', choices=modes, default='auto')
    parser.add_argument('--strategy', choices=sorted(registry.mappers), default=None)
    parser.add_argument('--lens-policy', choices=['neutral', 'template'], default='neutral')
    args = parser.parse_args(argv)
    items = collect_sources(args.inputs, registry=registry)
    if not items:
        parser.error('没有找到支持的 RAW 文件')
    options = ConversionOptions(args.target, args.profile, args.lens_policy, strategy=args.strategy)
    errors = 0
    for path in items:
        try:
            out, report = convert_to_rw2(path, args.output, options, registry=registry,
                                         status=lambda s: print(f'{path.name}: {s}', flush=True))
            print(out, flush=True)
            for warning in report['warnings']:
                print('提示：'+warning, flush=True)
        except Exception as exc:
            errors += 1
            print(f'失败 {path}: {exc}', file=sys.stderr, flush=True)
    return 1 if errors else 0


if __name__ == '__main__':
    raise SystemExit(cli())
