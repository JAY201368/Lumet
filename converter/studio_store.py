"""Managed Studio assets, look recipes and local preferences."""
from datetime import datetime, timezone
from functools import lru_cache
import hashlib
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory
from threading import RLock
from uuid import uuid4

import numpy as np

from raw_developer.backend import STYLES, adjustment_gains
from raw_developer.cube_lut import read_cube

LEGACY_DEFAULT_BUNDLE = '/Applications/LUMIX Lab.app/Wrapper/LUMIXLab.app'


def default_recipe():
    return dict(profile='auto', photo_style='standard', lut1_id=None, lut1_strength=1., lut1_enabled=True,
                lut2_id=None, lut2_strength=1., lut2_enabled=True, exposure_ev=0., wb_temp=0., wb_tint=0.,
                sharpness=50., noise_reduction=50.)


def _string(value, field):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f'{field} must be a non-empty string')
    return value.strip()


def validate_recipe(patch):
    recipe = default_recipe()
    if not isinstance(patch, dict) or patch.keys() - recipe.keys():
        raise ValueError('Unknown recipe field or invalid patch')
    recipe.update(patch)
    if recipe['profile'] not in ('auto', 'daylight', 'lowlight') or recipe['photo_style'] not in tuple(STYLES):
        raise ValueError('Unknown profile or photo style')
    adjustment_gains(recipe['exposure_ev'], recipe['wb_temp'], recipe['wb_tint'])
    for key, limit in (('sharpness', 100), ('noise_reduction', 100), ('lut1_strength', 1), ('lut2_strength', 1)):
        value = recipe[key]
        if type(value) not in (float, int) or not 0 <= value <= limit:
            raise ValueError(f'{key} must be within [0, {limit}]')
    for slot in ('lut1', 'lut2'):
        if not isinstance(recipe[slot+'_enabled'], bool):
            raise ValueError(f'{slot}_enabled must be a boolean')
        if recipe[slot+'_id'] is not None:
            _string(recipe[slot+'_id'], slot+'_id')
    return recipe


def default_settings():
    return dict(output_dir=str(Path.home() / 'Pictures/Zf2Lumix'), output_mode='jpg_only',
                collision='rename', jpeg_quality=95, lumix_bundle='')


def validate_settings(patch):
    if not isinstance(patch, dict) or patch.keys() - default_settings().keys():
        raise ValueError('Unknown settings field or invalid patch')
    for key, value in patch.items():
        if key == 'output_dir':
            _string(value, key)
        elif key == 'lumix_bundle' and not isinstance(value, str):
            raise ValueError('lumix_bundle must be a string')
        elif key == 'output_mode' and value not in ('jpg_only', 'rw2_only', 'rw2_and_jpg'):
            raise ValueError('Unknown output mode')
        elif key == 'collision' and value not in ('error', 'rename'):
            raise ValueError('Unknown collision policy')
        elif key == 'jpeg_quality' and (type(value) is not int or not 1 <= value <= 100):
            raise ValueError('JPEG quality must be within 1–100')


def _now():
    return datetime.now(timezone.utc).isoformat()


class StudioStore:
    def __init__(self, root_dir=None):
        self.root = Path(root_dir or Path.home() / 'Library/Application Support/Zf2Lumix').expanduser()
        self.luts = self.root / 'luts'
        self.luts.mkdir(parents=True, exist_ok=True)
        self._lock = RLock()
        self._table = lru_cache(maxsize=16)(lambda path, mtime, size: read_cube(path))
        for key, initial in (('lut_library', []), ('presets', []), ('settings', default_settings())):
            if not (self.root / f'{key}.json').exists():
                self._save(key, initial)

    def _load(self, key):
        return json.loads((self.root / f'{key}.json').read_text(encoding='utf-8'))

    def _save(self, key, data):
        with NamedTemporaryFile('w', dir=self.root, encoding='utf-8', delete=False) as stream:
            tmp = Path(stream.name)
            try:
                json.dump(data, stream, ensure_ascii=False, indent=2, allow_nan=False)
                stream.flush()
                os.fsync(stream.fileno())
                stream.close()
                os.replace(tmp, self.root / f'{key}.json')
            finally:
                tmp.unlink(missing_ok=True)

    def list_luts(self):
        with self._lock:
            return sorted(self._load('lut_library'), key=lambda v: (v['favorite'], v['imported_at']), reverse=True)

    def import_luts(self, paths):
        imported, duplicates, rejected = [], [], []
        with self._lock:
            library = self.list_luts()
            known = {v['sha256']: v for v in library}
            for value in paths:
                path = Path(value).expanduser()
                files = sorted(p for p in path.rglob('*') if p.suffix.lower() == '.cube' and p.is_file()) if path.is_dir() else [path]
                for file in files:
                    try:
                        if file.suffix.lower() != '.cube':
                            raise ValueError('仅支持 .cube 格式的 33³ 3D LUT 文件')
                        if not file.is_file():
                            raise FileNotFoundError(f'LUT file not found: {file}')
                        # Parse the same immutable snapshot we hash and publish.
                        with file.open('rb') as source:
                            data = source.read(16*1024*1024 + 1)
                        if len(data) > 16*1024*1024:
                            raise ValueError('Cube file exceeds 16 MiB limit')
                        sha = hashlib.sha256(data).hexdigest()
                        if sha in known:
                            duplicates.append(known[sha])
                            continue
                        with TemporaryDirectory(dir=self.luts) as directory:
                            snapshot = Path(directory) / file.name
                            snapshot.write_bytes(data)
                            cube = read_cube(snapshot)
                            lut_id = sha[:16]
                            if any(v['id'] == lut_id for v in library):
                                raise ValueError('LUT ID collision')
                            managed = self.luts / (lut_id + '.cube')
                            record = dict(id=lut_id, name=cube.title or file.stem, filename=file.name,
                                          source_path=str(file.resolve()), managed_file=managed.name, sha256=sha,
                                          size=33, domain_min=list(cube.domain_min), domain_max=list(cube.domain_max),
                                          favorite=False, imported_at=_now())
                            os.replace(snapshot, managed)
                            try:
                                self._save('lut_library', [*library, record])
                            except Exception:
                                managed.unlink(missing_ok=True)
                                raise
                        library.append(record)
                        known[sha] = record
                        imported.append(record)
                    except (ValueError, OSError) as err:
                        rejected.append(dict(path=str(file), name=file.name, reason=str(err)))
            return dict(imported=imported, duplicates=duplicates, rejected=rejected, library=self.list_luts())

    @staticmethod
    def _find(records, record_id):
        for record in records:
            if record['id'] == record_id:
                return record
        raise KeyError(record_id)

    def update_lut(self, lut_id, *, name=None, favorite=None):
        with self._lock:
            library = self.list_luts()
            record = self._find(library, lut_id)
            if name is not None:
                record['name'] = _string(name, 'name')
            if favorite is not None:
                if type(favorite) is not bool:
                    raise ValueError('favorite must be a boolean')
                record['favorite'] = favorite
            self._save('lut_library', library)
            return record

    def delete_lut(self, lut_id):
        with self._lock:
            library = self.list_luts()
            remaining = [v for v in library if v['id'] != lut_id]
            if len(library) == len(remaining):
                return False
            file = self.luts / self._find(library, lut_id)['managed_file']
            # Roll back the file move if publication of the new index fails.
            with TemporaryDirectory(dir=self.luts) as directory:
                backup = Path(directory) / 'removed'
                if file.exists():
                    file.rename(backup)
                try:
                    self._save('lut_library', remaining)
                except Exception:
                    if backup.exists():
                        backup.rename(file)
                    raise
            self._table.cache_clear()
            return True

    def lut_path(self, lut_id):
        with self._lock:
            record = self._find(self.list_luts(), lut_id)
            path = self.luts / record['managed_file']
            if not path.is_file():
                raise FileNotFoundError(path)
            return path

    def lut_table_bytes(self, lut_id):
        with self._lock:
            record = self._find(self.list_luts(), lut_id)
            path = self.lut_path(lut_id)
            stat = path.stat()
            cube = self._table(path, stat.st_mtime_ns, stat.st_size)
            packed = np.column_stack((cube.values, np.ones(33**3, dtype=np.float32))).astype('<f4')
            return record, packed.tobytes()

    def list_presets(self):
        with self._lock:
            return self._load('presets')

    def save_preset(self, data):
        with self._lock:
            data = dict(data)
            name = _string(data.pop('name', None), 'name')
            if 'photo_style' not in data:
                raise ValueError('photo_style is required')
            preset = validate_recipe(data)
            preset.pop('profile')
            preset.update(id=uuid4().hex, name=name, created_at=_now())
            self._save('presets', [*self.list_presets(), preset])
            return preset

    def delete_preset(self, preset_id):
        with self._lock:
            presets = self.list_presets()
            remaining = [v for v in presets if v['id'] != preset_id]
            if len(presets) == len(remaining):
                return False
            self._save('presets', remaining)
            return True

    def get_settings(self):
        with self._lock:
            settings = {**default_settings(), **self._load('settings')}
            if settings.get('lumix_bundle') == LEGACY_DEFAULT_BUNDLE:
                settings['lumix_bundle'] = ''
            return settings

    def update_settings(self, patch):
        validate_settings(patch)
        with self._lock:
            settings = {**self.get_settings(), **patch}
            self._save('settings', settings)
            return settings
