"""Static import edges (including lazy imports) and clean interpreter smoke tests."""
import ast
import os
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
COMMON = {'workflow', 'converter', 'rw2'}
FORBIDDEN = {'raw_converter': COMMON | {'raw_developer', 'jpeg_export'},
             'raw_developer': COMMON | {'raw_converter'}}


class ArchitectureTests(unittest.TestCase):
    def test_static_edges(self):
        for module in ('lumix_raw_contract', *FORBIDDEN):
            paths = (ROOT/module).rglob('*.py') if module in FORBIDDEN else [ROOT/(module+'.py')]
            for path in paths:
                for node in ast.walk(ast.parse(path.read_text())):
                    if isinstance(node, ast.Import):
                        names = [a.name for a in node.names]
                    elif isinstance(node, ast.ImportFrom):
                        if node.level:
                            depth = len(path.parent.relative_to(ROOT).parts)
                            self.assertLessEqual(node.level, depth, path)
                            continue
                        names = [node.module]
                        if node.module == 'platform_support' and module == 'raw_developer':
                            self.assertLessEqual({a.name for a in node.names}, {'exiftool_command', 'run_tool'}, path)
                    else:
                        if module == 'raw_developer' and isinstance(node, ast.Attribute):
                            self.assertNotEqual(node.attr, 'encoder_path', path)
                        continue
                    roots = {name.split('.')[0] for name in names}
                    if module == 'lumix_raw_contract':
                        self.assertLessEqual(roots, sys.stdlib_module_names | {'numpy'}, path)
                    else:
                        self.assertFalse(roots & FORBIDDEN[module], (path, names))
                        self.assertFalse(any(n.startswith('studio_') for n in roots), (path, names))

    def test_fresh_interpreters(self):
        env = dict(os.environ, PYTHONPATH=str(ROOT))
        subprocess.run([sys.executable, '-S', '-c', 'import lumix_raw_contract'], env=env, check=True)
        for module, forbidden in FORBIDDEN.items():
            with self.subTest(module=module):
                script = (f'import {module}, sys; bad = sys.modules.keys() & {forbidden!r}; '
                          'assert not bad and not any(m.startswith("studio_") for m in sys.modules), bad')
                subprocess.run([sys.executable, '-c', script], env=env, check=True)
