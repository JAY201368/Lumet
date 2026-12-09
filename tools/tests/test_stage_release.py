import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

SPEC = importlib.util.spec_from_file_location('stage_release', Path(__file__).resolve().parents[1] / 'stage_release.py')
release = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(release)


class SourceSelectionTests(unittest.TestCase):
    def manifest(self, files):
        return dict(schema_version=1, files=files, status='prepared', publication_blockers=['license'])

    def test_only_selected_files_and_hashes_are_staged(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / 'source.py').write_text('print(1)\n')
            (root / 'private.NEF').write_bytes(b'private')
            (root / '.git').mkdir()
            (root / '.git/config').write_text('private history')
            destination = root / 'output'
            hashes = release.stage(root, self.manifest(['source.py']), destination)
            self.assertEqual({p.name for p in destination.iterdir()}, {'source.py', 'SOURCE_SELECTION.json'})
            record = json.loads((destination / 'SOURCE_SELECTION.json').read_text())
            self.assertEqual(record['sha256'], hashes)
            self.assertEqual(record['publication_blockers'], ['license'])
            with self.assertRaises(FileExistsError):
                release.stage(root, self.manifest(['source.py']), destination)

    def test_unsafe_missing_and_duplicate_paths_are_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / 'source.py').touch()
            (root / 'link.py').symlink_to(root / 'source.py')
            for files in [['../outside'], ['/absolute'], ['.git/config'],
                          ['source.py', 'source.py'], ['missing'], ['link.py'], []]:
                with self.subTest(files=files), self.assertRaises((ValueError, FileNotFoundError)):
                    release.selected_files(root, self.manifest(files))

    def test_current_manifest_excludes_local_assets_and_history(self):
        root = Path(__file__).resolve().parents[2]
        manifest = json.loads((root / 'release/manifest.json').read_text())
        names = {name for name, _ in release.selected_files(root, manifest)}
        self.assertIn('converter/app.py', names)
        self.assertIn('converter/raw_developer/backend.py', names)
        self.assertIn('LICENSE', names)
        self.assertIn('converter/assets/profiles.json', names)
        templates = {name for name in names if name.startswith('converter/assets/templates/')}
        self.assertEqual(len(templates), 32)
        self.assertTrue(templates <= manifest['asset_sha256'].keys())
        public_material = {
            'LICENSE', '.gitignore', 'README.md', 'docs/.nojekyll',
            'docs/index.html', 'docs/style.css', 'docs/showcase.js',
            'docs/guide.md', 'docs/raw-development.md',
            'docs/assets/icon.png', 'docs/assets/interface.png',
            'docs/assets/converting.png', 'docs/assets/records.png',
            'docs/assets/detail.png',
        }
        self.assertTrue(public_material <= names)
        for name in names:
            self.assertTrue(name in public_material or name.startswith('converter/'))
            self.assertNotIn(name, {'converter/raw_developer/nr-parameter-curves.json',
                                   'converter/encode_pana8'})

    def test_templates_require_the_reviewed_sanitized_hash(self):
        import hashlib
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            name = 'converter/assets/templates/test.prefix.z'
            path = root / name
            path.parent.mkdir(parents=True)
            path.write_bytes(b'clean')
            manifest = self.manifest([name])
            with self.assertRaises(ValueError):
                release.selected_files(root, manifest)
            manifest['asset_sha256'] = {name: hashlib.sha256(b'clean').hexdigest()}
            self.assertEqual(len(release.selected_files(root, manifest)), 1)
            path.write_bytes(b'donor serial number')
            with self.assertRaises(ValueError):
                release.selected_files(root, manifest)


if __name__ == '__main__':
    unittest.main()
