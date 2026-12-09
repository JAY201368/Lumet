"""Desktop and CLI entrypoint for Zf2Lumix Studio."""
import sys

from converter import cli


def main():
    if len(sys.argv) == 3 and sys.argv[1] == '--self-test':
        from diagnostics import self_test
        return self_test(sys.argv[2])
    if '--cli' in sys.argv:
        return cli(sys.argv[sys.argv.index('--cli') + 1:])
    from studio_app import main as studio_main
    return studio_main([arg for arg in sys.argv[1:] if not arg.startswith('-psn_')])


if __name__ == '__main__':
    raise SystemExit(main())
