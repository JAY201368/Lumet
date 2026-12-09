"""Stage only the explicit release file selection; never copy Git history."""
import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import shutil
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def selected_files(root, manifest):
    if manifest['schema_version'] != 1:
        raise ValueError('Unsupported manifest schema')
    seen = set()
    selected = []
    for name in manifest['files']:
        relative = PurePosixPath(name)
        if (not name or relative.is_absolute() or '..' in relative.parts
                or '\\' in name or relative.as_posix() != name
                or '.git' in relative.parts or name in seen):
            raise ValueError(f'Invalid or duplicate release path: {name}')
        source = root / name
        if any((root / Path(*relative.parts[:i])).is_symlink()
               for i in range(1, len(relative.parts) + 1)):
            raise ValueError(f'Symlinks are not release inputs: {name}')
        if not source.is_file():
            raise FileNotFoundError(name)
        if name.startswith('converter/assets/templates/'):
            expected = manifest.get('asset_sha256', {}).get(name)
            if not expected or hashlib.sha256(source.read_bytes()).hexdigest() != expected:
                raise ValueError(f'Template differs from the approved sanitized asset: {name}')
        seen.add(name)
        selected.append((name, source))
    if not selected:
        raise ValueError('Release selection is empty')
    return selected


def stage(root, manifest, destination):
    selected = selected_files(root, manifest)
    # lexists semantics also reject dangling links; never replace existing work.
    if destination.exists() or destination.is_symlink():
        raise FileExistsError(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.source-release-', dir=destination.parent) as temporary:
        staging = Path(temporary) / 'source'
        staging.mkdir()
        hashes = {}
        for name, source in selected:
            target = staging / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
            hashes[name] = hashlib.sha256(target.read_bytes()).hexdigest()
        record = {
            'status': manifest['status'],
            'publication_blockers': manifest['publication_blockers'],
            'sha256': hashes,
        }
        (staging / 'SOURCE_SELECTION.json').write_text(
            json.dumps(record, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        staging.rename(destination)
    return hashes


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path,
                        help='New directory to create; omit to validate the selection only')
    args = parser.parse_args()
    manifest = json.loads((ROOT / 'release/manifest.json').read_text(encoding='utf-8'))
    selection = selected_files(ROOT, manifest)
    if args.output is not None:
        stage(ROOT, manifest, args.output.absolute())
        print(f'Staged {len(selection)} files: {args.output.absolute()}')
    else:
        print(f'Validated {len(selection)} selected files.')
    print(f"Release status: {manifest['status']}")
    if manifest['publication_blockers']:
        print('Review publication_blockers in SOURCE_SELECTION.json / release/manifest.json.')


if __name__ == '__main__':
    main()
