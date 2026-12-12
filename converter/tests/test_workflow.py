"""Exercise real orchestration, publication, model registration and pixel parity."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
import shutil
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image

import raw_converter as rc
from lumix_raw_contract import LensCalibrationData, LumixRawFrame, LumixRawMetadata, PhotoExifSummary, SensorCrop
from raw_developer import Developer, LUTLayer, RenderOptions, backend, default_model_registry
from raw_developer.cameras.s5m2 import S5M2CameraProfile
from raw_converter.targets.s5m2 import S5M2Rw2Writer
from workflow import JPEG_STAGES, PhotoWorkflow
from test_raw_converter import GainMapper, MockSony
from test_studio_backend import make_cube


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.source = self.root/'photo.NEF'
        self.source.write_bytes(b'original')
        self.flow = PhotoWorkflow()

    def test_validate_before_reading_or_converting(self):
        with patch.object(rc,'convert_to_frame') as frame, patch.object(rc,'convert_to_rw2') as rw2, \
             patch('raw_developer.rw2_reader.read_rw2_frame') as read:
            for source in (self.source,self.source.with_suffix('.rw2')):
                for mode in ('jpg_only','rw2_only','rw2_and_jpg'):
                    for kw in (dict(profile='missing'),dict(target_model='missing'),dict(collision='overwrite')):
                        with self.subTest(mode=mode,kw=kw), self.assertRaises(ValueError):
                            self.flow.process_file(source,self.root,output_mode=mode,**kw)
            for options in (RenderOptions(photo_style='bad'),RenderOptions(luts=(LUTLayer(self.root,float('nan')),)),
                            RenderOptions(luts=(LUTLayer(self.root),)*3)):
                with self.assertRaises(ValueError):
                    self.flow.process_file(self.source,self.root,options)
            for source, directory, mode in [(self.source,self.root,'jpeg'), (self.source,self.root/'missing','jpg_only'),
                                            (self.source.with_suffix('.txt'),self.root,'rw2_only')]:
                with self.assertRaises(ValueError):
                    self.flow.process_file(source,directory,output_mode=mode)
            (self.root/'photo.jpg').touch()
            for mode in ('jpg_only','rw2_and_jpg'):
                with self.assertRaises(FileExistsError):
                    self.flow.process_file(self.source,self.root,output_mode=mode)
            for mock in (frame,rw2,read):
                mock.assert_not_called()

    def test_rw2_modes_and_neutral_lens_policy(self):
        rw2 = self.root/'projected.RW2'
        rw2.touch()
        options = RenderOptions(photo_style='natural')
        with patch.object(rc,'convert_to_rw2',return_value=(rw2,dict(warnings=['test']))) as convert, \
             patch.object(Developer,'develop_rw2',return_value={'output':'result.jpg'}) as develop:
            for mode in ('rw2_only','rw2_and_jpg'):
                result = self.flow.process_file(self.source,self.root,options,profile='daylight',output_mode=mode)
                self.assertEqual(convert.call_args.args[2], rc.ConversionOptions(mode='daylight',lens_policy='neutral'))
                self.assertEqual(result['warnings'], ['test'])
                self.assertEqual(result['rw2_output'],str(rw2))
                self.assertEqual(result['nef_source'],str(self.source))
                if mode == 'rw2_only':
                    develop.assert_not_called()
                    self.assertIsNone(result['jpg_output'])
                else:
                    self.assertEqual(develop.call_args.args,(rw2,self.root/'photo.jpg',replace(options,lens_correction=False)))
            self.assertTrue(options.lens_correction)
            develop.reset_mock()
            self.assertTrue(self.flow.process_file(rw2,self.root,output_mode='rw2_only')['skipped'])
            develop.assert_not_called()
            for mode in ('jpg_only','rw2_and_jpg'):
                result = self.flow.process_file(rw2,self.root,options,output_mode=mode)
                self.assertEqual(develop.call_args.args[2],options)
                self.assertEqual(result['rw2_output'],str(rw2) if mode=='rw2_and_jpg' else None)

    def test_collision_race_and_gpu_failure_cleanup(self):
        exif = PhotoExifSummary('test',None,800,None,None,None,None,None,6,'nef')
        meta = LumixRawMetadata('DC-S5M2',4,4,'RGGB',512,(16383,)*3,SensorCrop(0,0,4,4),800,1,
                                (512,320,448),(256,)*3,None,360,6,LensCalibrationData(correction_allowed=False,
                                policy_reason='converted-neutral'),exif,self.source,rc.sha(self.source))
        frame = LumixRawFrame(meta,np.full((4,4),1000,np.uint16),('test',),{'source_camera':'nikon_zf'})
        def convert(source, options, **kw):
            self.assertEqual(kw['region'],'full_shell')
            self.assertEqual(options.lens_policy,'neutral')
            kw['status']('完成')
            return frame
        roots = []
        def metal(argv, **kw):
            root = Path(argv[2])
            roots.append(root)
            np.testing.assert_array_equal(np.fromfile(root/'input','<u2'),np.full(16,488))
            self.assertEqual(argv[-1],'--prune-intermediates')
            (root/'lut_out').write_bytes(bytes(4*4*3))
            return SimpleNamespace(returncode=0,stdout='')
        export = backend.export_jpeg
        def publish(pixels, path, **kw):
            if path.stem == 'photo':
                path.write_bytes(b'concurrent')
            return export(pixels,path,**kw)
        stages = []
        with patch.object(rc,'convert_to_frame',side_effect=convert) as mapper, \
             patch.object(rc,'convert_to_rw2',side_effect=AssertionError), \
             patch.object(Developer,'_runner',return_value='test-runner'), \
             patch.object(backend.subprocess,'run',side_effect=metal) as runner, \
             patch.object(backend,'export_jpeg',side_effect=publish):
            result = self.flow.process_file(self.source,self.root,output_mode='jpg_only',collision='rename',progress=stages.append)
            self.assertNotIn('完成',stages)
            self.assertEqual(Path(result['jpg_output']).name,'photo_2.jpg')
            self.assertEqual(result['lens_policy'],'converted-neutral')
            self.assertEqual(result['warnings'],['test'])
            self.assertIsNone(result['rw2_output'])
            mapper.assert_called_once()
            runner.assert_called_once()
            def fail(argv, **kw):
                roots.append(Path(argv[2]))
                return SimpleNamespace(returncode=1,stderr='GPU failure')
            runner.side_effect = fail
            with self.assertRaisesRegex(RuntimeError,'GPU failure'):
                self.flow.process_file(self.source,self.root,output_mode='jpg_only',collision='rename')
        self.assertFalse(any(root.exists() for root in roots))
        self.assertEqual((self.root/'photo.jpg').read_bytes(),b'concurrent')
        self.assertEqual({p.name for p in self.root.iterdir()},{'photo.NEF','photo.jpg','photo_2.jpg'})

    def test_second_brand_and_single_shell_target(self):
        class S9(S5M2CameraProfile):
            model_id = 'DC-S9-MOCK'
            display_name = 'Mock S9'
        cameras = default_model_registry()
        cameras.register(S9())
        reg = rc.default_registry()
        templates = self.root/'templates'
        templates.mkdir()
        for part in ('prefix', 'exif'):
            source_shell = rc.HOME/'assets/targets/DC-S5M2/templates'/f'daylight_800.{part}.z'
            shutil.copyfile(source_shell, templates/f'studio.{part}.z')
        provider = rc.SingleShellTemplateProvider(templates)
        self.assertEqual(provider.available_template_ids(), ('studio',))
        self.assertEqual(provider.select_template_id(rc.TemplateContext(12800, 0, 1., 'missing')), 'studio')
        writer, mapper, source = S5M2Rw2Writer(template_provider=provider), GainMapper(), MockSony()
        writer.spec = replace(writer.spec,model_id=S9.model_id,short_name='S9',display_name=S9.display_name,
                              coded_size=(32,32), active_max_size=(24,24))
        reg.register_source(source)
        reg.register_mapper(mapper)
        reg.register_target(writer)
        reg.register_pair(replace(reg.list_pairs()[0], pair_id='mock',source_id=source.source_id,
                                  target_model_id=S9.model_id,strategy_id=mapper.strategy_id))
        flow = PhotoWorkflow(converter_registry=reg,developer_registry=cameras)
        path = self.root/'tiny.ARW'
        path.touch()
        caps = flow.capabilities()
        self.assertEqual(flow.classify_path(path),'convertible')
        self.assertIn('.arw',caps['supported_extensions'])
        pairs = {(p['source_id'], p['target_model_id']): p for p in caps['conversion_pairs']}
        mock_pair = pairs[source.source_id, S9.model_id]
        self.assertEqual(mock_pair['pair_id'], 'mock')
        self.assertEqual(mock_pair['tier'], 'direct_pair')
        self.assertEqual(mock_pair['modes'], [dict(id='double', label='Double gain')])
        self.assertEqual(pairs['nikon_zf', S9.model_id]['tier'], 'sensor_family_pair')
        self.assertEqual(pairs[source.source_id, 'DC-S5M2']['tier'], 'sensor_family_pair')
        self.assertEqual(pairs[source.source_id, 'DC-S5M2']['modes'], mock_pair['modes'])
        self.assertTrue(caps['developer_models'][S9.model_id]['available'])
        with patch('rawpy.imread',side_effect=AssertionError):
            self.assertEqual(flow.inspect_photo_meta(path,target_model=S9.model_id)['source_camera'],source.source_id)
        raw = SimpleNamespace(raw_image_visible=np.arange(256,dtype=np.uint16).reshape(16,16),sizes=None)
        with patch('rawpy.imread',return_value=nullcontext(raw)):
            kw = dict(target_model=S9.model_id,profile='double')
            meta, data = flow.preview_base(path,**kw)
            self.assertEqual((meta['source_kind'],meta['source_camera'],meta['camera_model']),('arw',source.source_id,S9.model_id))
            self.assertIs(flow.preview_base(path,**kw)[1],data)
            exported = flow.process_file(path,self.root,output_mode='jpg_only',**kw)
        self.assertEqual(exported['camera_model'],S9.model_id)
        self.assertFalse(exported['lens_correction_enabled'])
        self.assertEqual(exported['conversion']['pair_id'],'mock')
        self.assertEqual(exported['conversion']['template_id'], 'studio')
        with Image.open(exported['output']) as image:
            self.assertEqual(image.size,(16,16))

    def test_unpaired_source_uses_pcs_for_preview_and_jpeg(self):
        class PcsSony(MockSony):
            def read_raw_info(self, raw):
                return replace(super().read_raw_info(raw), camera_whitebalance=[2., 1., 1.25, 1.],
                               xyz_to_cam=rc.extract_libraw_xyz_to_cam(raw))

        reg = rc.default_registry()
        source = PcsSony()
        reg.register_source(source)
        writer = reg.get_target('DC-S5M2')
        writer.spec = replace(writer.spec, coded_size=(32, 32), active_max_size=(24, 24))
        flow = PhotoWorkflow(converter_registry=reg)
        path = self.root/'unpaired.ARW'
        path.write_bytes(b'mock Sony RAW')
        self.assertFalse(any(p.source_id == source.source_id for p in reg.list_explicit_pairs()))
        pair = next(p for p in flow.capabilities()['conversion_pairs'] if p['source_id'] == source.source_id)
        self.assertEqual((pair['target_model_id'], pair['strategy_id'], pair['tier']), ('DC-S5M2', 'pcs_matrix', 'pcs'))
        self.assertEqual([m['id'] for m in pair['modes']], ['auto', 'daylight', 'lowlight'])

        mosaic = np.arange(256, dtype=np.uint16).reshape(16, 16) + 300
        raw = SimpleNamespace(raw_image_visible=mosaic, sizes=None, rgb_xyz_matrix=writer.spec.xyz_to_cam)
        with patch('rawpy.imread', return_value=nullcontext(raw)):
            meta, texture = flow.preview_base(path)
            exported = flow.process_file(path, self.root, output_mode='jpg_only')
        self.assertEqual((meta['source_camera'], meta['camera_model']), (source.source_id, 'DC-S5M2'))
        self.assertEqual((meta['width'], meta['height']), (16, 16))
        self.assertEqual(len(texture), 16*16*4*2)
        self.assertIsNone(exported['rw2_output'])
        audit = exported['conversion']
        self.assertEqual((audit['pair_id'], audit['pair_tier'], audit['strategy']),
                         (pair['pair_id'], 'pcs', 'pcs_matrix'))
        self.assertEqual(audit['calibration_tier'], 'pcs_libraw_fallback')
        self.assertEqual(audit['target_wb_levels'], [512, 256, 320])
        self.assertTrue(any('通用 PCS (XYZ)' in warning for warning in exported['warnings']))
        self.assertEqual({p.suffix.lower() for p in self.root.iterdir()}, {'.nef', '.arw', '.jpg'})
        with Image.open(exported['jpg_output']) as image:
            self.assertEqual(image.size, (16, 16))


SAMPLES = rc.HOME.parent/'Samples'


@unittest.skipUnless(SAMPLES.is_dir(),'Samples/ unavailable')
class GoldenParityTests(unittest.TestCase):
    def test_shared_decode_and_full_resolution_preview(self):
        flow = PhotoWorkflow()
        path = SAMPLES/'nef/daylight/iso800.nef'
        recipe = dict(source_camera='nikon_zf', target_model='DC-S5M2', profile='auto')
        with patch.object(rc, 'convert_to_frame', wraps=rc.convert_to_frame) as convert, ThreadPoolExecutor(2) as pool:
            results = list(pool.map(lambda size: flow.preview_base(path, size=size, **recipe), ('full', 'thumb')))
            self.assertEqual([meta['width'] for meta, _ in results], [1536, 340])
            convert.assert_called_once()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            lut = make_cube(root/'swap.cube')
            opts = RenderOptions(photo_style='natural', exposure_ev=-.4, wb_temp=-10, wb_tint=15,
                                 luts=(LUTLayer(lut, .37),))
            def tile(finished, rect):
                return flow.refine_preview(path, recipe, opts, rect, 257, finished, lambda: False)
            with self.assertRaisesRegex(ValueError, 'outside'):
                tile(False, [5999, 3999, 2, 2])
            rect = [79, 113, 257, 191]
            meta, data = tile(False, rect)
            self.assertEqual((meta['format'], len(data)), ('rgba16f', 257*191*8))
            meta, detail = tile(True, rect)
            self.assertEqual(meta, dict(format='rgb8', width=257, height=191))
            publish = backend.export_jpeg
            def check(rgb, *args, **kw):
                self.assertEqual(detail, rgb[113:304, 79:336].tobytes())
                self.assertEqual(sha256(rgb.astype('<u2')).hexdigest(),
                                 '9788f52a9aa543b32fea6f3de64912898299b02af0437c18760743e2cc0dacc5')
                return publish(rgb, *args, **kw)
            route = flow._route(path, **recipe)
            frame = flow._frame(route)
            with patch.object(backend, '_run_jobs', side_effect=AssertionError), \
                 patch.object(backend, 'export_jpeg', side_effect=check) as export:
                crop = np.frombuffer(detail, np.uint8).reshape(191, 257, 3)[:, 1:]
                self.assertEqual(tile(True, [80, 113, 256, 191])[1], crop.tobytes())
                flow.process_file(path, root, replace(opts, jpeg_quality=91), output_mode='jpg_only', **recipe)
                export.assert_called_once()
                changed = replace(opts, exposure_ev=.5)
                self.assertEqual(set(flow.preview.reusable_pixels(route, frame, changed)), {'linear'})
                lut.write_text(lut.read_text() + '\n')
                self.assertEqual(set(flow.preview.reusable_pixels(route, frame, opts)), {'linear'})

    def test_full_preview_and_metal_lut_goldens(self):
        flow = PhotoWorkflow()
        cases = (
            ('nef', 'c87ddce9c546c5be88745830c0ac4dad6c2239c2dd0e31490ffab65e63dde162',
             '9788f52a9aa543b32fea6f3de64912898299b02af0437c18760743e2cc0dacc5',
             'bfac235184fc2b09d5827e01316bd6651bb0ca6006202d7221d126094550b0f1'),
            ('rw2', '9d6ed92ea196ca48aaee0a24ecec643a6c8ac9e6572011e7fd61948bef88a66b',
             '0e5fa7ae04e5c83e6ec53a84f06ffefc680df3d43e7353344ca2ccaf42ff4436',
             'eefbc859b006ccabcdcdf839f125565fbdbec14252ed432cac0b40059e2b7e71'))
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            opts = RenderOptions(photo_style='natural',exposure_ev=-.4,wb_temp=-10,wb_tint=15,
                                 luts=(LUTLayer(make_cube(root/'swap.cube'),.37),))
            publish = backend.export_jpeg
            for ext, texture_hash, metal_hash, jpg_hash in cases:
                path = SAMPLES/ext/'daylight'/('iso800.'+ext)
                self.assertEqual(sha256(flow.preview_base(path)[1]).hexdigest(),texture_hash)
                def check_pixels(rgb, *args, **kwargs):
                    self.assertEqual(sha256(rgb.astype('<u2')).hexdigest(),metal_hash)
                    return publish(rgb,*args,**kwargs)
                for mode in (('jpg_only','rw2_and_jpg') if ext=='nef' else ('jpg_only',)):
                    with self.subTest(ext=ext,mode=mode), patch.object(backend,'export_jpeg',side_effect=check_pixels):
                        directory = root/(ext+mode)
                        directory.mkdir()
                        stages = []
                        result = flow.process_file(path,directory,opts,output_mode=mode,progress=stages.append)
                        with Image.open(result['jpg_output']) as image:
                            self.assertEqual(sha256(image.tobytes()).hexdigest(),jpg_hash)
                        fractions = [JPEG_STAGES[s] for s in stages]
                        self.assertEqual(fractions,sorted(fractions))
                        if mode=='jpg_only':
                            self.assertEqual(list(directory.iterdir()),[Path(result['jpg_output'])])
