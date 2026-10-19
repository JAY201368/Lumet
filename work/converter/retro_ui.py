"""Presentation-only components for the photographic desktop interface."""

import math
import random
import ctypes
import sys
from pathlib import Path
from functools import lru_cache
import tkinter as tk
from tkinter import font as tkfont, ttk

from PIL import Image, ImageDraw, ImageTk, ImageFont


PAPER = '#eee6d5'
CARD = '#363c39'
WOOD = '#a65e45'
PRINT = '#d6d0b8'
LCD_BG = '#172b26'
LCD_INK = '#c4e4ad'
INK = '#302f29'
MUTED = '#7c7567'
LINE = '#cfc3ad'
ACCENT = '#995343'
FILM = '#373932'


def register_fonts():
    """Load the bundled OFL fonts for this process, without installing them."""
    paths = sorted((Path(__file__).resolve().parent / 'assets' / 'fonts').glob('*.ttf'))
    try:
        if sys.platform == 'darwin':
            cf = ctypes.CDLL('/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation')
            ct = ctypes.CDLL('/System/Library/Frameworks/CoreText.framework/CoreText')
            cf.CFURLCreateFromFileSystemRepresentation.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_long, ctypes.c_bool]
            cf.CFURLCreateFromFileSystemRepresentation.restype = ctypes.c_void_p
            cf.CFRelease.argtypes = [ctypes.c_void_p]
            ct.CTFontManagerRegisterFontsForURL.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p]
            ct.CTFontManagerRegisterFontsForURL.restype = ctypes.c_bool
            for path in paths:
                encoded = str(path.resolve()).encode('utf-8')
                url = cf.CFURLCreateFromFileSystemRepresentation(None, encoded, len(encoded), False)
                if url:
                    try:
                        ct.CTFontManagerRegisterFontsForURL(url, 1, None)
                    finally:
                        cf.CFRelease(url)
        elif sys.platform == 'win32':
            add_font = ctypes.windll.gdi32.AddFontResourceExW
            add_font.argtypes = [ctypes.c_wchar_p, ctypes.c_uint, ctypes.c_void_p]
            add_font.restype = ctypes.c_int
            for path in paths:
                add_font(str(path), 0x10, None)  # FR_PRIVATE: this process only.
    except (OSError, AttributeError):
        # The theme below uses installed native fallbacks if registration fails.
        pass


def setup_theme(root):
    register_fonts()
    available = set(tkfont.families(root))
    def pick(*names):
        return next((name for name in names if name in available), 'TkDefaultFont')
    fonts = {
        'body': pick('Heiti SC', 'PingFang SC', 'Microsoft YaHei', 'Noto Sans CJK SC'),
        'display': pick('DIN Alternate', 'Bahnschrift', 'Arial Narrow', 'Helvetica'),
        'script': pick('Snell Roundhand', 'Apple Chancery', 'URW Chancery L', 'Georgia'),
        'mono': pick('Menlo', 'Consolas', 'DejaVu Sans Mono', 'Courier New'),
    }
    root._retro_fonts = fonts
    root.configure(bg=PAPER)
    root.option_add('*Font', (fonts['body'], 13))
    root.option_add('*TCombobox*Listbox.background', CARD)
    root.option_add('*TCombobox*Listbox.foreground', INK)
    root.option_add('*TCombobox*Listbox.selectBackground', ACCENT)
    root.option_add('*TCombobox*Listbox.selectForeground', CARD)
    style = ttk.Style(root)
    style.theme_use('clam')
    style.configure('.', background=PAPER, foreground=INK, font=(fonts['body'], 13))
    style.configure('Paper.TFrame', background=PAPER)
    style.configure('Card.TFrame', background=CARD)
    style.configure('Paper.TLabel', background=PAPER)
    style.configure('Muted.TLabel', background=PAPER, foreground=MUTED)
    style.configure('Card.TLabel', background=CARD)
    style.configure('Caption.TLabel', background=CARD, foreground=MUTED, font=(fonts['mono'], 10))
    style.configure('Retro.TButton', background=CARD, foreground=INK, bordercolor=LINE,
                    lightcolor=CARD, darkcolor=CARD, relief='flat', padding=(12, 7),
                    font=(fonts['body'], 13), focusthickness=1, focuscolor=ACCENT)
    style.map('Retro.TButton', background=[('disabled', PAPER), ('pressed', '#d5c8b0'), ('active', '#e5dac6')],
              foreground=[('disabled', '#a59c8b')], bordercolor=[('focus', ACCENT)])
    style.configure('Quiet.TButton', background=PAPER, bordercolor=PAPER,
                    lightcolor=PAPER, darkcolor=PAPER, padding=(9, 6))
    style.map('Quiet.TButton', background=[('active', '#e1d5bf'), ('pressed', '#d5c8b0')])
    style.configure('Retro.TEntry', fieldbackground='#fffaf0', foreground=INK,
                    bordercolor=LINE, lightcolor=LINE, darkcolor=LINE, padding=6)
    style.map('Retro.TEntry', bordercolor=[('focus', ACCENT)], fieldbackground=[('disabled', PAPER)])
    style.configure('Retro.TCombobox', fieldbackground='#fffaf0', background='#e5dac6',
                    foreground=INK, arrowcolor=INK, bordercolor=LINE,
                    lightcolor=LINE, darkcolor=LINE, padding=6)
    style.map('Retro.TCombobox', fieldbackground=[('readonly', '#fffaf0'), ('disabled', PAPER)],
              foreground=[('disabled', '#a59c8b')], bordercolor=[('focus', ACCENT)])
    return fonts


class TypeLabel(ttk.Label):
    """Native font rendering keeps outlines sharp at the display's resolution."""
    def __init__(self, master, text, size=13, color=INK, **kwargs):
        kwargs.setdefault('foreground', color)
        kwargs.setdefault('font', (master.winfo_toplevel()._retro_fonts['body'], size))
        super().__init__(master, text=text, **kwargs)


def paper_texture(master):
    """Restrained red maple, with broad tonal movement and very little grain."""
    rng = random.Random(35)
    image = Image.new('RGB', (768, 768))
    pixels = []
    for y in range(768):
        band = 1.7*math.sin(2*math.pi*y/768)
        for x in range(768):
            flow = 2*math.pi*y/768 + .12*math.sin(2*math.pi*x/768)
            grain = 1.8*math.sin(38*flow) + .8*math.sin(91*flow)
            shade = round(band + grain + rng.uniform(-.7,.7))
            pixels.append((166+shade, 94+shade, 69+shade))
    image.putdata(pixels)
    return ImageTk.PhotoImage(image, master=master)


class Paper(tk.Canvas):
    def __init__(self, master):
        super().__init__(master, bg=WOOD, highlightthickness=0, bd=0)
        self.tile = paper_texture(self)
        self.bind('<Configure>', self._paint)

    def _paint(self, event):
        self.delete('grain')
        for x in range(0, event.width, 768):
            for y in range(0, event.height, 768):
                self.create_image(x, y, image=self.tile, anchor='nw', tags='grain')
        w, h = event.width, event.height
        for inset, light, dark in [(3, '#c98965', '#623827'), (7, '#b87755', '#83452f')]:
            self.create_line(inset,h-inset,inset,inset,w-inset,inset,fill=light,tags='grain',width=2)
            self.create_line(w-inset,inset,w-inset,h-inset,inset,h-inset,fill=dark,tags='grain',width=2)
        script = self.winfo_toplevel()._retro_fonts['script']
        face = (script,36,'bold')
        metrics = tkfont.Font(self,font=face)
        words = ('Zf','to','Lumix')
        widths = [metrics.measure(word) for word in words]
        gaps = (26,12,0)
        left = (w-sum(widths)-sum(gaps))/2
        for word,width,gap in zip(words,widths,gaps):
            self.create_text(left+1,49,text=word,anchor='w',font=face,fill='#d79772',tags='grain')
            self.create_text(left,47,text=word,anchor='w',font=face,fill='#653b2c',tags='grain')
            left += width+gap
        self.tag_lower('grain')
        self._window_control_mount()

    def _window_control_mount(self):
        """Subtle routed wooden seats behind the actual AppKit buttons."""
        self.delete('window-mount')
        root = self.winfo_toplevel()
        bounds = getattr(root, 'window_button_bounds', lambda: [])()
        if not bounds or root.attributes('-fullscreen'):
            return
        tag = 'window-mount'
        for x,y,w,h in bounds:
            # A hairline wood bevel and a narrow inner shadow, with no shared plate.
            self.create_oval(x-1.5,y-1,x+w+1.5,y+h+2,
                             fill='#8e503a',outline='',tags=tag)
            self.create_arc(x-1.5,y-1,x+w+1.5,y+h+2,start=205,extent=140,
                            style='arc',outline='#c18a66',width=.7,tags=tag)
            self.create_oval(x-.5,y-.5,x+w+.5,y+h+.5,
                             fill='#593b2c',outline='#80513a',width=.6,tags=tag)


@lru_cache(maxsize=512)
def _lcd_glyph(character):
    """An 18-row character cell, restricted to whole on/off electrodes."""
    if character == '📷':
        pixels = (
            '0000011110000000',
            '0000100001000000',
            '0011111111111100',
            '0100000000000010',
            '0100001111001010',
            '0100010000100010',
            '0100100000010010',
            '0100100110010010',
            '0100100110010010',
            '0100100000010010',
            '0100010000100010',
            '0100001111000010',
            '0100000000000010',
            '0011111111111100',
        )
        return 16, tuple((x,y+2) for y,row in enumerate(pixels)
                         for x,pixel in enumerate(row) if pixel=='1')
    ascii_cell = ord(character) < 128
    width = 9 if ascii_cell else 16
    candidates = ([Path('/System/Library/Fonts/Menlo.ttc'), Path('C:/Windows/Fonts/consola.ttf')]
                  if ascii_cell else [Path('/System/Library/Fonts/STHeiti Medium.ttc'), Path('C:/Windows/Fonts/msyh.ttc')])
    candidates.append(Path(__file__).resolve().parent/'assets/fonts'/('VT323-Regular.ttf' if ascii_cell else 'LXGWWenKaiMono-Regular.ttf'))
    face = next((ImageFont.truetype(str(path),14 if ascii_cell else 16) for path in candidates if path.is_file()), ImageFont.load_default())
    mask = Image.new('L',(width,18))
    draw=ImageDraw.Draw(mask)
    bounds=draw.textbbox((0,0),character,font=face)
    glyph_w,glyph_h=bounds[2]-bounds[0],bounds[3]-bounds[1]
    left=(width-glyph_w)//2-bounds[0]
    if ascii_cell:
        # A shared baseline preserves the relationship between capitals,
        # lowercase letters and descenders instead of centering each glyph.
        draw.text((left,14),character,font=face,fill=255,anchor='ls')
    else:
        draw.text((left,(18-glyph_h)//2-bounds[1]),character,font=face,fill=255)
    return width,tuple((x,y) for y in range(18) for x in range(width) if mask.getpixel((x,y))>=84)


def lcd_text_width(text,size):
    return sum(_lcd_glyph(c)[0]+1 for c in text)*max(1,round(size/12))


def panel_text(canvas,x,y,text,fonts,size=12,anchor='w',fill=PRINT,dark=False,**kwargs):
    """Paint-filled engraving with a shallow, directional cut into the surface."""
    face=(fonts['body'],size)
    canvas.create_text(x,y+.7,text=text,anchor=anchor,font=face,
                       fill='#eee7ce' if dark else '#68715f',**kwargs)
    return canvas.create_text(x,y,text=text,anchor=anchor,font=face,
                              fill=fill,**kwargs)


class PanelLabel(tk.Canvas):
    def __init__(self,master,text,fonts,size=12):
        face=tkfont.Font(master,font=(fonts['body'],size))
        super().__init__(master,width=face.measure(text)+4,height=36,bg=CARD,bd=0,highlightthickness=0)
        panel_text(self,2,18,text,fonts,size,fill='#bfc2ab')


def lcd(canvas, bounds, text, fonts, size=13, anchor='w', disabled=False):
    """Inset glass and discrete square electrodes, confined to LCD windows."""
    x,y,r,b = bounds
    canvas.create_rectangle(x,y,r,b,fill='#161a17',outline='#111713',width=2)
    canvas.create_line(x+1,b,r,b,r,y+1,fill='#677268')
    canvas.create_rectangle(x+4,y+4,r-4,b-4,fill=LCD_BG,outline='#2e473c')
    canvas.create_line(x+6,y+6,r-6,y+6,fill='#3c5545')
    canvas.create_line(x+6,y+7,r-7,y+7,fill='#243b30')
    step=max(1,round(size/12))
    lines=text.split('\n')
    line_height=24*step
    top=(y+b-(18*step+line_height*(len(lines)-1)))/2
    color='#657b62' if disabled else '#b3d59a'
    for line in lines:
        left=(x+r-lcd_text_width(line,size))/2 if anchor=='center' else x+14
        # Keep semantic text for introspection without smooth text over electrodes.
        canvas.create_text(left,top,text=line,state='hidden',tags='lcd-value')
        for character in line:
            width,dots=_lcd_glyph(character)
            for col,row in dots:
                px,py=left+col*step,top+row*step
                if px+step<r-8:
                    tags = ('lcd-dot', 'lcd-camera') if character=='📷' else ('lcd-dot',)
                    canvas.create_rectangle(px,py,px+step,py+step,fill=color,outline='',tags=tags)
            left+=(width+1)*step
        top+=line_height



class LCD(tk.Canvas):
    def __init__(self, master, variable, fonts, width=300, height=48, bg=CARD, size=13, anchor='w'):
        super().__init__(master,width=width,height=height,bg=bg,highlightthickness=0,bd=0)
        self.variable,self.fonts,self.size = variable,fonts,size
        self.anchor = anchor
        self.trace = variable.trace_add('write',self._draw)
        self.bind('<Configure>',self._draw)
        self._draw()

    def _draw(self,*args):
        self.delete('all')
        w = self.winfo_width() if self.winfo_width()>1 else int(self.cget('width'))
        h = int(self.cget('height'))
        lines=[]
        for text in self.variable.get().split('\n'):
            while lcd_text_width(text,self.size)>w-30 and len(text)>4:
                text='…'+text[2:]
            lines.append(text)
        lcd(self,(1,1,w-2,h-2),'\n'.join(lines),self.fonts,self.size,anchor=self.anchor)

    def destroy(self):
        self.variable.trace_remove('write',self.trace)
        super().destroy()


class ConsolePlate(tk.Canvas):
    def __init__(self,master,color=CARD,inset=22,top_inset=None,**kwargs):
        super().__init__(master,bg=WOOD,bd=0,highlightthickness=0,**kwargs)
        self.color,self.inset=color,inset
        self.top_inset=inset if top_inset is None else top_inset
        self.body=tk.Frame(self,bg=color)
        self.window=self.create_window(inset,self.top_inset,window=self.body,anchor='nw')
        self.bind('<Configure>',self._draw)

    def _draw(self,event):
        self.delete('surface')
        w,h=event.width,event.height
        self.create_rectangle(3,5,w-2,h-1,fill='#603724',outline='',tags='surface')
        self.create_rectangle(1,1,w-5,h-5,fill=self.color,outline='#252a24',width=2,tags='surface')
        self.create_line(3,h-7,3,3,w-7,3,fill='#7f8577',tags='surface')
        # Irregular, almost imperceptible grain: never a printed dot grid.
        rng = random.Random(71)
        red,green,blue = (int(self.color[i:i+2],16) for i in (1,3,5))
        for _ in range(max(1,w*h//30)):
            x,y = rng.randrange(7,max(8,w-6)),rng.randrange(7,max(8,h-6))
            if x < self.inset or x > w-self.inset or y < self.top_inset or y > h-self.inset:
                delta = rng.choice((-2,-1,1,2))
                shade = '#%02x%02x%02x' % (red+delta,green+delta,blue+delta)
                self.create_line(x,y,x+.5,y,fill=shade,tags='surface')
        for x in (12,w-17):
            for y in (12,h-17):
                self.create_oval(x-4,y-4,x+4,y+4,fill='#929484',outline='#1d241f',tags='surface')
                self.create_line(x-2,y+2,x+2,y-2,fill='#343d34',tags='surface')
        self.itemconfigure(self.window,width=max(1,w-2*self.inset-4),height=max(1,h-self.inset-self.top_inset-4))
        self.tag_lower('surface')


class PhysicalKey(tk.Canvas):
    def __init__(self,master,text,command,fonts,width=130,bg=CARD,height=48):
        super().__init__(master,width=width,height=height,bg=bg,bd=0,highlightthickness=0,takefocus=True,cursor='hand2')
        self.text,self.command,self.fonts=text,command,fonts
        self.control_state='normal'
        self.pressed=self.focused=False
        self.bind('<ButtonPress-1>',self._press)
        self.bind('<ButtonRelease-1>',self._release)
        self.bind('<Leave>',lambda e:self._set(False))
        self.bind('<space>',self._keyboard)
        self.bind('<Return>',self._keyboard)
        self.bind('<FocusIn>',lambda e:self._focus(True))
        self.bind('<FocusOut>',lambda e:self._focus(False))
        self._draw()

    def configure(self,cnf=None,**kwargs):
        options=dict(cnf or {},**kwargs)
        if 'state' in options:
            self.control_state=options.pop('state')
            self.pressed=False
            self._draw()
        if options:
            return super().configure(**options)

    def _focus(self,on):
        self.focused=on
        self._draw()

    def _set(self,on):
        self.pressed=on
        self._draw()

    def _press(self,event):
        if self.control_state!='disabled':
            self.focus_set()
            self._set(True)

    def _release(self,event):
        active=self.pressed and 0<=event.x<self.winfo_width() and 0<=event.y<self.winfo_height()
        self._set(False)
        if active and self.control_state!='disabled':
            self.command()

    def _keyboard(self,event):
        if self.control_state!='disabled':
            self.command()
        return 'break'

    def _draw(self):
        self.delete('all')
        w=int(self.cget('width')); d=2 if self.pressed else 0
        self.create_rectangle(2,5,w-2,45,fill='#151b17',outline='#121713')
        self.create_rectangle(5,4+d,w-5,40+d,fill='#d0cbb6',outline='#e5dfca')
        for y in range(6,39):
            shade=round(7*(abs(y-18)/20)**1.5 + (y-6)*.25)+(15 if self.pressed else 0)
            color='#%02x%02x%02x' % (220-shade,215-shade,195-shade)
            self.create_line(6,y+d,w-6,y+d,fill=color)
        self.create_line(6,40+d,w-6,40+d,w-6,5+d,fill='#787d6c',width=2)
        panel_text(self,w/2,22+d,self.text,self.fonts,10 if int(self.cget('height'))<40 else 12,anchor='center',
                   fill='#8a8c7c' if self.control_state=='disabled' else '#3a4437',dark=True)
        if self.focused:
            self.create_rectangle(9,9+d,w-9,35+d,outline='#7f7259',dash=(2,3))
        self.scale('all',0,0,1,int(self.cget('height'))/48)


def icon(master, kind, color=INK, size=22):
    """Draw camera-inspired pictograms at 3x resolution for smooth edges."""
    scale = 3
    im = Image.new('RGBA', (size * scale, size * scale))
    d = ImageDraw.Draw(im)
    def line(points, width=1.5, fill=color):
        d.line([(int(x * scale), int(y * scale)) for x, y in points], fill=fill,
               width=round(width * scale), joint='curve')
    def box(bounds, radius=1, fill=None, outline=color, width=1.4):
        d.rounded_rectangle(tuple(round(v * scale) for v in bounds), radius=round(radius * scale),
                            fill=fill, outline=outline, width=round(width * scale))
    def circle(bounds, fill=None, outline=color, width=1.4):
        d.ellipse(tuple(round(v * scale) for v in bounds), fill=fill, outline=outline, width=round(width * scale))
    if kind == 'camera':
        box((2, 6, 20, 19), 2)
        line([(6, 6), (8, 3), (13, 3), (15, 6)])
        circle((8, 9, 15, 16)); line([(17, 9), (18, 9)])
    elif kind == 'album':
        box((4, 3, 19, 20), 1.5); line([(7, 3), (7, 20)])
        box((10, 7, 16, 14), .5); line([(2, 7), (5, 7)]); line([(2, 16), (5, 16)])
    elif kind == 'folder':
        line([(2, 7), (2, 4), (9, 4), (11, 7), (19, 7), (19, 9)])
        line([(2, 8), (20, 8), (17, 19), (3, 19), (2, 8)])
    elif kind == 'remove':
        box((3, 3, 19, 19), 1); line([(7, 11), (15, 11)])
    elif kind == 'guide':
        box((3, 3, 18, 19), 1); line([(7, 3), (7, 19)])
        line([(10, 8), (15, 8)]); line([(10, 12), (15, 12)])
    elif kind == 'dial':
        circle((3, 3, 19, 19)); circle((8, 8, 14, 14))
        for a in range(0, 360, 45):
            r = math.radians(a)
            line([(11 + 6 * math.cos(r), 11 + 6 * math.sin(r)),
                  (11 + 8 * math.cos(r), 11 + 8 * math.sin(r))], 1)
        line([(11, 11), (15, 6)], 1.7)
    elif kind == 'stop':
        circle((2, 2, 20, 20)); box((8, 7, 10, 15), 0, fill=color, outline=None)
        box((13, 7, 15, 15), 0, fill=color, outline=None)
    elif kind == 'film':
        box((2, 3, 20, 19), 1)
        for x in (5, 10, 15):
            box((x, 4, x + 2, 6), 0, fill=color, outline=None)
            box((x, 16, x + 2, 18), 0, fill=color, outline=None)
        line([(3, 8), (19, 8)], 1); line([(3, 14), (19, 14)], 1)
    return ImageTk.PhotoImage(im.resize((size, size), Image.Resampling.LANCZOS), master=master)

