"""Photographic desktop interface; RAW conversion remains in converter.py."""
import queue
import sys
import threading
from pathlib import Path
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from tkinterdnd2 import TkinterDnD, DND_FILES

from converter import VERSION, HOME, collect, convert, cli
from platform_support import open_path
from retro_ui import PAPER, CARD, INK, MUTED, LINE, FILM, setup_theme, Paper, icon, TypeLabel, register_fonts, WOOD, PRINT, LCD, ConsolePlate, PhysicalKey, PanelLabel
from filmstrip import FilmStrip, FilmScroll, load_thumbnail
from camera_controls import DialSelector, TimerButton

# Core milestones determine progress; no wall-clock countdown is implied.
STAGE_FRACTIONS = {'读取 NEF 与拍摄信息': .02, '映射颜色与生成目标 RAW': .18,
                   '编码 RW2': .43, '验证 RAW 并更新照片预览': .72, '完成': .98}


def create_root():
    register_fonts()  # Register before Tk caches font families.
    return TkinterDnD.Tk()


class Application:
    def __init__(self, root):
        self.root = root
        self.files = []
        self.running = False
        self.events = queue.Queue()
        self.stop = threading.Event()
        self.closed = threading.Event()
        self.thumbnail_pause = threading.Event()
        self.thumbnails = queue.Queue()
        self.next_token = 0
        self.details = {}
        self.icons = {}
        self.import_menu = None
        root.title('Zf2Lumix')
        root.geometry('1080x850')
        root.minsize(980, 800)
        self.fonts = setup_theme(root)
        paper = Paper(root)
        paper.pack(fill='both', expand=True)
        self.count = tk.StringVar(value='00 张照片')
        self.count_display = LCD(paper, self.count, self.fonts, width=160, height=44, bg=WOOD, size=14)
        self.count_display.place(relx=1, x=-36, y=28, anchor='ne')
        rail = ConsolePlate(paper, color='#242b27', inset=16, top_inset=44, height=264)
        rail.pack(fill='both', expand=True, padx=34, pady=(98,0))
        self.clear_button = PhysicalKey(rail, '清空', self.clear, self.fonts, width=64, height=28, bg='#242b27')
        self.clear_button.place(relx=1, x=-28, y=8, anchor='ne')
        self.import_button = PhysicalKey(rail, '导入', self.import_photos, self.fonts, width=64, height=28, bg='#242b27')
        self.import_button.place(relx=1, x=-100, y=8, anchor='ne')
        album = rail.body
        self.film = FilmStrip(album, self.fonts, self.add, self.show_detail, remove=self.remove)
        self.film.configure(bg='#242b27')
        scroll = self.film_scroll = FilmScroll(album, self.film)
        scroll.configure(bg='#242b27')
        scroll.pack(side='bottom', fill='x', pady=(8, 0))
        self.film.pack(fill='both', expand=True)
        self.film.configure(xscrollcommand=scroll.set)
        self.film.bind('<BackSpace>', lambda e: self.remove())
        self.film.bind('<Delete>', lambda e: self.remove())
        panel = ConsolePlate(paper, height=258)
        panel.pack(fill='x', padx=34, pady=(22,28))
        opts = panel.body
        output_row = tk.Frame(opts, bg=CARD)
        output_row.pack(fill='x', pady=(0,8))
        PanelLabel(output_row, '输出目录', self.fonts).pack(side='left', padx=(0,16))
        self.output = tk.StringVar(value=str(Path.home()/'Pictures/Zf2Lumix'))
        self.reveal_button = PhysicalKey(output_row, '打开', self.reveal_output, self.fonts, width=100)
        self.reveal_button.pack(side='right', padx=(8,0))
        self.output_button = PhysicalKey(output_row, '选择', self.choose_output, self.fonts, width=100)
        self.output_button.pack(side='right', padx=(16,0))
        self.output_display = LCD(output_row, self.output, self.fonts)
        self.output_display.pack(side='left', fill='x', expand=True)
        tk.Frame(opts, bg='#545e53', height=1).pack(fill='x', pady=(2,8))
        controls = tk.Frame(opts, bg=CARD)
        controls.pack(fill='x')
        controls.columnconfigure(0, weight=1)
        self.profile = DialSelector(controls, self.fonts, '颜色校准',
            ['自动（按拍摄白平衡）', '日光校准', '暖光校准'], ['自动', '日光', '暖光'])
        self.profile.grid(row=0, column=0, sticky='ew', padx=(0, 20))
        tk.Frame(controls, bg=CARD, width=1).grid(row=0, column=1, sticky='ns')
        self.start_button = TimerButton(controls, self.start, self.fonts)
        self.start_button.grid(row=0, column=2, padx=(24,0))
        divider = tk.Frame(controls, bg='#545e53', width=1)
        def position_divider():
            display_edge = self.profile.winfo_x()+self.profile.display_bounds()[2]
            x = round((display_edge+self.start_button.winfo_x())/2)
            divider.place(x=x,y=12,width=1,height=max(1,controls.winfo_height()-24))
        controls.bind('<Configure>',lambda event: controls.after_idle(position_divider))
        self.status = tk.StringVar(value='')
        tk.Label(opts, textvariable=self.status, bg=CARD, fg=PRINT, anchor='w',
                  font=(self.fonts['body'], 10)).pack(fill='x', pady=(2,0))
        self._menu()
        threading.Thread(target=self.thumbnail_worker, daemon=True).start()
        root.after(60, self.poll)

    def _menu(self):
        root = self.root
        menu = tk.Menu(root)
        files_menu = tk.Menu(menu, tearoff=False)
        files_menu.add_command(label='导入照片或文件夹…', command=self.import_photos, accelerator='⌘O' if sys.platform=='darwin' else 'Ctrl+O')
        files_menu.add_command(label='选择输出目录…', command=self.choose_output)
        files_menu.add_separator()
        files_menu.add_command(label='开始转换', command=self.start, accelerator='⌘Return' if sys.platform=='darwin' else 'Ctrl+Enter')
        menu.add_cascade(label='文件', menu=files_menu)
        root.configure(menu=menu)
        modifier = 'Command' if sys.platform=='darwin' else 'Control'
        root.bind(f'<{modifier}-o>', lambda e: self.import_photos() if not self.running else None)
        root.bind(f'<{modifier}-Return>', lambda e: self.start())
        if sys.platform=='darwin':
            root.createcommand('tk::mac::OpenDocument', lambda *paths: self.add(paths))
            root.createcommand('tk::mac::Quit', self.close)
        root.protocol('WM_DELETE_WINDOW', self.close)

    def button(self, parent, text, kind, command, quiet=False):
        key = (kind, quiet)
        if key not in self.icons:
            self.icons[key] = icon(self.root, kind, MUTED if quiet else INK)
        return ttk.Button(parent, text=' '+text, image=self.icons[key], compound='left', command=command,
                          style='Quiet.TButton' if quiet else 'Retro.TButton')

    def import_photos(self):
        if self.running:
            return 0
        if self.import_menu is None:
            self.import_menu = tk.Frame(self.root, bg=CARD, bd=2, relief='raised',
                                        highlightthickness=1, highlightbackground='#939980')
            self.import_options = []
            for text,command in [('导入文件',self.add_files),('导入文件夹',self.add_folder)]:
                def activate(action=command):
                    self.hide_import_menu()
                    action()
                key = PhysicalKey(self.import_menu,text,activate,self.fonts,width=176,height=40)
                key.pack(padx=7,pady=4)
                self.import_options.append(key)
            for index,key in enumerate(self.import_options):
                for direction in ('Up','Down'):
                    key.bind('<'+direction+'>',lambda event,i=index: self.import_options[1-i].focus_set())
            # Run before each widget handler, including handlers returning 'break'.
            dismiss_tag = 'ImportDismiss'+str(id(self))
            self.root.bind_class(dismiss_tag,'<ButtonPress>',self._dismiss_import_menu)
            def watch(widget):
                widget.bindtags((dismiss_tag,)+widget.bindtags())
                for child in widget.winfo_children():
                    watch(child)
            watch(self.root)
            self.root.bind('<Escape>',lambda event:self.hide_import_menu(),add='+')
            self.root.bind('<FocusOut>',lambda event:self.root.after_idle(self._import_focus_out),add='+')
        if self.import_menu.winfo_manager():
            self.hide_import_menu()
            return 0
        self.import_menu.update_idletasks()
        width=self.import_menu.winfo_reqwidth()
        button=self.import_button
        x=button.winfo_rootx()-self.root.winfo_rootx()+button.winfo_width()-width
        y=button.winfo_rooty()-self.root.winfo_rooty()+button.winfo_height()+5
        self.import_menu.place(x=max(8,x),y=y)
        self.import_menu.lift()
        self.import_menu.update_idletasks()
        if self.import_menu.winfo_viewable():
            self.import_menu.grab_set()
        self.import_options[0].focus_set()
        return 0

    def hide_import_menu(self):
        if self.import_menu is not None:
            if self.root.grab_current() is self.import_menu:
                self.import_menu.grab_release()
            self.import_menu.place_forget()

    def _dismiss_import_menu(self,event):
        menu=self.import_menu
        if menu is None or not menu.winfo_manager():
            return
        # A popup owns a local grab: outside presses may target the popup itself.
        if hasattr(event,'x_root') and hasattr(event,'y_root'):
            def inside(widget):
                x,y=widget.winfo_rootx(),widget.winfo_rooty()
                return x<=event.x_root<x+widget.winfo_width() and y<=event.y_root<y+widget.winfo_height()
            if inside(menu):
                return
            if inside(self.import_button) and event.widget is self.import_button:
                return
            self.hide_import_menu()
            return 'break'
        if event.widget is self.import_button:
            return
        widget=event.widget
        while widget is not None:
            if widget is menu:
                return
            widget=getattr(widget,'master',None)
        self.hide_import_menu()

    def _import_focus_out(self):
        if not self.closed.is_set() and self.root.focus_get() is None:
            self.hide_import_menu()

    def add_files(self):
        return self.add(filedialog.askopenfilenames(title='选择 Nikon Zf 照片', filetypes=[('Nikon RAW', '*.nef *.NEF')]))

    def add_folder(self):
        path = filedialog.askdirectory(title='选择照片文件夹（包含子文件夹）')
        if path:
            self.add([path])

    def add(self, paths):
        if self.running:
            self.status.set('正在转换，请完成后再添加照片。')
            return 0
        if paths is None:
            return self.import_photos()
        found = collect(paths)
        added = 0
        for path in found:
            if path not in self.files:
                self.files.append(path)
                self.next_token += 1
                self.film.append(path, self.next_token)
                self.thumbnails.put((path, self.next_token))
                added += 1
        self.count.set(f'{len(self.files):02d} 张照片')
        if paths:
            self.status.set('' if found else '没有找到 NEF 文件。')
        return added or (len(found) if found else 0)

    def thumbnail_worker(self):
        while not self.closed.is_set():
            task = self.thumbnails.get()
            if task is None:
                return
            while self.thumbnail_pause.is_set():
                if self.closed.wait(.1):
                    return
            path, token = task
            try:
                image = load_thumbnail(path, self.film.IMAGE)
            except Exception:
                image = None  # A failed preview never prevents RAW conversion.
            if not self.closed.is_set():
                self.events.put(('thumbnail', str(path), token, image))

    def remove(self):
        if self.running:
            return
        keys = self.film.selection()
        for key in keys:
            self.files.remove(Path(key))
            self.details.pop(key, None)
        self.film.remove(keys)
        self.count.set(f'{len(self.files):02d} 张照片')
        self.status.set('')

    def clear(self):
        if self.running:
            return
        self.film.selected = set(self.film.order)
        self.remove()
        self.film.anchor = None
        self.film.xview_moveto(0)

    def choose_output(self):
        if self.running:
            return
        path = filedialog.askdirectory(title='选择输出文件夹')
        if path:
            self.output.set(path)

    def open_item(self, path):
        try:
            open_path(path)
        except OSError as error:
            messagebox.showerror('无法打开', str(error))

    def reveal_output(self):
        path = Path(self.output.get()).expanduser()
        if path.is_dir():
            self.open_item(path)
        else:
            self.status.set('首次转换时会创建输出文件夹。')

    def show_detail(self):
        selected = self.film.selection()
        if selected:
            key = selected[0]
            messagebox.showinfo(Path(key).name, self.details.get(key, key))

    def lock(self, on):
        self.hide_import_menu()
        self.running = on
        self.film.locked = on
        (self.thumbnail_pause.set if on else self.thumbnail_pause.clear)()
        for widget in [self.output_button, self.start_button, self.clear_button, self.import_button]:
            widget.configure(state='disabled' if on else 'normal')
        self.profile.configure(state='disabled' if on else 'readonly')

    def start(self):
        if self.running:
            return
        if not self.files:
            self.status.set('请先添加 NEF 照片。')
            return
        if not self.output.get().strip():
            self.status.set('请选择输出文件夹。')
            return
        self.stop.clear()
        self.details = {}
        self.status.set('')
        self.lock(True)
        self.start_button.begin(len(self.files))
        mode = ['auto', 'daylight', 'lowlight'][self.profile.current()]
        lens = 'neutral'  # Never apply donor-template distortion or shading corrections in the GUI.
        files, output = list(self.files), self.output.get()
        for path in files:
            self.film.set_state(str(path), 'waiting')
        threading.Thread(target=self.worker, args=(files, output, mode, lens), daemon=True).start()

    def worker(self, files, output, mode, lens):
        success = fail = 0
        for index, path in enumerate(files):
            if self.stop.is_set():
                break
            self.events.put(('stage', str(path), index / len(files)))
            def stage(message, i=index):
                fraction = STAGE_FRACTIONS.get(message, 0)
                self.events.put(('stage', str(path), (i + fraction) / len(files)))
            try:
                out, report = convert(path, output, mode, lens, status=stage)
                success += 1
                state = 'complete-warning' if report['warnings'] else 'complete'
                self.events.put(('result', str(path), state, str(out)+'\n'+'\n'.join(report['warnings'])))
            except Exception as error:
                fail += 1
                self.events.put(('result', str(path), 'failed', str(error)))
            self.events.put(('progress', index+1, len(files)))
        self.events.put(('done', success, fail, self.stop.is_set()))

    def poll(self):
        try:
            while True:
                item = self.events.get_nowait()
                kind = item[0]
                if kind=='thumbnail':
                    self.film.set_thumbnail(item[1], item[2], item[3])
                elif kind=='stage':
                    self.film.set_state(item[1], 'processing')
                    self.film.reveal(item[1])
                    self.start_button.update_progress(item[2])
                elif kind=='result':
                    self.film.set_state(item[1], item[2])
                    self.details[item[1]] = item[3]
                elif kind=='progress':
                    self.start_button.update_progress(item[1]/item[2], item[1])
                elif kind=='done':
                    self.start_button.finish(item[3])
                    self.lock(False)
                    self.status.set(f'{"已停止" if item[3] else "转换结束"}：成功 {item[1]} 张，失败 {item[2]} 张。')
        except queue.Empty:
            pass
        if not self.closed.is_set():
            self.root.after(60, self.poll)

    def request_stop(self):
        if self.running:
            self.stop.set()

    def close(self):
        if self.running:
            self.request_stop()
        else:
            self.closed.set()
            self.thumbnails.put(None)
            self.root.destroy()


def main():
    if len(sys.argv)==3 and sys.argv[1]=='--self-test':
        from diagnostics import self_test
        return self_test(sys.argv[2])
    if '--cli' in sys.argv:
        return cli(sys.argv[sys.argv.index('--cli')+1:])
    root = create_root()
    app = Application(root)
    paths = [p for p in sys.argv[1:] if not p.startswith('-psn_')]
    if paths:
        root.after(100, lambda: app.add(paths))
    root.mainloop()
    return 0


if __name__=='__main__':
    raise SystemExit(main())
