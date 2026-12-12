"""Exercise Windows platform boundaries without a local Windows desktop."""
import sys
import tempfile
from pathlib import Path
import unittest
from unittest.mock import MagicMock, patch
from urllib.request import urlopen

import platform_support
from studio_app import _native_window
from studio_server import StudioServer, StudioSession
from studio_store import StudioStore


class WindowsStudioTests(unittest.TestCase):
    def test_webview2_bridge_and_initial_drop(self):
        import webview
        window = MagicMock()
        loaded_event = window.events.loaded
        session = MagicMock()
        payload = {'photos': {'added': []}}
        with patch.object(sys, 'platform', 'win32'), \
             patch('webview.guilib.initialize') as initialize, \
             patch.object(webview, 'create_window', return_value=window), \
             patch.object(webview, 'start') as start:
            initialize.return_value.renderer = 'edgechromium'
            _native_window('http://127.0.0.1/', session, False, payload)
            start.assert_called_once_with(gui='edgechromium', debug=False)
            loaded = loaded_event.__iadd__.call_args.args[0]
            loaded()
            self.assertIn('__studioNativeDrop', window.evaluate_js.call_args.args[0])
            self.assertEqual(payload, {})
            initialize.return_value.renderer = 'mshtml'
            with self.assertRaisesRegex(RuntimeError, 'WebView2'):
                _native_window('http://127.0.0.1/', session, False, {})

    def test_exiftool_unicode_arguments(self):
        command = [str(Path.cwd() / '中文 路径/perl.exe'), '-Ilib', 'exiftool.pl',
                   '-config', '', '-charset', 'filename=UTF8', '-j', '-n']
        inputs = [r'D:\照片\夏 天.NEF', r'D:\照片\夕暮れ.NEF']
        with patch.object(sys, 'platform', 'win32'), \
             patch.object(platform_support.subprocess, 'CREATE_NO_WINDOW', 0x08000000, create=True), \
             patch.object(platform_support.subprocess, 'run') as run:
            platform_support.run_tool(command + inputs, capture_output=True)
        self.assertEqual(run.call_args.args[0], command + ['-@', '-'])
        self.assertEqual(run.call_args.kwargs['cwd'], Path(command[0]).parent)
        self.assertEqual(run.call_args.kwargs['input'], '\n'.join(inputs) + '\n')
        self.assertEqual(run.call_args.kwargs['encoding'], 'utf-8')

    def test_windows_shortcuts_and_explorer_selection(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        session = StudioSession(StudioStore(root))
        server = StudioServer(session)
        self.addCleanup(server.stop)
        url = server.start()
        photo = root / '照片 1.NEF'
        photo.touch()
        session.queue.append({'path': str(photo)})
        with patch('studio_server.sys') as platform, patch('studio_server.run_tool') as run:
            platform.platform = 'win32'
            with urlopen(url, timeout=5) as response:
                html = response.read().decode()
            self.assertIn('Ctrl + O', html)
            self.assertIn('M / Alt', html)
            self.assertNotIn('Metal', html)
            session.reveal(str(photo), select=True)
            run.assert_called_once_with(['explorer.exe', '/select,', str(photo)])
