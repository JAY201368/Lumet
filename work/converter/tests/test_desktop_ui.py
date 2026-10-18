"""Interaction contracts for the photo strip, dials and batch timer."""
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
import os
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PIL import Image
import rawpy
from filmstrip import load_thumbnail


class PreviewTests(unittest.TestCase):
    def raw(self, image, flip=0, crop=(0, 0, 400, 200)):
        data = BytesIO()
        image.save(data, format='JPEG')
        raw = MagicMock()
        raw.__enter__.return_value = raw
        left, top, width, height = crop
        raw.sizes = SimpleNamespace(width=400, height=200, left_margin=0, top_margin=0,
            crop_left_margin=left, crop_top_margin=top, crop_width=width, crop_height=height, flip=flip)
        raw.extract_thumb.return_value = SimpleNamespace(format=rawpy.ThumbFormat.JPEG, data=data.getvalue())
        return raw

    def test_preview_applies_camera_crop_and_orientation(self):
        image = Image.new('RGB', (400, 200), 'red')
        raw = self.raw(image, crop=(100, 0, 200, 200))
        with patch('filmstrip.rawpy.imread', return_value=raw):
            self.assertEqual(load_thumbnail('source.NEF').size, (128, 128))
        raw = self.raw(image, flip=6)
        with patch('filmstrip.rawpy.imread', return_value=raw):
            self.assertEqual(load_thumbnail('portrait.NEF').size, (64, 128))
        raw.postprocess.assert_not_called()


@unittest.skipUnless(sys.platform in ('darwin', 'win32') or os.environ.get('DISPLAY'), 'Desktop Tk session required')
class DesktopTests(unittest.TestCase):
    def setUp(self):
        from app import Application, create_root
        self.root = create_root()
        self.root.withdraw()
        self.preview_patch = patch('app.load_thumbnail', return_value=Image.new('RGB', (60, 40), 'red'))
        self.preview_patch.start()
        self.app = Application(self.root)
        self.temp = tempfile.TemporaryDirectory(prefix='NEF 拖放 ')
        self.addCleanup(self.temp.cleanup)
        self.addCleanup(self.preview_patch.stop)
        self.addCleanup(self.app.close)
        self.paths = []
        for i in range(8):
            path = Path(self.temp.name)/f'照片 {i}.NEF'
            path.write_bytes(b'fixture')
            self.paths.append(path.resolve())

    def pump(self, condition, seconds=3):
        deadline = time.monotonic()+seconds
        while not condition() and time.monotonic()<deadline:
            self.root.update()
            time.sleep(.01)
        self.assertTrue(condition())

    def test_native_drop_parses_tcl_paths_and_rejects_while_locked(self):
        from tkinterdnd2 import COPY, REFUSE_DROP
        event = SimpleNamespace(data=self.root.tk.call('list', *[str(p) for p in self.paths]))
        self.assertEqual(self.app.film._drop(event), COPY)
        self.assertEqual(self.app.files, self.paths)
        self.app.film._drop(event)
        self.assertEqual(len(self.app.files), 8)
        self.app.lock(True)
        self.assertEqual(self.app.film._drop(event), REFUSE_DROP)
        self.app.lock(False)
        bad = Path(self.temp.name)/'ignore.jpg'
        bad.write_bytes(b'fixture')
        self.assertEqual(self.app.film._drop(SimpleNamespace(data=self.root.tk.call('list', str(bad)))), REFUSE_DROP)

    def test_import_key_drawer_and_inert_film_background(self):
        self.root.deiconify()
        self.root.update()
        self.assertEqual(self.app.import_button.winfo_width(),self.app.clear_button.winfo_width())
        self.assertEqual(self.app.import_button.winfo_height(),self.app.clear_button.winfo_height())
        with patch.object(self.app,'import_photos') as importer:
            self.app.film._select(SimpleNamespace(x=20,y=10,state=0))
            importer.assert_not_called()
        self.app.import_button.command()
        self.root.update()
        self.assertEqual(self.app.import_menu.winfo_manager(),'place')
        with patch('app.filedialog.askopenfilenames',return_value=(str(self.paths[0]),)) as picker:
            self.app.import_options[0].command()
            picker.assert_called_once()
        self.assertEqual(self.app.files,self.paths[:1])
        self.assertFalse(self.app.import_menu.winfo_manager())
        self.app.import_photos()
        with patch('app.filedialog.askdirectory',return_value=self.temp.name) as picker:
            self.app.import_options[1].command()
            picker.assert_called_once()
        self.assertEqual(len(self.app.files),8)
        self.app.import_photos()
        self.app._dismiss_import_menu(SimpleNamespace(widget=self.app.output_button))
        self.assertFalse(self.app.import_menu.winfo_manager())
        self.app.lock(True)
        self.app.import_photos()
        self.assertFalse(self.app.import_menu.winfo_manager())
        self.app.lock(False)

    def test_drawer_dismisses_before_outside_handlers_stop_propagation(self):
        self.root.deiconify()
        self.root.update()
        self.app.import_button.event_generate('<ButtonPress-1>',x=20,y=12)
        self.app.import_button.event_generate('<ButtonRelease-1>',x=20,y=12)
        self.root.update()
        self.assertEqual(self.app.import_menu.winfo_manager(),'place')
        self.app.film.bind('<ButtonPress-1>',lambda event:'break',add='+')
        self.app.film.event_generate('<ButtonPress-1>',x=20,y=10)
        self.root.update()
        self.assertFalse(self.app.import_menu.winfo_manager())
        self.app.import_photos()
        self.app.import_options[0].event_generate('<ButtonPress-1>',x=20,y=15)
        self.root.update()
        self.assertEqual(self.app.import_menu.winfo_manager(),'place')
        self.app.import_options[0]._set(False)
        self.app.profile.event_generate('<ButtonPress-1>',x=200,y=55)
        self.app.profile.event_generate('<ButtonRelease-1>',x=200,y=55)
        self.root.update()
        self.assertFalse(self.app.import_menu.winfo_manager())
        self.assertEqual(self.app.profile.current(),0)
        self.app.import_photos()
        menu=self.app.import_menu
        self.assertIs(self.root.grab_current(),menu)
        menu.event_generate('<ButtonPress-1>',x=-40,y=120,
            rootx=menu.winfo_rootx()-40,rooty=menu.winfo_rooty()+120)
        self.root.update()
        self.assertFalse(menu.winfo_manager())
        self.assertIsNone(self.root.grab_current())

    def test_only_knob_body_accepts_pointer_changes_and_no_panel_focus_box(self):
        self.root.deiconify()
        self.root.update()
        dial=self.app.profile
        for x,y in [(200,16),(200,55),(400,105),(16,43)]:
            dial.event_generate('<ButtonPress-1>',x=x,y=y)
            dial.event_generate('<B1-Motion>',x=x+44,y=y)
            dial.event_generate('<ButtonRelease-1>',x=x,y=y)
            dial._wheel(SimpleNamespace(x=x,y=y,delta=120))
            self.assertEqual(dial.current(),0)
        dial.event_generate('<ButtonPress-1>',x=58,y=67)
        dial.event_generate('<ButtonRelease-1>',x=58,y=67)
        self.assertEqual(dial.current(),1)
        dial.event_generate('<ButtonPress-1>',x=58,y=67)
        dial.event_generate('<B1-Motion>',x=80,y=67)
        dial.event_generate('<ButtonRelease-1>',x=80,y=67)
        self.assertEqual(dial.current(),2)
        dial._wheel(SimpleNamespace(x=58,y=67,delta=120))
        self.assertEqual(dial.current(),0)
        dial._focus(True)
        self.assertTrue(dial.find_withtag('knob-focus'))
        for item in dial.find_all():
            if dial.type(item) in ('rectangle','oval'):
                self.assertFalse(dial.itemcget(item,'dash'))

    def test_right_click_removes_selection_only_and_backspace_removes_remaining(self):
        self.app.add(self.paths[:3])
        self.root.deiconify()
        self.root.update()
        film = self.app.film
        _, image_y, gate_height = film._geometry()
        event = SimpleNamespace(x=80, y=image_y+gate_height/2, state=0)
        film.selected = {str(self.paths[1])}
        film._remove_context(event)
        self.assertEqual(len(self.app.files), 3)  # Unselected frames are untouched.
        film.selected = {str(self.paths[0]), str(self.paths[1])}
        film._remove_context(event)
        self.assertEqual(self.app.files, self.paths[2:3])
        self.assertTrue(all(path.exists() for path in self.paths))
        film.selected = {str(self.paths[2])}
        film.focus_force()
        self.root.update()
        film.event_generate('<BackSpace>')
        self.root.update()
        self.assertEqual(self.app.files, [])

    def test_edge_lettering_and_photos_share_scroll_coordinates(self):
        self.app.add(self.paths)
        self.root.deiconify()
        self.pump(lambda: self.app.film.records[str(self.paths[0])]['photo'] is not None)
        film = self.app.film
        def item(tag, key):
            return next(i for i in film.find_withtag(tag) if key in film.gettags(i))
        key = str(self.paths[0])
        photo = item('photo', key)
        edge = item('edge-name', key)
        before_photo = film.coords(photo)[0]-film.canvasx(0)
        before_edge = film.coords(edge)[0]-film.canvasx(0)
        film.xview_scroll(2, 'units')
        self.root.update()
        after_photo = film.coords(item('photo', key))[0]-film.canvasx(0)
        after_edge = film.coords(item('edge-name', key))[0]-film.canvasx(0)
        self.assertLess(after_photo, before_photo)
        self.assertEqual(after_photo-before_photo, after_edge-before_edge)

    def test_console_removals_and_lcd_bindings(self):
        self.assertFalse(hasattr(self.app, 'stop_button'))
        self.assertFalse(hasattr(self.app, 'out_entry'))
        self.assertIs(self.app.count_display.variable, self.app.count)
        self.assertIs(self.app.output_display.variable, self.app.output)
        self.app.output.set('/tmp/新输出')
        self.assertEqual(self.app.output_display.itemcget(
            self.app.output_display.find_withtag('lcd-value')[0], 'text'), '/tmp/新输出')
        self.root.deiconify()
        self.root.geometry('980x800')
        self.root.update()
        self.assertTrue(self.app.start_button.winfo_ismapped())
        self.assertEqual(self.app.film_scroll.winfo_height(),12)
        self.assertEqual(self.app.output_button.winfo_width(),self.app.reveal_button.winfo_width())
        self.assertEqual(self.app.output_button.winfo_height(),self.app.reveal_button.winfo_height())
        self.assertEqual(self.app.start_button.winfo_height(), self.app.start_button.winfo_reqheight())
        bottom = self.app.start_button.winfo_rooty()+self.app.start_button.winfo_height()
        self.assertLessEqual(bottom, self.root.winfo_rooty()+self.root.winfo_height())

    def test_clear_removes_entire_queue_without_deleting_sources(self):
        self.app.add(self.paths)
        self.app.details[str(self.paths[0])] = 'previous result'
        self.app.film.selected = {str(self.paths[0])}
        self.app.lock(True)
        self.app.clear()
        self.assertEqual(self.app.files,self.paths)
        self.app.lock(False)
        self.app.clear_button.command()
        self.assertEqual(self.app.files,[])
        self.assertEqual(self.app.film.order,[])
        self.assertEqual(self.app.details,{})
        self.assertEqual(self.app.count.get(),'00 张照片')
        self.assertTrue(all(p.exists() for p in self.paths))
        self.app.add(self.paths[:1])
        self.assertEqual(self.app.files,self.paths[:1])

    def test_portrait_edge_text_aligns_to_visible_thumbnail(self):
        self.app.add(self.paths[:1])
        self.root.deiconify()
        self.root.update()
        film = self.app.film
        key = str(self.paths[0])
        record = film.records[key]
        record['image'] = Image.new('RGB', (80,160), 'red')
        record['draw_height'] = None
        film._paint()
        def tagged(tag):
            return film.find_withtag(tag)[0]
        center = film.coords(tagged('photo'))[0]
        half = record['photo'].width()/2
        self.assertEqual(film.coords(tagged('edge-number'))[0], center-half)
        self.assertEqual(film.coords(tagged('edge-name'))[0], center+half)
        self.assertEqual(film.itemcget(tagged('edge-name'),'anchor'),'e')

    def test_dial_selection_dispatch_and_terminal_progress(self):
        self.app.add(self.paths[:1])
        self.app.profile.step(2)
        self.assertEqual(self.app.profile.current(), 2)
        self.assertFalse(hasattr(self.app,'lens'))
        def converted(*args, status):
            status('编码 RW2')
            return Path('result.RW2'), {'warnings': []}
        with patch('app.convert', side_effect=converted) as convert:
            self.app.start()
            self.assertEqual(self.app.profile.control_state, 'disabled')
            self.app.profile.step(1)
            self.assertEqual(self.app.profile.current(), 2)
            self.pump(lambda: not self.app.running)
            self.pump(lambda: self.app.start_button.progress == 1)
            self.assertEqual(convert.call_args.args[2:], ('lowlight', 'neutral'))
        self.assertEqual(self.app.start_button.completed, 1)
        self.assertEqual(self.app.film.records[str(self.paths[0])]['state'], 'complete')
        self.assertNotIn('编码', self.app.status.get())

    def test_stop_after_current_preserves_unfinished_frames(self):
        self.app.add(self.paths[:2])
        gate = threading.Event()
        entered = threading.Event()
        def converted(*args, status):
            status('映射颜色与生成目标 RAW')
            entered.set()
            gate.wait(2)
            return Path('result.RW2'), {'warnings': []}
        with patch('app.convert', side_effect=converted) as convert:
            self.app.start()
            self.pump(entered.is_set)
            self.app.request_stop()
            gate.set()
            self.pump(lambda: not self.app.running)
            self.assertEqual(convert.call_count, 1)
            self.assertEqual(self.app.start_button.completed, 1)
            self.assertEqual(self.app.start_button.target, .5)
            self.assertEqual(self.app.start_button.result, '已停止')
            self.assertEqual(self.app.film.records[str(self.paths[1])]['state'], 'waiting')

    def test_removed_frame_discards_stale_preview_and_scrolls_new_frames(self):
        self.app.add(self.paths)
        key = str(self.paths[0])
        old_token = self.app.film.records[key]['token']
        self.app.film.selected = {key}
        self.app.remove()
        self.app.add([self.paths[0]])
        self.app.film.set_thumbnail(key, old_token, Image.new('RGB', (50, 50)))
        self.assertIsNone(self.app.film.records[key]['photo'])
        self.root.deiconify()
        self.root.update()
        self.app.film.xview_moveto(1)
        self.root.update()
        self.assertGreater(self.app.film.xview()[0], 0)
        self.assertTrue(any(self.app.film.itemcget(item, 'text') == '08'
                            for item in self.app.film.find_all() if self.app.film.type(item) == 'text'))

    def test_failed_conversion_unlocks_and_keeps_error_details(self):
        self.app.add(self.paths[:1])
        with patch('app.convert', side_effect=ValueError('fixture failure')):
            self.app.start()
            self.pump(lambda: not self.app.running)
        self.assertEqual(self.app.details[str(self.paths[0])], 'fixture failure')
        self.assertEqual(self.app.film.records[str(self.paths[0])]['state'], 'failed')
        self.assertEqual(self.app.profile.control_state, 'readonly')


if __name__ == '__main__':
    unittest.main()
