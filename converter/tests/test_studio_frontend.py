"""Wire contract of the zero-build frontend and its native entry point."""
from html.parser import HTMLParser
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import numpy as np

from raw_converter import HOME
from workflow import PhotoWorkflow
from raw_developer import adjustment_gains
from raw_developer.reference_wb import DEFAULT_S5M2_ANCHORS, pack_anchors, s5m2_wb_calc
from studio_app import StudioNativeAPI, _shortcut_command, dropped_paths, native_drop_payload, parse_args, route_drop
from studio_server import StudioServer, StudioSession
from studio_store import StudioStore, default_recipe


class Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tags = []
        self.visible_text = []

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))

    def handle_data(self, data):
        self.visible_text.append(data)


class FrontendContract(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        workflow = PhotoWorkflow()
        self.process = self.enterContext(patch.object(workflow, 'process_file'))
        self.session = StudioSession(StudioStore(self.root/'store'), workflow=workflow)
        self.server = StudioServer(self.session)
        self.url = self.server.start()
        self.addCleanup(self.server.stop)

    def test_local_assets_and_semantic_landmarks(self):
        with urlopen(self.url) as response:
            self.assertEqual(response.headers['Content-Type'], 'text/html; charset=utf-8')
            page = Page()
            page.feed(response.read().decode())
        self.assertIn(('meta', dict(name='studio-token', content=self.server.token)), page.tags)
        self.assertTrue({'main', 'nav', 'aside', 'footer', 'header'} <= {tag for tag, _ in page.tags})
        ids = {attrs.get('id') for _, attrs in page.tags}
        self.assertTrue({'stage-canvas', 'filmstrip', 'inspector', 'lut-library-overlay', 'batch-report-overlay',
                         'export-console', 'grid-view', 'advanced', 'empty-state', 'target-model'} <= ids)
        self.assertTrue(ids.isdisjoint({'style-model-badge', 'preset', 'preset-dialog', 'save-preset'}))
        self.assertNotIn('组合预设', ''.join(page.visible_text))
        self.assertNotIn('collision', ids)
        self.assertIn('collision-dialog', ids)
        self.assertNotIn('bundle-path', ids)
        self.assertNotIn('LUMIX Lab 资源', ''.join(page.visible_text))
        self.assertNotRegex(''.join(page.visible_text), r'[📷📸🎞✨⭐★←➕]|(?<!\d)×|×(?!\d)|Lorem ipsum|TODO')
        for name, mime in [('styles.css', 'text/css; charset=utf-8'), ('lumet-mark.svg', 'image/svg+xml'),
                           *((p.name, 'text/javascript; charset=utf-8') for p in (HOME/'web').glob('*.js'))]:
            with self.subTest(name=name), urlopen(self.url+'web/'+name) as response:
                self.assertEqual(response.status, 200)
                self.assertEqual(response.headers['Content-Type'], mime)
                self.assertTrue(response.read())
        for _, attrs in page.tags:
            for key in ('src', 'href'):
                if key in attrs:
                    self.assertTrue(attrs[key].startswith('/web/'))

    def test_darkroom_controls(self):
        page = Page()
        page.feed((HOME/'web/index.html').read_text())
        ids = [attrs['id'] for _, attrs in page.tags if 'id' in attrs]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertLessEqual({'wb-field', 'wb-picker', 'wb-kelvin', 'histogram-panel', 'spot-loupe',
                              'snap-capture', 'snap-hold', 'snap-swap', 'snap-clear', 'split-ref', 'swap-luts',
                              'preview-info', 'preview-info-popover',
                              'toggle-histogram', 'toggle-clipping', 'toggle-loupe', 'library-source'}, set(ids))

    def test_browser_cube_upload_and_duplicate(self):
        data = b'LUT_3D_SIZE 33\n' + b'0.25 0.5 0.75\n' * 33**3
        request = Request(self.url+'api/luts/upload?name=slot.cube', data=data,
                          headers={'X-Studio-Token': self.server.token, 'Content-Type': 'application/octet-stream'})
        with urlopen(request) as response:
            first, = json.load(response)['imported']
        with urlopen(request) as response:
            duplicate, = json.load(response)['duplicates']
        self.assertEqual(first['id'], duplicate['id'])
        self.assertEqual(first['filename'], 'slot.cube')
        self.assertEqual(first['source_path'], '')

    def test_camera_pipeline_and_rejection_controls(self):
        html = (HOME/'web/index.html').read_text()
        pipeline = html.split('<section id="camera-pipeline">', 1)[1].split('</section>', 1)[0]
        page = Page()
        page.feed(pipeline)
        controls = {attrs['id']: attrs for tag, attrs in page.tags if tag == 'select'}
        self.assertEqual(set(controls), {'source-camera', 'target-model'})
        for attrs in controls.values():
            self.assertNotIn('disabled', attrs)
        self.assertIn('id="pipeline-native"', pipeline)
        self.assertIn('原生松下 RAW，无需转换', pipeline)
        self.assertEqual(html.count('id="target-model"'), 1)
        self.assertNotIn('target-model-field', html)
        self.assertLess(html.index(pipeline), html.index('id="style-group"'))
        self.assertIn('id="photo-import-dialog" class="small-dialog"', html)
        app = (HOME/'web/app.js').read_text()
        for control in ('source-camera', 'target-model'):
            self.assertIn(f"$('{control}').onchange", app)
        self.assertIn("selectDialog('photo-import-dialog')", app)
        self.assertIn("query.set('source_camera'", (HOME/'web/preview.js').read_text())

    def test_history_shortcut_wiring(self):
        app = (HOME/'web/app.js').read_text()
        self.assertRegex(app, r'if \(e\.shiftKey\)\s*\{\s*if \(state\.can_redo\) guard\(runHistory\)\(\'history/redo\'\)')
        self.assertIn("guard(runHistory)('history/undo')", app)
        self.assertIn('await mutate(endpoint)', app)

    def test_report_snapshots_recipe_and_normalizes_warnings(self):
        source = self.root/'测试.NEF'
        source.touch()
        with patch.object(self.session.workflow, 'inspect_photo_meta', return_value=dict(source_camera='nikon_zf', camera='NIKON Z f')):
            photo = self.session.import_paths([source])['added'][0]
        self.session.update_recipes([photo['id']], dict(photo_style='natural', wb_temp=25))
        self.process.return_value = dict(output='file.rw2', warnings=['A', 'B'],
                                                                   conversion=dict(warnings=['B', 'C']))
        self.session.start_export(dict(output_dir=str(self.root), output_mode='rw2_only'))
        self.session.worker.join(4)
        item = self.session.batch_report['items'][0]
        self.assertEqual((item['name'], item['source_kind'], item['status']), (source.name, 'nef', 'success'))
        self.assertEqual(item['warnings'], ['A', 'B', 'C'])
        self.assertGreaterEqual(item['elapsed_seconds'], 0)
        summary = item['recipe_summary']
        self.assertEqual(set(summary), default_recipe().keys() - {'lut1_id', 'lut2_id'} |
                         {'lut1_name', 'lut2_name', 'photo_style_name'})
        self.assertEqual((summary['photo_style_name'], summary['wb_temp']), ('自然', 25))
        self.session.update_recipes([photo['id']], dict(wb_temp=0))
        self.assertEqual(summary['wb_temp'], 25)

    def test_output_directory_reveal_before_and_after_creation(self):
        path = self.root/'尚未导出'
        self.session.settings(dict(output_dir=str(path)))
        req = Request(self.url+'api/os/reveal', data=json.dumps({'path':str(path)}).encode(),
                      headers={'X-Studio-Token':self.server.token, 'Content-Type':'application/json'})
        with self.assertRaises(HTTPError) as error:
            urlopen(req)
        self.assertEqual(error.exception.code, 404)
        self.assertEqual(json.load(error.exception)['error'], '输出目录尚未创建，将在首次导出时自动创建')
        path.mkdir()
        with patch('studio_server.open_path') as opened, urlopen(req) as response:
            self.assertEqual(response.status, 200)
            opened.assert_called_once_with(path)


class NativeBridgeContract(unittest.TestCase):
    def test_native_drop_preserves_slot_and_photo_at_pointer(self):
        window = Mock()
        for slot in ('lut1', 'lut2'):
            target = {'slot': slot, 'zone': True, 'photoId': 'frame-2'}
            window.evaluate_js.return_value = target
            payload = native_drop_payload(window, {'clientX': 85, 'clientY': 122,
                'dataTransfer': {'files': [{'pywebviewFullPath': '/tmp/look.cube'}]}})
            window.evaluate_js.assert_called_with('window.__studioDropTarget?.(85.0, 122.0) || {}')
            self.assertEqual(payload, {'target': target, 'paths': {'photo_files': [], 'lut_files': ['/tmp/look.cube']}})

    def test_edit_shortcut_command(self):
        cmd, shift, option, control, caps_lock = 1, 2, 4, 8, 16
        cases = [('a', cmd, ('a', False, 'selectAll')),
                 ('z', cmd, ('z', False, 'undo')),
                 ('z', cmd | shift, ('z', True, 'redo')),
                 ('Z', cmd | shift | caps_lock, ('z', True, 'redo')),
                 ('z', cmd | option, None), ('z', cmd | control, None), ('a', cmd | shift, None),
                 ('z', shift, None), ('x', cmd, None), (None, cmd, None)]
        for key, flags, expected in cases:
            with self.subTest(key=key, flags=flags):
                self.assertEqual(_shortcut_command(key, flags, cmd_flag=cmd, shift_flag=shift,
                                                   modifier_mask=cmd | shift | option | control), expected)

    def test_arguments(self):
        args = parse_args(['a.NEF', 'b.RW2', '--no-open', '--port', '12345', '--store-dir', '/tmp/store', '--debug'])
        self.assertEqual(args.paths, ['a.NEF', 'b.RW2'])
        self.assertEqual((args.no_open, args.port, args.store_dir, args.debug), (True, 12345, Path('/tmp/store'), True))
        self.assertTrue(parse_args(['--browser']).browser)
        self.assertEqual(parse_args([]).port, 0)

    def test_native_picker_types_and_bundle(self):
        from webview import FileDialog
        window = Mock()
        bridge = StudioNativeAPI(window)
        for method, kind, multiple in [('pick_photo_files', FileDialog.OPEN, True),
                                       ('pick_lut_files', FileDialog.OPEN, True),
                                       ('pick_photo_folder', FileDialog.FOLDER, False),
                                       ('pick_lut_folder', FileDialog.FOLDER, False),
                                       ('pick_output_dir', FileDialog.FOLDER, False)]:
            with self.subTest(method=method):
                window.create_file_dialog.return_value = None
                self.assertEqual(getattr(bridge, method)(), [])
                self.assertEqual(window.create_file_dialog.call_args.args, (kind,))
                self.assertEqual(window.create_file_dialog.call_args.kwargs['allow_multiple'], multiple)
        with tempfile.TemporaryDirectory() as tmp:
            outer = Path(tmp)/'LUMIX Lab.app'
            inner = outer/'Wrapper/LUMIXLab.app'
            inner.mkdir(parents=True)
            window.create_file_dialog.return_value = [str(outer)]
            self.assertEqual(bridge.pick_lumix_bundle(), [str(inner)])

    def test_drop_routes_mixed_paths_and_folder_by_target(self):
        session = Mock()
        with tempfile.TemporaryDirectory() as folder:
            paths = ['A.NEF', 'B.rW2', 'C.CUBE', folder]
            files = [{'name':'unknown'}, *[{'pywebviewFullPath':p} for p in paths]]
            result = route_drop(session, dropped_paths({'dataTransfer':{'files':files}}), lut_zone=True)
            session.store.import_luts.assert_called_once_with(paths[2:])
            session.import_paths.assert_called_once_with(paths[:2])
            self.assertEqual(set(result), {'photos', 'luts'})
            route_drop(session, [folder])
            session.import_paths.assert_called_with([folder])

    @unittest.skipUnless(shutil.which('node'), 'Node.js unavailable')
    def test_refinement_viewports_and_superseded_adjustments(self):
        script = r"""
            import assert from 'node:assert/strict';
            import {previewWindow, Refinements} from './web/refinement.js';
            const base = {key:'raw', outW:6000, outH:4000};
            const bounds = {minX:0,minY:0,maxX:1,maxY:1};
            assert.deepEqual(previewWindow(base,bounds,.4), {rect:[0,0,6000,4000], edge:2400, uv:[0,0,1,1]});
            const tile = previewWindow(base,{minX:-1,minY:-1,maxX:2,maxY:2},1);
            assert.equal(tile.edge,tile.rect[2]);
            assert.ok(tile.rect[0]<2000 && tile.rect[0]+tile.rect[2]>4000 && tile.edge<2300);
            let run, resolve, signal, requested;
            globalThis.setTimeout=callback=>{run=callback;};
            const fetch=(url,method,body,abort)=>new Promise(done=>{
                signal=abort; requested=body;
                resolve=()=>done({headers:new Map([['X-Width',1],['X-Height',1],
                    ['X-Format',body.stage==='finished'?'rgb8':'rgba16f']]),
                    arrayBuffer:()=>new ArrayBuffer(body.stage==='finished'?3:8)});
            });
            const ref=new Refinements(fetch,()=>{},()=>{});
            const scene={base,recipe:{exposure_ev:0},style:{tone:0}};
            const sync=()=>ref.sync({scene,imageBounds:()=>bounds,fit:.4},{id:'a'});
            sync();
            const first=run();
            assert.equal(requested.stage,'linear');
            resolve(); await first; sync();
            const linear=scene.linear, stale=run();
            assert.ok(linear && !scene.finished);
            assert.equal(requested.stage,'finished');
            scene.recipe.exposure_ev=.7;
            sync();
            assert.ok(signal.aborted);
            resolve(); await stale;
            assert.equal(ref.tiles.size,1);
            const latest=run();
            assert.equal(requested.recipe.exposure_ev,.7);
            resolve(); await latest; sync();
            assert.ok(scene.finished && scene.linear===linear);
        """
        subprocess.run(['node', '--input-type=module', '-e', script], cwd=HOME, check=True)

    @unittest.skipUnless(shutil.which('node'), 'Node.js unavailable')
    def test_stage_samples_the_selected_refinement_texture(self):
        script = r"""
            import assert from 'node:assert/strict';
            import {StudioGLRenderer} from './web/webgl_renderer.js';
            const renderer=Object.create(StudioGLRenderer.prototype);
            const base={cameraModel:'S5M2',asShotWb:[2,1.5]};
            const linear={finished:false}, finished={finished:true};
            renderer.scene={base,recipe:{}};
            renderer.textures=(_,pack)=>[pack];
            renderer.u=new Proxy({}, {get:(_,name)=>name});
            const uniforms=new Map(), units=new Map();
            let active;
            renderer.gl={
                TEXTURE0:0, activeTexture(unit){active=unit;},
                bindTexture(_,texture){units.set(active,texture);},
                uniform1i(name,value){uniforms.set(name,value);},
                uniform1f(){}, uniform3f(){}, uniform3fv(){}, uniform4fv(){}, drawArrays(){}
            };
            const check=(mode,expected,stage)=>{
                renderer.pass(mode);
                assert.equal(uniforms.get('detailMode'),stage);
                const sampler=stage ? 'detail' : 'base';
                assert.equal(units.get(uniforms.get(sampler) ?? 0),expected);
            };
            check('current',base,0);
            renderer.scene.linear=linear;
            check('current',linear,1);
            renderer.scene.finished=finished;
            check('current',finished,2);
            check('original',linear,1);
        """
        subprocess.run(['node', '--input-type=module', '-e', script], cwd=HOME, check=True)

    @unittest.skipUnless(shutil.which('node'), 'Node.js syntax checker unavailable')
    def test_javascript_modules_parse(self):
        for path in (HOME/'web').glob('*.js'):
            with self.subTest(path=path.name):
                subprocess.run(['node', '--check', str(path)], check=True, capture_output=True)

    @unittest.skipUnless(shutil.which('node'), 'Node.js unavailable')
    def test_lut_selection_default_style_stacking(self):
        script = """
            import assert from 'node:assert/strict';
            import {lutSelectionPatch} from './web/ui.js';
            const bundle = {available: true, styles: [{id: 'standard'}, {id: 'natural'}, {id: 'vlog'}]};
            const std = {id: 'std', default_style: 'standard'};
            const nat = {id: 'nat', default_style: 'natural'};
            const vlog = {id: 'vlog', default_style: 'vlog'};
            const plain = {id: 'plain', default_style: null};
            const luts = [std, nat, vlog, plain];

            // Single LUT applies its own default_style.
            assert.deepEqual(lutSelectionPatch('lut1', vlog, {lut1_id: null, lut2_id: null}, luts, bundle),
                             {lut1_id: 'vlog', photo_style: 'vlog'});
            assert.deepEqual(lutSelectionPatch('lut1', plain, {lut1_id: null, lut2_id: null}, luts, bundle),
                             {lut1_id: 'plain'});
            assert.deepEqual(lutSelectionPatch('lut1', null, {lut1_id: 'vlog', lut2_id: 'nat'}, luts, bundle),
                             {lut1_id: null});

            // Stacked: one standard + one non-standard always picks the non-standard style.
            assert.deepEqual(lutSelectionPatch('lut2', std, {lut1_id: 'vlog', lut1_enabled: true, lut2_id: null}, luts, bundle),
                             {lut2_id: 'std', photo_style: 'vlog'});
            assert.deepEqual(lutSelectionPatch('lut2', vlog, {lut1_id: 'std', lut1_enabled: true, lut2_id: null}, luts, bundle),
                             {lut2_id: 'vlog', photo_style: 'vlog'});
            assert.deepEqual(lutSelectionPatch('lut1', std, {lut1_id: 'vlog', lut2_id: 'nat', lut2_enabled: true}, luts, bundle),
                             {lut1_id: 'std', photo_style: 'natural'});
            assert.deepEqual(lutSelectionPatch('lut1', nat, {lut1_id: null, lut2_id: 'std', lut2_enabled: true}, luts, bundle),
                             {lut1_id: 'nat', photo_style: 'natural'});

            // Stacked: both non-standard keeps the earlier-added (other slot) LUT's default style.
            assert.deepEqual(lutSelectionPatch('lut2', nat, {lut1_id: 'vlog', lut1_enabled: true, lut2_id: null}, luts, bundle),
                             {lut2_id: 'nat', photo_style: 'vlog'});
            assert.deepEqual(lutSelectionPatch('lut1', vlog, {lut1_id: null, lut2_id: 'nat', lut2_enabled: true}, luts, bundle),
                             {lut1_id: 'vlog', photo_style: 'natural'});

            // Stacked: both standard -> standard; other without default_style -> new style; other disabled -> new style.
            assert.deepEqual(lutSelectionPatch('lut2', std, {lut1_id: 'std', lut1_enabled: true, lut2_id: null}, luts, bundle),
                             {lut2_id: 'std', photo_style: 'standard'});
            assert.deepEqual(lutSelectionPatch('lut2', nat, {lut1_id: 'plain', lut1_enabled: true, lut2_id: null}, luts, bundle),
                             {lut2_id: 'nat', photo_style: 'natural'});
            assert.deepEqual(lutSelectionPatch('lut2', plain, {lut1_id: 'vlog', lut1_enabled: true, lut2_id: null}, luts, bundle),
                             {lut2_id: 'plain'});
            assert.deepEqual(lutSelectionPatch('lut2', std, {lut1_id: 'vlog', lut1_enabled: false, lut2_id: null}, luts, bundle),
                             {lut2_id: 'std', photo_style: 'standard'});
        """
        run = subprocess.run(['node', '--input-type=module', '-e', script], cwd=HOME, capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stderr)

    @unittest.skipUnless(shutil.which('node'), 'Node.js unavailable')
    def test_lut_menu_warms_visible_looks_and_draws_only_latest_hover(self):
        script = """
            import assert from 'node:assert/strict';
            import {Preview} from './web/preview.js';
            const frames=[], requests=[], uploaded=[], draws=[];
            globalThis.requestAnimationFrame=fn=>frames.push(fn);
            globalThis.document={getElementById:id=>({hidden:id==='histogram-panel',classList:{toggle(){}}})};
            const tick=()=>new Promise(resolve=>setImmediate(resolve));
            const paint=async()=>{frames.splice(0).forEach(fn=>fn()); await tick()};
            const photo=id=>({id:'raw',recipe:{lut1_id:'fixed',lut2_id:id,photo_style:'natural'}});
            const base={}, bundle={available:true}, original=photo(null);
            const renderer={
                scene:{base,recipe:original.recipe},
                prepareLook:s=>uploaded.push(s.recipe.lut2_id),
                render(){draws.push(this.scene.recipe.lut2_id)}
            };
            const preview=Object.assign(Object.create(Preview.prototype),{
                renderer,photo:original,bundle,menuLooks:new Map(),sequence:0,
                updateSafeInsets(){},syncDivider(){},syncScopes(){},updateLoupe(){},
                scene:p=>new Promise((resolve,reject)=>requests.push({
                    id:p.recipe.lut2_id,finish:()=>resolve({base,recipe:p.recipe}),reject
                }))
            });
            const hover=id=>preview.load(photo(id),bundle,{audition:true});
            preview.prepareLuts([1,2,3].map(photo));
            preview.prepareLuts([3,4,5].map(photo));
            requests[0].finish();
            await tick();
            assert.deepEqual(requests.map(r=>r.id),[1,3]);
            assert.deepEqual(uploaded,[]);
            requests[1].finish();
            await tick();
            requests[2].finish();
            await tick();
            requests[3].reject(Error('unavailable'));
            await tick();
            assert.deepEqual(uploaded,[3,4]);
            assert.equal(renderer.scene.recipe,original.recipe);
            await hover(3);
            await hover(4);
            await paint();
            assert.deepEqual(draws,[4]);
            assert.equal(requests.length,4);
            // First cold request starts immediately. Skip in-between options
            // and ignore its late result when the last choice wins.
            const pending=[hover(5),hover(6),hover(7)];
            await paint();
            assert.deepEqual(requests.slice(4).map(r=>r.id),[5,7]);
            requests[5].finish();
            await paint();
            requests[4].finish();
            await Promise.all(pending);
            await paint();
            assert.deepEqual(draws,[4,7]);
            preview.prepareLuts([8,9].map(photo));
            preview.prepareLuts([]);
            requests[6].finish();
            await tick();
            assert.deepEqual(uploaded,[3,4]);
            assert.equal(requests.length,7);
            assert.equal(original.recipe.lut2_id,null);
        """
        run = subprocess.run(['node', '--input-type=module', '-e', script], cwd=HOME, capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stderr)

    @unittest.skipUnless(shutil.which('node'), 'Node.js unavailable')
    def test_library_thumbnail_priority_reuse_and_stale_results(self):
        script = """
            import assert from 'node:assert/strict';
            import {Preview} from './web/preview.js';
            globalThis.window = {devicePixelRatio:2};
            const tick = ()=>new Promise(resolve=>setImmediate(resolve));
            const observer = {observe(){},unobserve(){}};
            const requests = [], rendered = [];
            const preview = Object.assign(Object.create(Preview.prototype), {
                visible:new Set(), nearby:new Set(), libraryImages:new Set(), libraryJobs:0,
                observer, resize:observer, prefetch:observer, bundle:{available:true},
                scene:photo=>new Promise((resolve,reject)=>{
                    requests.push({id:photo.recipe.lut1_id,finish:()=>resolve(photo),reject});
                }),
                renderer:{renderThumbnailToCanvas(base,style,a,b,recipe,canvas) {
                    assert.equal(canvas.photo.recipe.lut1_id,recipe.lut1_id);
                    rendered.push(recipe.lut1_id);
                }}
            });
            const photo = id=>({id:'reference',recipe:{lut1_id:id}});
            const cards = Array.from({length:8},(_,id)=>{
                const canvas = {library:true,isConnected:true,clientWidth:280,clientHeight:186,
                    parentElement:{classList:{add(){},remove(){},toggle(){}}},nextElementSibling:{}};
                preview.observe(canvas,photo(id));
                (id<7 ? preview.visible : preview.nearby).add(canvas);
                return canvas;
            });
            preview.scheduleThumbs();
            await tick();
            assert.deepEqual(requests.map(r=>r.id),[0,1,2,3,4,5]);
            preview.forget(cards[0]);
            preview.observe(cards[0],photo(10));
            preview.visible.add(cards[0]);
            requests[0].finish();
            requests[1].reject(Error('bad LUT'));
            await tick();
            assert.deepEqual(rendered,[]);
            assert.equal(cards[1].nextElementSibling.hidden,false);
            assert.deepEqual(requests.slice(6).map(r=>r.id),[6,10]);
            for (const r of requests.slice(2)) r.finish();
            await tick();
            assert.deepEqual(rendered,[2,3,4,5,6,10]);
            assert.equal(requests[8].id,7);
            requests[8].finish();
            await tick();
            preview.forget(cards[0]);
            preview.observe(cards[0],photo(10));
            preview.visible.add(cards[0]);
            preview.scheduleThumbs();
            await tick();
            assert.equal(requests.length,9);
            cards[0].clientHeight++;
            preview.scheduleThumbs();
            await tick();
            assert.equal(requests[9].id,10);
        """
        run = subprocess.run(['node', '--input-type=module', '-e', script], cwd=HOME, capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stderr)

    @unittest.skipUnless(shutil.which('node'), 'Node.js unavailable')
    def test_stage_geometry_and_pixel_picking(self):
        script = """
            import assert from 'node:assert/strict';
            import {StudioGLRenderer} from './web/webgl_renderer.js';
            import {Preview} from './web/preview.js';
            globalThis.window={devicePixelRatio:2};
            const r=Object.create(StudioGLRenderer.prototype);
            r.canvas={width:1200,height:800,clientWidth:600,clientHeight:400,
                getBoundingClientRect:()=>({left:10,top:20,width:600,height:400})};
            r.scene={base:{outW:2400,outH:1600}};
            r.safeInsets={top:18,left:18,right:18,bottom:62};
            r.pan=[0,0];r.zoom=null;
            const near=(a,b)=>assert.ok(Math.abs(a-b)<1e-8, a+' != '+b);
            const uv=(x,y)=>Preview.prototype.canvasToImageUv.call({renderer:r},x,y);
            near(r.fit,.4);
            let bounds=r.imageBounds(false);
            near(bounds.minY*400,18);near(bounds.maxY*400,338);
            assert.equal(uv(310,25),null);
            near(uv(310,198)[1],.5);
            r.zoom=r.fit*.35;
            bounds=r.imageBounds(false);
            near(bounds.maxX-bounds.minX,.28);near(bounds.maxY-bounds.minY,.28);
            near(uv(310,198)[0],.5);near(uv(310,198)[1],.5);
            r.zoom=1;r.pan=[999,-999];
            bounds=r.imageBounds(false);
            near(bounds.minX,0);near(bounds.maxY,1);
            near(uv(310,220)[0],.25);near(uv(310,220)[1],.75);
            r.pan=[.2,-.35];
            const g=r.imageGeometry(1201,801);
            near((g.centerX-g.ex/2)*1201,-599);
            near((g.centerY-g.ey/2)*801,-400);
            r.zoom=null;r.safeInsets={top:0,left:0,right:0,bottom:0};
            assert.deepEqual(r.imageBounds(false),{minX:0,maxX:1,minY:0,maxY:1});
        """
        subprocess.run(['node', '--input-type=module', '-e', script], cwd=HOME, check=True)

    @unittest.skipUnless(shutil.which('node'), 'Node.js unavailable')
    def test_darkroom_wb_roundtrip_and_half_float(self):
        script = """
            import assert from 'node:assert/strict';
            import {evaluateWbDisplay,solveNeutralWbSliders,adjustmentGains,decodeFloat16} from './web/wb_model.js';
            import {createReferenceBase,sampleLinear} from './web/preview.js';
            import {histogram} from './web/scopes.js';
            assert.equal(evaluateWbDisplay().asShotKelvin,5350);
            for (const base of [{},{asShotWb:[588/256,353/256]}]) {
                for (const [t,d] of [[0,0],[-65,-22],[42,0],[36,47],[-70,20],[80,-40]]) {
                    const view=evaluateWbDisplay(t,d,base), g=adjustmentGains(0,t,d,base);
                    const rgb=[.18/g.wbR,.18,.18/g.wbB];
                    const solved=solveNeutralWbSliders(rgb,base);
                    assert.deepEqual([solved.wb_temp,solved.wb_tint],[t,d]);
                    assert.ok(Math.abs(solved.targetKelvin-view.targetKelvin)<=1);
                    assert.equal(view.modified,Boolean(t||d));
                }
            }
            for (const rgb of [[.001,.2,.3],[.2,.97,.4],[NaN,.2,.2],[Infinity,1,1],[-.2,1,1]])
                assert.equal(solveNeutralWbSliders(rgb),null);
            for (const [bits,value] of [[0,0],[32768,-0],[1,2**-24],[0x400,2**-14],[0x3c00,1],
                [0xc000,-2],[0x7bff,65504],[0xfc00,-Infinity],[0x7c00,Infinity],[0x7e00,NaN]])
                assert.ok(Object.is(decodeFloat16(bits),value));
            const base=createReferenceBase();
            assert.equal(createReferenceBase(),base);
            assert.equal(base.data.length,180*120*4);
            assert.ok(sampleLinear(base,[.99,.99]).every(v=>v>.71 && v<.73));
            const h=histogram(new Uint8Array([1,1,1,255,254,0,0,255,25,90,2,255,3,4,5,255]));
            assert.equal(h.shadows,25);assert.equal(h.highlights,25);
            for (const b of h.bins) assert.equal(b.reduce((a,v)=>a+v),4);
        """
        run = subprocess.run(['node', '--input-type=module', '-e', script], cwd=HOME, capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stderr)

    @unittest.skipUnless(shutil.which('node'), 'Node.js unavailable')
    def test_registered_model_matches_python_wb(self):
        from raw_developer import Developer
        from raw_developer.reference_wb import LumixWBCalc
        data = dict(Developer().wb_calibration(), camera_matrix=[[1,0,0],[0,1,0],[0,0,1]])
        data['default_anchors'] = {**data['default_anchors'], '9':[535,256,410]}
        data['anchor_targets'] = {**data['anchor_targets'], '9':[5400,.003]}
        calc = LumixWBCalc(data)
        shot = [535/256,410/256]
        expected = calc.evaluate(shot, wb_temp=-33, wb_tint=27)
        script = """
            import fs from 'node:fs';
            import {registerModelCalibration, wbCalcForModel, defaultAsShotWbForModel, adjustmentGains} from './web/wb_model.js';
            const id = 'DC-S9-MOCK';
            registerModelCalibration(id,JSON.parse(fs.readFileSync(0,'utf8')));
            const shot = defaultAsShotWbForModel(id);
            const point = wbCalcForModel(id).wbToKelvin(...shot);
            const gains = adjustmentGains(0,-33,27,{cameraModel:id});
            console.log(JSON.stringify([...shot,...point,gains.wbR,gains.wbB]));
        """
        run = subprocess.run(['node','--input-type=module','-e',script], cwd=HOME,
                             input=json.dumps(data), text=True, capture_output=True, check=True)
        np.testing.assert_allclose(json.loads(run.stdout), [*shot,*calc.wb_to_kelvin(*shot),
                                   expected['wb_r'],expected['wb_b']], atol=1e-8,rtol=0)

    @unittest.skipUnless(shutil.which('node'), 'Node.js unavailable')
    def test_wb_model_matches_calibration_and_python_gains(self):
        path = HOME / 'raw_developer/wb-calibration.json'
        calibration = json.loads(path.read_text())
        custom = DEFAULT_S5M2_ANCHORS.copy()
        custom[9] = (535/256, 414/256)
        cases = [((588/256, 353/256), None), ((350/256, 662/256), None),
                 ((543/256, 390/256), pack_anchors(custom))]
        samples = []
        expected = []
        for wb, anchors in cases:
            for t in (-100, -35, 0, 39, 100):
                for d in (-100, -35, 0, 39, 100):
                    ev = -0.7 if t or d else 0
                    samples.append([ev, t, d, dict(asShotWb=wb, wbAnchors=anchors)])
                    expected.append(adjustment_gains(ev, t, d, as_shot_wb=wb, wb_info=anchors))
            samples.append([0.4, 39, -35, dict(asShotWb=wb, wbAnchors=anchors, wbKelvin=2000, wbDbb=0.05)])
            expected.append(adjustment_gains(0.4, 39, -35, as_shot_wb=wb, wb_info=anchors,
                                             wb_kelvin=2000, wb_dbb=0.05))
        script = """
            import fs from 'node:fs';
            import * as wb from './web/wb_model.js';
            const args = JSON.parse(fs.readFileSync(0, 'utf8'));
            const calc = wb.s5m2WbCalc();
            const extreme = calc.evaluate(args[0][3].asShotWb, {wbTemp: -100, wbTint: 100});
            const gains = args.map(values => {
                const {brightness, wbR, wbB} = wb.adjustmentGains(...values);
                return [brightness, wbR, wbB];
            });
            console.log(JSON.stringify({
                blackbody_table: wb.BLACKBODY_TABLE, mired_step: wb.MIRED_STEP,
                srgb_primaries: wb.SRGB_PRIMARIES, srgb_white_point: wb.SRGB_WHITE_POINT,
                s5m2_matrix: wb.S5M2_MATRIX, s5m2_anchor_targets: wb.S5M2_ANCHOR_TARGETS,
                s5m2_default_anchors: wb.S5M2_DEFAULT_ANCHOR_LEVELS,
                gains, clamped: [extreme.targetKelvin, extreme.targetDbb, ...calc.dbbMinMax(2000)],
                sameCalc: wb.s5m2WbCalc(args.at(-1)[3].wbAnchors) ===
                    wb.s5m2WbCalc([...args.at(-1)[3].wbAnchors]),
            }));
        """
        run = subprocess.run(['node', '--input-type=module', '-e', script], cwd=HOME,
                             input=json.dumps(samples), capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stderr)
        result = json.loads(run.stdout)
        for key in calibration.keys() - {'source', 'scope'}:
            self.assertEqual(result[key], calibration[key], key)
        np.testing.assert_allclose(result['gains'], expected, atol=1e-6, rtol=0)
        dmin, dmax = s5m2_wb_calc().dbb_min_max(2000)
        self.assertEqual(result['clamped'], [2000, dmax, dmin, dmax])
        self.assertIs(result['sameCalc'], True)


if __name__ == '__main__':
    unittest.main()
