"""Windows GUI entry point, including error reporting without a console."""
import ctypes
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import traceback


def window_test(report):
    from studio_app import _native_window, StudioServer, StudioSession, StudioStore
    state = {'ready': False}

    def check(window):
        try:
            # Wait for the JS module, native bridge and first SSE bootstrap.
            for _ in range(100):
                if window.evaluate_js("""
                    Boolean(window.pywebview?.api?.pick_photo_files &&
                        window.__studioNativeDrop &&
                        document.getElementById('library-title')?.textContent.includes('(') &&
                        document.getElementById('stage-canvas')?.getContext('webgl2'))
                """):
                    state['ready'] = True
                    break
                time.sleep(.1)
        except Exception as exc:
            state['error'] = str(exc)
        finally:
            window.destroy()

    with tempfile.TemporaryDirectory() as directory:
        session = StudioSession(StudioStore(directory))
        server = StudioServer(session)
        try:
            _native_window(server.start(), session, False, {}, on_loaded=check)
        finally:
            server.stop()
    Path(report).write_text(json.dumps(state), encoding='utf-8')
    return 0 if state['ready'] else 1


def start():
    runtime = Path(__file__).resolve().parent
    # Extension modules (LibRaw, OpenCV) also use the bundled VC runtime.
    with os.add_dll_directory(str(runtime)):
        if sys.argv[1:2] == ['--window-test'] and len(sys.argv) == 3:
            return window_test(sys.argv[2])
        from app import main
        return main()


if __name__ == '__main__':
    try:
        raise SystemExit(start())
    except Exception as error:
        message = str(error)
        try:
            log = Path(os.environ['LOCALAPPDATA']) / 'Lumet' / 'startup.log'
            log.parent.mkdir(parents=True, exist_ok=True)
            log.write_text(traceback.format_exc(), encoding='utf-8')
            message += f'\n\n详细信息已写入 {log}'
        except (KeyError, OSError):
            pass
        if not {'--cli', '--develop', '--self-test', '--window-test', '--no-open'}.intersection(sys.argv):
            ctypes.windll.user32.MessageBoxW(None, message, 'Lumet 启动失败', 0x10)
        raise
