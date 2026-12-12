"""Launch the loopback Studio workspace in WKWebView, WebView2 or a development browser."""
import argparse
import json
from pathlib import Path
import signal
import sys
import threading
import webbrowser

from studio_server import StudioServer, StudioSession, resolve_bundle
from studio_store import StudioStore
from workflow import PhotoWorkflow


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description='Lumet Studio')
    parser.add_argument('paths', nargs='*')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--browser', action='store_true')
    mode.add_argument('--no-open', action='store_true')
    parser.add_argument('--port', type=int, default=0)
    parser.add_argument('--store-dir', type=Path)
    parser.add_argument('--debug', action='store_true')
    return parser.parse_args(argv)


class StudioNativeAPI:
    def __init__(self, window=None, *, extensions=None):
        self._extensions = extensions or PhotoWorkflow().supported_extensions()
        self._window = window

    def _pick(self, *, folder=False, multiple=False, types=()):
        from webview import FileDialog
        paths = self._window.create_file_dialog(FileDialog.FOLDER if folder else FileDialog.OPEN,
                                                allow_multiple=multiple, file_types=types)
        return list(paths or ())

    def pick_photo_files(self):
        patterns = ';'.join('*' + ext for ext in self._extensions)
        return self._pick(multiple=True, types=(f'RAW ({patterns})',))

    def pick_photo_folder(self):
        return self._pick(folder=True)

    def pick_lut_files(self):
        return self._pick(multiple=True, types=('Cube LUT (*.cube)',))

    def pick_lut_folder(self):
        return self._pick(folder=True)

    def pick_output_dir(self):
        return self._pick(folder=True)

    def pick_lumix_bundle(self):
        return [resolve_bundle(p) for p in self._pick(types=('Application (*.app)',))]


def _drop_paths(paths, lut_zone):
    photos, luts = [], []
    for value in paths:
        path = Path(value)
        if path.suffix.lower() == '.cube' or (lut_zone and path.is_dir()):
            luts.append(str(path))
        else:
            photos.append(str(path))
    return photos, luts


def route_drop(session, paths, lut_zone=False):
    photos, luts = _drop_paths(paths, lut_zone)
    payload = {}
    if luts:
        payload['luts'] = session.store.import_luts(luts)
    if photos:
        payload['photos'] = session.import_paths(photos)
    return payload


def dropped_paths(event):
    return [f['pywebviewFullPath'] for f in event.get('dataTransfer', {}).get('files', [])
            if f.get('pywebviewFullPath')]


def native_drop_payload(window, event):
    paths = dropped_paths(event)
    if not paths:
        raise ValueError('未能读取拖入文件的路径，请使用导入按钮。')
    x, y = float(event.get('clientX', 0)), float(event.get('clientY', 0))
    target = window.evaluate_js(f'window.__studioDropTarget?.({x}, {y}) || {{}}')
    photos, luts = _drop_paths(paths, target.get('zone'))
    return {'target': target, 'paths': {'photo_files': photos, 'lut_files': luts}}


def _shortcut_command(key, flags, *, cmd_flag, shift_flag, modifier_mask):
    key = (key or '').lower()
    masked = flags & modifier_mask
    if masked == cmd_flag:
        if key == 'a':
            return 'a', False, 'selectAll'
        if key == 'z':
            return 'z', False, 'undo'
    if key == 'z' and masked == (cmd_flag | shift_flag):
        return 'z', True, 'redo'
    return None


def _install_edit_shortcuts(window):
    # Cocoa consumes Command-A in its Edit menu and Command-Z in WebKitHost.
    # Let the focused DOM control handle the shortcut before native text editing.
    from AppKit import (NSEvent, NSEventMaskKeyDown, NSEventModifierFlagCommand,
                        NSEventModifierFlagControl, NSEventModifierFlagOption, NSEventModifierFlagShift)

    modifiers = (NSEventModifierFlagCommand | NSEventModifierFlagControl |
                 NSEventModifierFlagOption | NSEventModifierFlagShift)

    def handle(event):
        if event.window() != window.native:
            return event
        shortcut = _shortcut_command(event.charactersIgnoringModifiers(), event.modifierFlags(),
                                     cmd_flag=NSEventModifierFlagCommand, shift_flag=NSEventModifierFlagShift,
                                     modifier_mask=modifiers)
        if shortcut is None:
            return event
        view = window.native.contentView()
        if not hasattr(view, 'evaluateJavaScript_completionHandler_'):
            return event
        key, shifted, command = shortcut
        script = f"""
            if ((document.activeElement || document.body).dispatchEvent(new KeyboardEvent('keydown', {{
                key:'{key}', metaKey:true, shiftKey:{str(shifted).lower()}, bubbles:true, cancelable:true,
                repeat:{'true' if event.isARepeat() else 'false'}
            }}))) document.execCommand('{command}');
        """
        view.evaluateJavaScript_completionHandler_(script, None)
        return None

    return NSEvent.addLocalMonitorForEventsMatchingMask_handler_(NSEventMaskKeyDown, handle)


def _native_window(url, session, debug, initial, *, on_loaded=None):
    import webview
    from webview.dom import DOMEventHandler
    windows = sys.platform == 'win32'
    if windows:
        from webview.guilib import initialize
        if initialize('edgechromium').renderer != 'edgechromium':
            raise RuntimeError('请安装 Microsoft Edge WebView2 运行时（x64），然后重新打开 Lumet。')
    else:
        from PyObjCTools import AppHelper
        from AppKit import NSEvent

    bridge = StudioNativeAPI(extensions=session.workflow.supported_extensions())
    window = webview.create_window('Lumet Studio', url, js_api=bridge, width=1400, height=900,
                                   min_size=(926, 620), background_color='#0e0f10')
    bridge._window = window

    def deliver(payload):
        window.evaluate_js(f"""
            (payload => {{
                if (window.__studioNativeDrop) window.__studioNativeDrop(payload);
                else (window.__studioPendingDrops ??= []).push(payload);
            }})({json.dumps(payload, ensure_ascii=True)})
        """)

    def on_drop(event):
        try:
            deliver(native_drop_payload(window, event))
        except Exception as exc:
            deliver({'error': str(exc)})

    monitor = []

    def install_shortcuts():
        if not monitor:
            monitor.append(_install_edit_shortcuts(window))

    def loaded():
        if not windows:
            AppHelper.callAfter(install_shortcuts)
        window.dom.document.events.drop += DOMEventHandler(on_drop, prevent_default=True)
        if initial:
            deliver(initial)
            initial.clear()
        if on_loaded is not None:
            on_loaded(window)

    def closing():
        with session.lock:
            if not session.export_state['running']:
                return True
            session.stop_export()
            worker = session.worker
        if not close_pending.is_set():
            close_pending.set()

            def after_photo():
                try:
                    deliver({'notice': '正在完成当前照片后安全退出…'})
                finally:
                    worker.join()
                    window.destroy()

            threading.Thread(target=after_photo, name='studio-safe-close', daemon=True).start()
        return False

    close_pending = threading.Event()
    window.events.loaded += loaded
    window.events.closing += closing
    try:
        webview.start(gui='edgechromium' if windows else 'cocoa', debug=debug)
    finally:
        for entry in monitor:
            NSEvent.removeMonitor_(entry)


def main(argv=None):
    args = parse_args(argv)
    session = StudioSession(StudioStore(args.store_dir))
    server = StudioServer(session, port=args.port)
    try:
        initial = route_drop(session, args.paths)
        url = server.start()
        if args.no_open or args.browser:
            done = threading.Event()
            old = {sig: signal.signal(sig, lambda *_: done.set()) for sig in (signal.SIGTERM, signal.SIGINT)}
            try:
                print(json.dumps(dict(url=url, token=server.token, port=server.port)), flush=True)
                if args.browser:
                    webbrowser.open(url)
                done.wait()
            finally:
                for sig, handler in old.items():
                    signal.signal(sig, handler)
        else:
            _native_window(url, session, args.debug, initial)
    finally:
        server.stop()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
