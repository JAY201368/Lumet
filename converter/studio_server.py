"""Local Studio session and authenticated HTTP/SSE transport."""
from base64 import b64encode
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
import os
from pathlib import Path
from subprocess import TimeoutExpired
import queue as queues
import re
import secrets
import select
import socket
import sys
import threading
from tempfile import TemporaryDirectory
from time import monotonic
from urllib.parse import parse_qs, unquote, urlsplit
from uuid import uuid4

from raw_converter import HOME, STAGE_FRACTIONS, VERSION
from platform_support import open_path, run_tool
from raw_developer import Developer, LUTLayer, RenderOptions
from workflow import JPEG_STAGES, PhotoWorkflow
from studio_store import StudioStore, default_recipe, validate_recipe, validate_settings


MAX_HISTORY = 100


class ConflictError(ValueError):
    pass


def _array(values, field, *, paths=False):
    types = (str, Path) if paths else (str,)
    if not isinstance(values, (list, tuple)) or any(not isinstance(v, types) or not str(v).strip() for v in values):
        raise ValueError(f'{field} must be an array of non-empty strings')
    return values


def _discover_inputs(paths, *, extensions=None):
    extensions = extensions if extensions is not None else PhotoWorkflow().supported_extensions()
    valid, unsupported, duplicates, seen = [], [], [], set()
    for value in _array(paths, 'paths', paths=True):
        path = Path(value).expanduser().resolve()
        candidates = sorted(p for p in path.rglob('*') if p.is_file()) if path.is_dir() else [path]
        for file in candidates:
            file = file.resolve()
            if file in seen:
                if file.is_file() and file.suffix.lower() in extensions:
                    duplicates.append(str(file))
                continue
            seen.add(file)
            if file.is_file() and file.suffix.lower() in extensions:
                valid.append(file)
            else:
                unsupported.append(str(file))
    return valid, unsupported, duplicates


def collect_studio_inputs(paths, *, extensions=None):
    valid, unsupported, _ = _discover_inputs(paths, extensions=extensions)
    return valid, unsupported


def _timestamp():
    return datetime.now().strftime('%Y-%m-%d %H:%M:%S')


def resolve_bundle(path):
    chosen = Path(path).expanduser()
    wrapped = chosen / 'Wrapper/LUMIXLab.app'
    return str(wrapped if chosen.suffix.lower() == '.app' and wrapped.is_dir() else chosen)


def _report_item(photo, lut_names, styles):
    recipe = photo['recipe'].copy()
    recipe['photo_style_name'] = styles.get(recipe['photo_style'], (None, recipe['photo_style']))[1]
    for slot in ('lut1', 'lut2'):
        recipe[slot + '_name'] = lut_names.get(recipe.pop(slot + '_id'))
    return dict(photo_id=photo['id'], name=photo['name'], source=photo['path'],
                source_kind=photo['source_kind'], recipe_summary=recipe, status='pending', warnings=[])


class StudioSession:
    def __init__(self, store=None, preview=None, *, workflow=None, developer_factory=Developer):
        self.store = store if store is not None else StudioStore()
        self.workflow = workflow or PhotoWorkflow(bundle=self.store.get_settings()['lumix_bundle'] or None,
                                                  preview_engine=preview, developer_factory=developer_factory)
        self.preview = self.workflow.preview
        self.store.developer_registry = self.workflow.developer_registry
        self.store.converter_registry = self.workflow.converter_registry
        self.lock = threading.RLock()
        self._import_lock = threading.Lock()
        self.queue = []
        self.undo_queue_snapshot = self.undo_recipe_snapshot = None
        self._undo_stack = []
        self._redo_stack = []
        self.export_state = dict(running=False, stopping=False, progress=0., error=None)
        self.batch_report = None
        self.stop_event = threading.Event()
        self.worker = None
        self._subscribers = set()
        self._closed = False

    def _queue_state(self):
        return dict(queue=deepcopy(self.queue), can_undo_queue=self.undo_queue_snapshot is not None,
                    can_undo_recipes=self.undo_recipe_snapshot is not None,
                    can_undo=bool(self._undo_stack), can_redo=bool(self._redo_stack))

    def _push_history(self, snapshot):
        self._undo_stack.append(snapshot)
        del self._undo_stack[:-MAX_HISTORY]
        self._redo_stack.clear()

    def export_status(self):
        with self.lock:
            return dict(export_state=self.export_state.copy(), batch_report=deepcopy(self.batch_report))

    def bootstrap(self):
        with self.lock:
            return dict(version=VERSION, bundle=self.workflow.bundle_status(), capabilities=self.workflow.capabilities(),
                        settings=self.store.get_settings(),
                        luts=self.store.list_luts(), presets=self.store.list_presets(),
                        **self._queue_state(), **self.export_status())

    def _idle(self):
        if self._closed or self.export_state['running']:
            raise ConflictError('Studio is closed or an export is in progress')

    def _new_photo(self, path):
        convertible = self.workflow.requires_conversion(path)
        meta = self.workflow.inspect_photo_meta(path)
        if convertible:
            source_id = meta['source_camera']
            reg = self.workflow.converter_registry
            pairs = {p.target_model_id: p for p in reg.pairs_for_source(source_id)}
            if not pairs:
                raise ValueError(f'此源机型没有可用的目标 Lumix 机型：{source_id}')
            preferred = self.store.get_settings().get('default_target_model')
            pair = pairs.get(preferred) or pairs.get(self.workflow.default_target_model()) or next(iter(pairs.values()))
            recipe = default_recipe(pair.target_model_id, source_camera=source_id,
                                    developer_registry=self.workflow.developer_registry)
            modes = reg.modes_for_pair(pair)
            if not any(m.id == recipe['profile'] for m in modes):
                recipe['profile'] = modes[0].id
        else:
            source_id = None
            recipe = default_recipe(meta['camera_model'], developer_registry=self.workflow.developer_registry)
        return dict(id=uuid4().hex, path=str(path), name=path.name, source_kind=path.suffix.lower()[1:],
                    recipe=recipe, requires_conversion=convertible, source_camera=source_id,
                    detected_source_camera=source_id, detected_camera=meta.get('camera') or meta.get('camera_model'),
                    default_recipe=recipe.copy(), customized=False)

    def import_paths(self, paths):
        with self._import_lock:
            return self._import_paths(paths)

    def _import_paths(self, paths):
        with self.lock:
            self._idle()
            known = {p['path'] for p in self.queue}
        valid, unsupported, skipped = _discover_inputs(paths, extensions=self.workflow.supported_extensions())
        rejected = [dict(path=p, name=Path(p).name, reason=f'不支持的文件格式（{Path(p).suffix or "无后缀"}）')
                    for p in unsupported]
        skipped.extend(str(p) for p in valid if str(p) in known)
        pending = [p for p in valid if str(p) not in known]
        added = []
        # Publish an early batch while the next ExifTool call runs without the session lock.
        # Preserve the order of mixed folders and a single undo step for the whole import.
        start = 0
        while start < len(pending):
            chunk = pending[start:start + (4 if not start and len(pending) > 24 else 24)]
            start += len(chunk)
            self.workflow.prime_metadata(chunk)
            batch = []
            for path in chunk:
                try:
                    batch.append(self._new_photo(path))
                except (ValueError, OSError, TimeoutExpired) as exc:
                    reason = '读取 EXIF 拍摄信息超时' if isinstance(exc, TimeoutExpired) else str(exc)
                    unsupported.append(str(path))
                    rejected.append(dict(path=str(path), name=path.name, reason=reason))
            if not batch:
                continue
            with self.lock:
                self._idle()
                if not added:
                    self._push_history(deepcopy(self.queue))
                    self.undo_queue_snapshot = None
                self.queue.extend(batch)
                if start < len(pending):
                    self._emit('import_progress', dict(added=batch, first=not added))
                added.extend(batch)
        with self.lock:
            return dict(added=deepcopy(added), skipped_duplicates=skipped, unsupported=unsupported,
                        rejected=rejected, **self._queue_state())

    def _select(self, ids):
        wanted = set(_array(ids, 'photo_ids'))
        selected = [p for p in self.queue if p['id'] in wanted]
        if len(selected) != len(wanted):
            raise KeyError('Unknown photo ID')
        return selected

    def remove_photos(self, photo_ids):
        with self.lock:
            self._idle()
            removed = {p['id'] for p in self._select(photo_ids)}
            if removed:
                self._push_history(deepcopy(self.queue))
                self.undo_queue_snapshot = dict(queue=deepcopy(self.queue))
                self.queue = [p for p in self.queue if p['id'] not in removed]
                if not self.queue:
                    self.workflow.preview.release_images()
            return dict(removed_ids=sorted(removed), **self._queue_state())

    def clear_queue(self):
        with self.lock:
            self._idle()
            if self.queue:
                self._push_history(deepcopy(self.queue))
                self.undo_queue_snapshot = dict(queue=deepcopy(self.queue))
                self.queue.clear()
                self.workflow.preview.release_images()
            self.export_state['error'] = None
            return self._queue_state()

    def undo_queue(self):
        with self.lock:
            self._idle()
            if self.undo_queue_snapshot is not None:
                previous = self.undo_queue_snapshot['queue']
                if self.queue != previous:
                    self._push_history(deepcopy(self.queue))
                self.queue = previous
                self.undo_queue_snapshot = None
            return self._queue_state()

    @staticmethod
    def _set_recipe(photo, recipe):
        photo.update(recipe=recipe, source_camera=recipe['source_camera'], customized=recipe != photo['default_recipe'])

    def update_recipes(self, photo_ids, patch, *, record_undo=False):
        with self.lock:
            self._idle()
            if type(record_undo) is not bool:
                raise ValueError('record_undo must be boolean')
            photos = self._select(photo_ids)
            if not isinstance(patch, dict):
                raise ValueError('Invalid recipe patch')
            changes = []
            for photo in photos:
                updated = {**photo['recipe'], **patch}
                if not photo['requires_conversion']:
                    updated['source_camera'] = None
                    updated['target_model'] = photo['recipe']['target_model']
                elif updated['source_camera'] is None:
                    updated['source_camera'] = photo['recipe']['source_camera']
                # A full-recipe sync can span models with different style catalogs.
                models = self.workflow.developer_registry
                if (record_undo and 'source_camera' in patch and isinstance(updated['target_model'], str)
                        and models.has(updated['target_model'])):
                    if not photo['requires_conversion']:
                        updated['profile'] = photo['recipe']['profile']
                    style = updated['photo_style']
                    if (isinstance(style, str) and style not in models.get(updated['target_model']).styles
                            and any(style in model.styles for model in models.list_models())):
                        updated['photo_style'] = photo['recipe']['photo_style']
                validate_recipe(updated, converter_registry=self.workflow.converter_registry,
                                developer_registry=self.workflow.developer_registry)
                if photo['requires_conversion']:
                    reg = self.workflow.converter_registry
                    pair = reg.get_pair(updated['source_camera'], updated['target_model'])
                    if updated['profile'] not in {m.id for m in reg.modes_for_pair(pair)}:
                        raise ValueError('Unknown conversion profile for this camera pair')
                changes.append((photo, updated))
            for slot in ('lut1_id', 'lut2_id'):
                if patch.get(slot):
                    self.store.lut_path(patch[slot])
            if photos and record_undo:
                self.undo_recipe_snapshot = {p['id']: p['recipe'].copy() for p in photos}
            if any(photo['recipe'] != updated for photo, updated in changes):
                self._push_history(deepcopy(self.queue))
            for photo, updated in changes:
                self._set_recipe(photo, updated)
            return self._queue_state()

    def undo_recipes(self):
        with self.lock:
            self._idle()
            previous = self.undo_recipe_snapshot or {}
            changes = [(p, previous[p['id']]) for p in self.queue
                       if p['id'] in previous and p['recipe'] != previous[p['id']]]
            if changes:
                self._push_history(deepcopy(self.queue))
                for photo, recipe in changes:
                    self._set_recipe(photo, recipe)
            self.undo_recipe_snapshot = None
            return self._queue_state()

    def undo_history(self):
        with self.lock:
            self._idle()
            if self._undo_stack:
                previous = self._undo_stack.pop()
                self._redo_stack.append(deepcopy(self.queue))
                del self._redo_stack[:-MAX_HISTORY]
                self.queue = previous
                self.undo_queue_snapshot = self.undo_recipe_snapshot = None
            return self._queue_state()

    def redo_history(self):
        with self.lock:
            self._idle()
            if self._redo_stack:
                nxt = self._redo_stack.pop()
                self._undo_stack.append(deepcopy(self.queue))
                del self._undo_stack[:-MAX_HISTORY]
                self.queue = nxt
                self.undo_queue_snapshot = self.undo_recipe_snapshot = None
            return self._queue_state()

    def apply_preset(self, photo_ids, preset_id, *, scope='look'):
        with self.lock:
            self._idle()
            if scope not in ('look', 'full'):
                raise ValueError('Unknown preset scope')
            preset = next((p for p in self.store.list_presets() if p['id'] == preset_id), None)
            if preset is None:
                raise KeyError(preset_id)
            patch = {k: v for k, v in preset.items() if k in default_recipe() and
                     (scope == 'full' or k == 'photo_style' or k.startswith('lut'))}
            return self.update_recipes(photo_ids, patch, record_undo=True)

    def delete_lut(self, lut_id):
        with self.lock:
            self._idle()
            if not self.store.delete_lut(lut_id):
                raise KeyError(lut_id)
            def clear_refs(recipe):
                for key in ('lut1_id', 'lut2_id'):
                    if recipe[key] == lut_id:
                        recipe[key] = None
            queues = [self.queue, (self.undo_queue_snapshot or {}).get('queue', []),
                      *self._undo_stack, *self._redo_stack]
            for snapshot in queues:
                for photo in snapshot:
                    clear_refs(photo['recipe'])
                    self._set_recipe(photo, photo['recipe'])
            for recipe in (self.undo_recipe_snapshot or {}).values():
                clear_refs(recipe)
            return dict(deleted=True, library=self.store.list_luts(), **self._queue_state())

    def settings(self, patch):
        with self.lock:
            self._idle()
            if isinstance(patch, dict) and isinstance(patch.get('lumix_bundle'), str):
                stripped = patch['lumix_bundle'].strip()
                patch = {**patch, 'lumix_bundle': resolve_bundle(stripped) if stripped else ''}
            settings = self.store.update_settings(patch)
            if 'lumix_bundle' in patch:
                self.workflow.set_bundle(settings['lumix_bundle'] or None)
            return dict(settings=settings, bundle=self.workflow.bundle_status(), capabilities=self.workflow.capabilities())

    def subscribe(self):
        with self.lock:
            # Reserve one slot for the terminal sentinel.
            client = queues.Queue(maxsize=257)
            if self._closed:
                client.put(None)
            else:
                self._subscribers.add(client)
            return client

    def unsubscribe(self, client):
        with self.lock:
            self._subscribers.discard(client)

    def _emit(self, event, data):
        # Called under the session lock. A slow subscriber can reconnect and bootstrap.
        for client in tuple(self._subscribers):
            if client.qsize() >= client.maxsize - 1:
                self._subscribers.remove(client)
                client.put_nowait(None)
            else:
                client.put_nowait((event, deepcopy(data)))

    def close(self):
        with self.lock:
            self._closed = True
            self.stop_export()
            for client in self._subscribers:
                client.put_nowait(None)
            self._subscribers.clear()
            worker = self.worker
        if worker:
            worker.join()

    def render_options(self, recipe, *, linear=False, jpeg_quality=95, check_files=False):
        layers = []
        if not linear:
            for slot in ('lut1', 'lut2'):
                lut = recipe[slot+'_id']
                enabled = recipe[slot+'_enabled']
                if lut and (enabled or check_files):
                    path = self.store.lut_path(lut)
                    if check_files:
                        with path.open('rb'):
                            pass
                    if enabled:
                        layers.append(LUTLayer(path, recipe[slot+'_strength']))
        return RenderOptions(luts=tuple(layers), jpeg_quality=jpeg_quality, **{k: recipe[k] for k in
            ('photo_style', 'exposure_ev', 'wb_temp', 'wb_tint', 'sharpness', 'noise_reduction')})

    def _export_conflicts(self, photos, out, mode):
        reserved = set()
        conflicts = {}
        for i, photo in enumerate(photos):
            stem = Path(photo['path']).stem
            names = []
            if mode != 'rw2_only':
                names.append(stem + '.jpg')
            if mode != 'jpg_only' and photo['requires_conversion']:
                target = self.workflow.converter_registry.get_target(photo['recipe']['target_model'])
                base = f'{stem}_{target.spec.short_name}'
                names.extend([base + '.RW2', base + '.json'])
            for name in names:
                if name.casefold() in reserved or os.path.lexists(out / name):
                    conflicts[i] = name
                    break
            else:
                # Skipping a photo leaves all of its other names available.
                reserved.update(name.casefold() for name in names)
        return conflicts

    def start_export(self, payload):
        with self.lock:
            self._idle()
            if not self.queue:
                raise ValueError('Export queue is empty')
            if not isinstance(payload, dict) or payload.keys() - {'output_dir', 'output_mode', 'collision', 'jpeg_quality', 'photo_ids'}:
                raise ValueError('Invalid export request')
            patch = {k: v for k, v in payload.items() if k not in ('photo_ids', 'collision')}
            collision = payload.get('collision')
            if collision not in (None, 'rename', 'skip'):
                raise ValueError('Unknown collision policy')
            validate_settings(patch)
            settings = {**self.store.get_settings(), **patch}
            photos = self._select(payload['photo_ids']) if 'photo_ids' in payload else self.queue
            if not photos:
                raise ValueError('Select at least one photo')
            mode = settings['output_mode']
            jobs = []
            statuses = {}
            registry = self.workflow.developer_registry
            for photo in photos:
                recipe = photo['recipe']
                target = recipe['target_model']
                if photo['requires_conversion']:
                    self.workflow.require_target(target, mode)
                if mode != 'rw2_only':
                    if not registry.has(target):
                        raise ValueError(f'此机型尚无 JPG 显影配置：{target}')
                    if target not in statuses:
                        statuses[target] = self.workflow.bundle_status(target)
                    status = statuses[target]
                    if not status['available']:
                        raise ValueError(status['missing_reason'])
                    if recipe['photo_style'] not in {s['id'] for s in status['styles']}:
                        raise ValueError('缺少照片格调资源：' + recipe['photo_style'])
                options = self.render_options(recipe, jpeg_quality=settings['jpeg_quality'], check_files=True)
                jobs.append((photo['path'], recipe.get('source_camera'), target, recipe['profile'], options))
            out = Path(settings['output_dir']).expanduser().resolve()
            conflicts = self._export_conflicts(photos, out, mode)
            if conflicts and collision is None:
                return dict(conflicts=dict(count=len(conflicts), example=next(iter(conflicts.values()))))
            collision = collision or 'rename'
            skipped = set(conflicts) if collision == 'skip' else set()
            out.mkdir(parents=True, exist_ok=True)
            self.stop_event.clear()
            lut_names = {lut['id']: lut['name'] for lut in self.store.list_luts()}
            self.batch_report = dict(batch_id=uuid4().hex, started_at=_timestamp(), output_dir=str(out),
                                     output_mode=mode, collision=collision, status='running',
                                     counts=dict(total=len(jobs), success=0, failed=0, stopped=0, skipped=0),
                                     items=[_report_item(p, lut_names, registry.get(p['recipe']['target_model']).styles
                                                         if registry.has(p['recipe']['target_model']) else {})
                                            for p in photos])
            self.export_state = dict(running=True, stopping=False, progress=0., error=None, photo_id=None, stage=None)
            self.worker = threading.Thread(target=self._run, args=(jobs, out, mode, skipped),
                                           name='studio-export', daemon=True)
            try:
                self.worker.start()
            except RuntimeError as exc:
                self.export_state.update(running=False, error=str(exc))
                self.batch_report.update(status='finished', outcome='failed', finished_at=_timestamp())
                self.worker = None
                raise
            self._emit('export_started', self.export_status())
            return self.export_status()

    def _run(self, jobs, out, mode, skipped):
        with ThreadPoolExecutor(max_workers=1, thread_name_prefix='studio-read') as reader:
            self._process_jobs(jobs, out, mode, skipped, reader)
        with self.lock:
            report = self.batch_report
            outcome = 'stopped' if self.stop_event.is_set() else 'failed' if report['counts']['failed'] else 'completed'
            report.update(status='finished', outcome=outcome, finished_at=_timestamp())
            self.export_state.update(running=False, stopping=False, photo_id=None, stage=None)
            self._emit('export_finished', self.export_status())

    def _process_jobs(self, jobs, out, mode, skipped, reader):
        pending = None
        report = self.batch_report
        counts = report['counts']
        stages = STAGE_FRACTIONS if mode == 'rw2_only' else JPEG_STAGES
        for i, (source, source_camera, target, profile, options) in enumerate(jobs):
            # A speculative failure is retried by the normal job, with normal diagnostics.
            prepared = pending.result() if pending is not None and pending.exception() is None else None
            pending = None
            item = report['items'][i]
            with self.lock:
                if self.stop_event.is_set():
                    for remaining in report['items'][i:]:
                        remaining.update(status='stopped', elapsed_seconds=0.)
                        counts['stopped'] += 1
                        self._emit('photo_result', remaining)
                    break
                if i in skipped:
                    item.update(status='skipped', elapsed_seconds=0.)
                    counts['skipped'] += 1
                    self.export_state['progress'] = (i + 1) / len(jobs)
                    self._emit('photo_result', item)
                    continue
                started = monotonic()
                item['status'] = 'running'
                self.export_state.update(photo_id=item['photo_id'], stage=None)
            def progress(stage):
                nonlocal pending
                if (stage in ('编码 RW2', '显影、格调与 LUT') and pending is None
                        and i+1 < len(jobs) and i+1 not in skipped and not self.stop_event.is_set()):
                    path, camera, model, preset, _ = jobs[i+1]
                    pending = reader.submit(self.workflow.prepare_export, path, out, camera, model, preset, mode)
                # convert() also sends 完成 before JPEG development starts.
                if stage == '完成' and mode != 'rw2_only' and self.export_state['stage'] != '保存 JPG':
                    return
                with self.lock:
                    fraction = (i + stages.get(stage, 0)) / len(jobs)
                    self.export_state.update(stage=stage, progress=max(self.export_state['progress'], fraction))
                    self._emit('photo_stage', self.export_state)
            try:
                result = self.workflow.process_file(Path(source), out, options, source_camera=source_camera,
                                                    target_model=target, profile=profile, progress=progress,
                                                    output_mode=mode, prepared=prepared,
                                                    collision='error' if report['collision'] == 'skip' else 'rename')
                if mode != 'rw2_only' and self.export_state['stage'] == '保存 JPG':
                    progress('完成')
                warnings = [*result.get('warnings', []), *(result.get('conversion') or {}).get('warnings', [])]
                change = dict(status='success', result=result, warnings=list(dict.fromkeys(warnings)))
            except Exception as exc:
                change = dict(status='failed', error=str(exc))
            with self.lock:
                item.update(change, elapsed_seconds=round(monotonic() - started, 2))
                counts[item['status']] += 1
                self.export_state['progress'] = (i + 1) / len(jobs)
                if item['status'] == 'failed':
                    self.export_state['error'] = item['error']
                self._emit('photo_result', item)

    def stop_export(self):
        with self.lock:
            if self.export_state['running'] and not self.stop_event.is_set():
                self.stop_event.set()
                self.export_state['stopping'] = True
                self._emit('export_stopping', self.export_state)
            return self.export_status()

    def photo(self, photo_id):
        with self.lock:
            return deepcopy(self._select([photo_id])[0])

    def reveal(self, path, select=False):
        if not isinstance(path, str) or not path.strip() or type(select) is not bool:
            raise ValueError('Expected path and boolean select')
        target = Path(path).expanduser().resolve()
        with self.lock:
            allowed = {Path(p['path']) for p in self.queue}
            output_dir = Path(self.store.get_settings()['output_dir']).expanduser().resolve()
            if target == output_dir and not target.exists():
                raise FileNotFoundError('输出目录尚未创建，将在首次导出时自动创建')
            if self.batch_report:
                allowed.add(Path(self.batch_report['output_dir']))
                for item in self.batch_report['items']:
                    result = item.get('result', {})
                    for key in ('output', 'jpg_output', 'rw2_output'):
                        if result.get(key):
                            allowed.add(Path(result[key]).absolute())
            if target not in allowed and not target.is_relative_to(output_dir):
                raise PermissionError('Path is outside the Studio queue and outputs')
        if not target.exists():
            raise FileNotFoundError(target)
        if sys.platform == 'win32' and select:
            run_tool(['explorer.exe', '/select,', str(target)])
        elif sys.platform == 'darwin' and select:
            run_tool(['open', '-R', str(target)], check=True)
        else:
            open_path(target)
        return dict(path=str(target))


class _Handler(BaseHTTPRequestHandler):
    def log_request(self, code='-', size='-'):
        # EventSource authentication is in the URL. Never log request targets.
        pass

    def _send(self, code, body, content_type, headers=None):
        self.send_response(code)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('X-Content-Type-Options', 'nosniff')
        for k, v in (headers or {}).items():
            self.send_header(k, str(v))
        self.end_headers()
        self.wfile.write(body)

    def _json(self, data, status=200):
        self._send(status, json.dumps(data, ensure_ascii=False, allow_nan=False).encode(), 'application/json; charset=utf-8')

    def _body(self):
        length = int(self.headers.get('Content-Length', '0'))
        if not 0 <= length <= 4*1024*1024:
            raise ValueError('Invalid request size')
        body = json.loads(self.rfile.read(length)) if length else {}
        if not isinstance(body, dict):
            raise ValueError('Expected a JSON object')
        return body

    def _static(self, path):
        if path == '/':
            directory, name = HOME / 'web', 'index.html'
        elif path.startswith('/web/'):
            directory, name = HOME / 'web', path[5:]
        elif path.startswith('/fonts/'):
            directory, name = HOME / 'assets/fonts', path[7:]
        else:
            raise KeyError('Unknown endpoint')
        file = (directory / name).resolve()
        if not file.is_relative_to(directory.resolve()) or not file.is_file():
            raise FileNotFoundError('Studio asset not found')
        body = file.read_bytes()
        if file.name == 'index.html':
            token = self.server.studio.token
            tag = f'<meta name="studio-token" content="{token}">'
            html = body.decode()
            pattern = r"""<meta\b[^>]*\bname\s*=\s*["']studio-token["'][^>]*>"""
            html, count = re.subn(pattern, tag, html, flags=re.I)
            if not count:
                html, count = re.subn(r'<head\b[^>]*>', lambda m: m[0]+tag, html, count=1, flags=re.I)
                if not count:
                    html = tag + html
            if sys.platform == 'win32':
                html = html.replace('⌘ O', 'Ctrl + O').replace('⌥', 'Alt').replace('Metal', 'CPU')
            body = html.encode()
        types = {'.js': 'text/javascript; charset=utf-8', '.css': 'text/css; charset=utf-8',
                 '.html': 'text/html; charset=utf-8', '.svg': 'image/svg+xml', '.woff2': 'font/woff2'}
        self._send(200, body, types.get(file.suffix) or mimetypes.guess_type(file.name)[0] or 'application/octet-stream')

    def _events(self, session):
        client = session.subscribe()
        self.connection.settimeout(15)
        try:
            self.send_response(200)
            self.send_header('Content-Type', 'text/event-stream')
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.wfile.write(b': connected\n\n')
            self.wfile.flush()
            while True:
                try:
                    item = client.get(timeout=15)
                except queues.Empty:
                    frame = ': keepalive\n\n'
                else:
                    if item is None:
                        break
                    event, data = item
                    frame = f'event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n'
                self.wfile.write(frame.encode())
                self.wfile.flush()
        except (ConnectionError, TimeoutError):
            pass  # EventSource disconnected or stopped reading.
        finally:
            session.unsubscribe(client)

    def _binary(self, meta, body, fields):
        headers = {'X-' + name: meta[key] for name, key in fields}
        self._send(200, body, 'application/octet-stream', headers)

    def _get(self, route, query, session):
        store = session.store
        match route:
            case ['bootstrap']:
                return self._json(session.bootstrap())
            case ['events']:
                return self._events(session)
            case ['luts']:
                return self._json(store.list_luts())
            case ['presets']:
                return self._json(store.list_presets())
            case ['settings']:
                return self._json(store.get_settings())
            case ['export', 'status']:
                return self._json(session.export_status())
            case ['photo', photo_id, action] if action in ('meta', 'preview'):
                photo = session.photo(photo_id)
                path = Path(photo['path'])
                recipe = photo['recipe']
                source_camera = query.get('source_camera', recipe.get('source_camera')) if photo['requires_conversion'] else None
                meta, body = session.workflow.preview_base(
                    path, source_camera=source_camera, target_model=query.get('target_model', recipe['target_model']),
                    profile=query.get('profile', recipe['profile']), size=query.get('size', 'thumb' if action == 'meta' else 'full'),
                    background=query.get('background') == '1')
                if action == 'meta':
                    return self._json({**meta['exif'], **meta})
                # Include EXIF and routing with the pixels. The inspector never needs
                # to request a thumbnail simply to obtain the current image's EXIF.
                info = json.dumps({**meta['exif'], **meta}, ensure_ascii=False, allow_nan=False).encode()
                meta['photo_info'] = b64encode(info).decode('ascii') if len(info) < 12000 else ''
                meta['source_header'] = meta.get('source_camera') or ''
                meta['requires_conversion'] = int(meta['requires_conversion'])
                meta['out_w'], meta['out_h'] = meta['output_size']
                meta['as_shot_wb_header'] = ','.join(f'{v:.10g}' for v in meta['as_shot_wb'])
                meta['as_shot_kelvin_header'] = f"{meta['as_shot_kelvin']:.6f}"
                meta['as_shot_dbb_header'] = f"{meta['as_shot_dbb']:.8f}"
                meta['exposure_header'] = json.dumps(meta['exposure_response'], separators=(',', ':'), allow_nan=False)
                meta['wb_anchors_header'] = ','.join(f'{v:.10g}' for v in meta['wb_anchors'])
                route_headers = [(name, key) for name, key in (('Pair-Tier', 'pair_tier'), ('Strategy', 'strategy'),
                                  ('Calibration-Quality', 'calibration_quality')) if meta.get(key)]
                return self._binary(meta, body, [*route_headers, ('Photo-Info', 'photo_info'), ('Width', 'width'), ('Height', 'height'), ('Green-Gain', 'green_gain'),
                    ('Exposure-Response', 'exposure_header'), ('Style-Weight', 'style_weight'), ('ISO', 'iso'), ('Source-Style', 'source_style'),
                    ('Ctemp-Tag', 'ctemp_tag'), ('Orientation', 'orientation'), ('Output-Width', 'out_w'),
                    ('Output-Height', 'out_h'), ('Camera-Model', 'camera_model'),
                    ('Requires-Conversion', 'requires_conversion'), ('Source-Kind', 'source_kind'), ('Source-Camera', 'source_header'),
                    ('As-Shot-Wb', 'as_shot_wb_header'), ('As-Shot-Kelvin', 'as_shot_kelvin_header'),
                    ('As-Shot-Dbb', 'as_shot_dbb_header'), ('Wb-Anchors', 'wb_anchors_header')])
            case ['style', style_id, 'pack']:
                meta, body = session.workflow.style_pack(style_id, camera_model=query.get('model', session.workflow.default_target_model()),
                                                       iso=int(query.get('iso', 800)),
                                                       source_style=query.get('source_style'))
                meta['tone_enabled'] = int(meta['tone_enabled'])
                return self._binary(meta, body, [('Vlog-Clip', 'vlog_clip'), ('Tone-Enabled', 'tone_enabled'),
                    ('Gamma-Floats', 'gamma_floats'), ('Cube-Size', 'cube_size'), ('Tone-Floats', 'tone_floats')])
            case ['luts', lut_id, 'table']:
                meta, data = store.lut_table_bytes(lut_id)
                headers = {'X-Domain-'+k.title(): ','.join(map(str, meta['domain_'+k])) for k in ('min', 'max')}
                return self._send(200, data, 'application/octet-stream', headers)
            case _:
                raise KeyError('Unknown endpoint')

    def _refine(self, session, photo_id, data):
        photo = session.photo(photo_id)
        workflow = session.workflow
        recipe = validate_recipe(data.get('recipe'), converter_registry=workflow.converter_registry,
                                 developer_registry=workflow.developer_registry)
        if not photo['requires_conversion']:
            recipe.update(source_camera=None, target_model=photo['recipe']['target_model'], profile='auto')
        stage = data.get('stage')
        if stage not in ('linear', 'finished'):
            raise ValueError('Unknown preview stage')
        options = session.render_options(recipe, linear=stage == 'linear')

        def cancelled():
            if session._closed or session.export_state['running']:
                raise ConflictError('Studio is closed or an export is in progress')
            return bool(select.select([self.connection], [], [], 0)[0]) and not self.connection.recv(1, socket.MSG_PEEK)

        try:
            meta, body = workflow.refine_preview(photo['path'], recipe, options, data.get('rect'),
                                                 data.get('edge'), stage == 'finished', cancelled)
        except InterruptedError:
            return  # The requesting view disconnected.
        return self._binary(meta, body, [('Width', 'width'), ('Height', 'height'), ('Format', 'format')])

    def _mutate(self, route, data, session):
        store = session.store
        match self.command, route:
            case 'POST', ['queue', 'import']:
                return session.import_paths(data.get('paths'))
            case 'POST', ['queue', 'remove']:
                return session.remove_photos(data.get('photo_ids'))
            case 'POST', ['queue', 'clear']:
                return session.clear_queue()
            case 'POST', ['queue', 'undo']:
                return session.undo_queue()
            case 'POST', ['queue', 'recipes']:
                return session.update_recipes(data.get('photo_ids'), data.get('patch'),
                                              record_undo=data.get('record_undo', False))
            case 'POST', ['queue', 'recipes', 'undo']:
                return session.undo_recipes()
            case 'POST', ['history', 'undo']:
                return session.undo_history()
            case 'POST', ['history', 'redo']:
                return session.redo_history()
            case 'POST', ['queue', 'apply-preset']:
                return session.apply_preset(data.get('photo_ids'), data.get('preset_id'), scope=data.get('scope', 'look'))
            case 'POST', ['luts', 'import']:
                return store.import_luts(_array(data.get('paths'), 'paths'))
            case 'PATCH', ['luts', lut_id]:
                if data.keys() - {'name', 'favorite', 'default_style'}:
                    raise ValueError('Unknown LUT field')
                return store.update_lut(lut_id, **data)
            case 'DELETE', ['luts', lut_id]:
                return session.delete_lut(lut_id)
            case 'POST', ['presets']:
                return store.save_preset(data)
            case 'DELETE', ['presets', preset_id]:
                if not store.delete_preset(preset_id):
                    raise KeyError(preset_id)
                return dict(deleted=True)
            case 'PATCH', ['settings']:
                return session.settings(data)
            case 'POST', ['export', 'start']:
                return session.start_export(data)
            case 'POST', ['export', 'stop']:
                return session.stop_export()
            case 'POST', ['os', 'reveal']:
                return session.reveal(data.get('path'), data.get('select', False))
            case _:
                raise KeyError('Unknown endpoint')

    def _dispatch(self):
        studio = self.server.studio
        try:
            # The public index carries the token. Bind it to the loopback origin as well.
            if self.headers.get('Host') not in (f'127.0.0.1:{studio.port}', f'localhost:{studio.port}'):
                raise PermissionError('Invalid Studio host')
            url = urlsplit(self.path)
            path = unquote(url.path)
            if not path.startswith('/api/'):
                if self.command != 'GET':
                    raise KeyError('Unknown endpoint')
                return self._static(path)
            query = {k: v[-1] for k, v in parse_qs(url.query).items()}
            tokens = (self.headers.get('X-Studio-Token', ''), query.get('token', ''))
            if not any(secrets.compare_digest(t.encode(), studio.token.encode()) for t in tokens):
                return self._json(dict(error='Unauthorized'), 401)
            route = path[5:].split('/')
            if self.command == 'GET':
                return self._get(route, query, studio.session)
            if self.command == 'POST' and len(route) == 3 and route[0] == 'photo' and route[2] == 'refine':
                return self._refine(studio.session, route[1], self._body())
            if self.command == 'POST' and route == ['luts', 'upload']:
                name = query.get('name', '')
                length = int(self.headers.get('Content-Length', '0'))
                if Path(name).name != name or Path(name).suffix.lower() != '.cube':
                    raise ValueError('请选择 .cube 文件')
                if not 0 < length <= 16*1024*1024:
                    raise ValueError('Cube file must be between 1 byte and 16 MiB')
                with TemporaryDirectory() as directory:
                    file = Path(directory) / name
                    file.write_bytes(self.rfile.read(length))
                    return self._json(studio.session.store.import_luts([file], from_upload=True))
            return self._json(self._mutate(route, self._body(), studio.session))
        except (BrokenPipeError, ConnectionResetError):
            return
        except ConflictError as exc:
            self._json(dict(error=str(exc)), 409)
        except PermissionError as exc:
            self._json(dict(error=str(exc)), 403)
        except (KeyError, FileNotFoundError) as exc:
            self._json(dict(error=str(exc)), 404)
        except (ValueError, OSError, RuntimeError) as exc:
            self._json(dict(error=str(exc)), 400)
        except Exception as exc:
            self._json(dict(error=str(exc)), 500)

    do_GET = do_POST = do_PATCH = do_DELETE = _dispatch


class StudioServer:
    def __init__(self, session=None, *, port=0):
        self.session = session if session is not None else StudioSession()
        self.token = secrets.token_hex(16)
        self.httpd = ThreadingHTTPServer(('127.0.0.1', port), _Handler)
        self.httpd.studio = self
        self.port = self.httpd.server_port
        self.thread = None

    def start(self):
        if self.thread is None:
            self.thread = threading.Thread(target=self.httpd.serve_forever, kwargs={'poll_interval': .1},
                                           name='studio-http', daemon=True)
            self.thread.start()
        return f'http://127.0.0.1:{self.port}/'

    def stop(self):
        self.session.close()
        if self.thread is not None:
            self.httpd.shutdown()
            self.thread.join()
        self.httpd.server_close()
