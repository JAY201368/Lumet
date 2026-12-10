"""Desktop and CLI entrypoint for Lumet Studio."""
import sys



def main():
    if sys.argv[1:2] == ['--self-test'] and len(sys.argv) <= 3:
        from diagnostics import self_test
        return self_test(*sys.argv[2:])
    if '--cli' in sys.argv:
        from raw_converter.__main__ import cli
        return cli(sys.argv[sys.argv.index('--cli') + 1:])
    if '--develop' in sys.argv:
        from workflow import main as develop
        return develop(sys.argv[sys.argv.index('--develop') + 1:])
    from studio_app import main as studio_main
    return studio_main([arg for arg in sys.argv[1:] if not arg.startswith('-psn_')])


if __name__ == '__main__':
    raise SystemExit(main())
