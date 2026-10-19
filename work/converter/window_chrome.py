"""macOS native window controls over the wooden content surface."""
import ctypes
import sys
import tkinter as tk


def integrated_titlebar(root):
    """Keep native traffic lights and resizing, with no separate title strip."""
    if sys.platform != 'darwin':
        return False
    try:
        styles = tuple(root.tk.splitlist(root.attributes('-stylemask')))
    except tk.TclError:
        # Tk 8.6 does not expose full-size content views; retain native chrome.
        return False
    root.attributes('-stylemask', (*styles, 'fullsizecontentview'))
    root.update_idletasks()
    # Keep the window's name for the Window menu and accessibility, but hide
    # its native title text. Only the main window is changed, never dialogs.
    objc = ctypes.CDLL('/usr/lib/libobjc.A.dylib')
    objc.objc_getClass.argtypes = [ctypes.c_char_p]
    objc.objc_getClass.restype = ctypes.c_void_p
    objc.sel_registerName.argtypes = [ctypes.c_char_p]
    objc.sel_registerName.restype = ctypes.c_void_p
    address = ctypes.cast(objc.objc_msgSend, ctypes.c_void_p).value

    def send(receiver, selector, result=ctypes.c_void_p, args=(), values=()):
        method = ctypes.CFUNCTYPE(result, ctypes.c_void_p, ctypes.c_void_p, *args)(address)
        return method(receiver, objc.sel_registerName(selector.encode()), *values)

    app = send(objc.objc_getClass(b'NSApplication'), 'sharedApplication')
    windows = send(app, 'windows')
    for index in range(send(windows, 'count', ctypes.c_ulong)):
        window = send(windows, 'objectAtIndex:', args=(ctypes.c_ulong,), values=(index,))
        title = send(send(window, 'title'), 'UTF8String', ctypes.c_char_p)
        if title and title.decode('utf-8') == root.title():
            send(window, 'setTitleVisibility:', None, (ctypes.c_long,), (1,))
            return True
    return False
