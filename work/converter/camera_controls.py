"""Native vector controls inspired by mechanical camera dials and timers."""
import math
import tkinter as tk

from retro_ui import PAPER, CARD, INK, MUTED, LINE, ACCENT, PRINT, lcd, panel_text


class DialSelector(tk.Canvas):
    def __init__(self, master, fonts, title, values, marks):
        super().__init__(master, width=410, height=112, bg=CARD, bd=0,
                         highlightthickness=0, takefocus=True, cursor='hand2')
        self.fonts, self.title, self.values, self.marks = fonts, title, values, marks
        self.index = 0
        self.control_state = 'readonly'
        self.focused = False
        self.dragged = False
        self.start_y = 0
        self.bind('<Configure>', self._draw)
        self.bind('<ButtonPress-1>', self._press)
        self.bind('<B1-Motion>', self._drag)
        self.bind('<ButtonRelease-1>', self._release)
        self.bind('<MouseWheel>', self._wheel)
        for key, step in [('Left', -1), ('Down', -1), ('Right', 1), ('Up', 1), ('space', 1)]:
            self.bind('<'+key+'>', lambda e, d=step: self.step(d))
        self.bind('<Home>', lambda e: self.choose(0))
        self.bind('<End>', lambda e: self.choose(len(self.values)-1))
        self.bind('<FocusIn>', lambda e: self._focus(True))
        self.bind('<FocusOut>', lambda e: self._focus(False))
        self._draw()

    def current(self, index=None):
        if index is None:
            return self.index
        if not 0 <= index < len(self.values):
            raise IndexError(index)
        self.index = index
        self._draw()

    def configure(self, cnf=None, **kwargs):
        options = dict(cnf or {}, **kwargs)
        if 'state' in options:
            self.control_state = options.pop('state')
            super().configure(cursor='' if self.control_state=='disabled' else 'hand2',
                              takefocus=self.control_state!='disabled')
            self._draw()
        if options:
            return super().configure(**options)

    def choose(self, index):
        if self.control_state != 'disabled':
            self.current(index)
            self.event_generate('<<DialChanged>>')
        return 'break'

    def step(self, amount):
        return self.choose((self.index+amount) % len(self.values))

    def _focus(self, on):
        self.focused = on
        self._draw()

    def _press(self, event):
        if self.control_state == 'disabled':
            return
        self.focus_set()
        self.start_y, self.start_x, self.start_index = event.y, event.x, self.index
        self.dragged = False

    def _drag(self, event):
        if self.control_state == 'disabled':
            return
        offset = event.x-self.start_x + self.start_y-event.y
        if abs(offset)>8:
            self.dragged = True
            self.choose((self.start_index+round(offset/22)) % len(self.values))

    def _release(self, event):
        if self.control_state == 'disabled' or self.dragged:
            return
        # The engraved stops can be selected directly; the knob cycles values.
        for i in range(len(self.values)):
            angle = math.radians(-150 + i*120/max(1,len(self.values)-1))
            x, y = 58+48*math.cos(angle), 69+48*math.sin(angle)
            if (event.x-x)**2+(event.y-y)**2 < 19**2:
                self.choose(i)
                return
        self.step(1)

    def _wheel(self, event):
        if event.delta:
            self.step(1 if event.delta>0 else -1)
        return 'break'

    def _draw(self, event=None):
        self.delete('all')
        disabled = self.control_state=='disabled'
        color = '#738574' if disabled else PRINT
        panel_text(self,124,16,self.title,self.fonts,fill='#bfc2ab')
        width = max(300, self.winfo_width()) if self.winfo_width()>1 else 410
        lcd(self,(116,36,width-4,91),self.values[self.index],self.fonts,11,disabled=disabled)
        self.create_oval(21, 32, 97, 108, fill='#161e18', outline='#151c17')
        self.create_oval(25, 34, 91, 100, fill='#b7b8a6', outline='#e3e0cd', width=2)
        for a in range(0, 360, 15):
            r = math.radians(a)
            self.create_line(58+29*math.cos(r),67+29*math.sin(r),
                             58+33*math.cos(r),67+33*math.sin(r),fill='#8b8374',width=1)
        self.create_oval(31, 40, 85, 94, fill='#3d3d34' if not disabled else '#898577', outline='#2d302b')
        angle = math.radians(-150+self.index*120/max(1,len(self.values)-1))
        self.create_line(58,67,58+21*math.cos(angle),67+21*math.sin(angle), fill='#eee7d6',width=2)
        self.create_oval(53,62,63,72,fill='#c0b69f',outline='#e8dfce')
        for i, mark in enumerate(self.marks):
            r=math.radians(-150+i*120/max(1,len(self.values)-1))
            panel_text(self,58+48*math.cos(r),69+48*math.sin(r),mark,self.fonts,10,anchor='center',
                       fill='#cfb77d' if i==self.index and not disabled else '#a6ac97')
        if self.focused and not disabled:
            self.create_rectangle(2,2,self.winfo_width()-3,110,outline=ACCENT,dash=(2,3))


class TimerButton(tk.Canvas):
    """A spring lever returns to rest as reported conversion work completes."""
    def __init__(self, master, command, fonts):
        super().__init__(master,width=247,height=89,bg=CARD,bd=0,
                         highlightthickness=0,takefocus=True,cursor='hand2')
        self.command,self.fonts = command,fonts
        self.control_state='normal'
        self.active=False
        self.progress=self.target=0.0
        self.total=self.completed=0
        self.result=None
        self.pressed=self.hover=self.focused=False
        self.job=None
        self.bind('<Enter>',lambda e:self._flag('hover',True))
        self.bind('<Leave>',self._leave)
        self.bind('<ButtonPress-1>',self._press)
        self.bind('<ButtonRelease-1>',self._release)
        self.bind('<Return>',self._keyboard)
        self.bind('<space>',self._keyboard)
        self.bind('<FocusIn>',lambda e:self._flag('focused',True))
        self.bind('<FocusOut>',lambda e:self._flag('focused',False))
        self._draw()

    def configure(self,cnf=None,**kwargs):
        options=dict(cnf or {},**kwargs)
        if 'state' in options:
            self.control_state=options.pop('state')
            self.pressed=False
            super().configure(cursor='' if self.control_state=='disabled' else 'hand2')
            self._draw()
        if options:
            return super().configure(**options)

    def begin(self,total):
        self.active=True
        self.total=total
        self.completed=0
        self.progress=self.target=0.0
        self.result=None
        self._draw()

    def update_progress(self,fraction,completed=None):
        self.target=max(self.target,min(1,max(0,fraction)))
        if completed is not None:
            self.completed=completed
        if self.job is None:
            self._tick()

    def finish(self,stopped=False):
        self.active=False
        self.result='已停止' if stopped else '转换结束'
        if not stopped:
            self.update_progress(1,self.total)
        self._draw()

    def _tick(self):
        self.job=None
        if abs(self.target-self.progress)<.002:
            self.progress=self.target
        else:
            self.progress+=(self.target-self.progress)*.24
            self.job=self.after(30,self._tick)
        self._draw()

    def _flag(self,key,value):
        setattr(self,key,value)
        self._draw()

    def _leave(self,event):
        self.pressed=self.hover=False
        self._draw()

    def _press(self,event):
        if self.control_state!='disabled':
            self.focus_set()
            self._flag('pressed',True)

    def _release(self,event):
        activate=self.pressed and 0<=event.x<self.winfo_width() and 0<=event.y<self.winfo_height()
        self._flag('pressed',False)
        if activate and self.control_state!='disabled':
            self.command()

    def _keyboard(self,event):
        if self.control_state!='disabled':
            self.command()
        return 'break'

    def destroy(self):
        if self.job is not None:
            self.after_cancel(self.job)
        super().destroy()

    def _draw(self):
        self.delete('all')
        self.create_rectangle(1,2,245,86,fill='#252c25' if self.pressed else '#424b40',
                              outline='#c8b580' if self.focused else '#1b231c')
        # Brushed metal hub, engraved travel marks, and a red-tipped FM2-style lever.
        cx,cy=48,44
        for a in range(110,291,15):
            r=math.radians(a)
            self.create_line(cx+29*math.cos(r),cy+29*math.sin(r),
                             cx+33*math.cos(r),cy+33*math.sin(r),fill='#998d76')
        self.create_oval(cx-21,cy-21,cx+21,cy+21,fill='#b5ac99',outline='#8f846f')
        self.create_oval(cx-18,cy-18,cx+18,cy+18,fill='#e2ded0',outline='#fff9eb',width=2)
        angle=math.radians(110+180*self.progress if self.active or self.result else 290)
        ux,uy=math.cos(angle),math.sin(angle)
        vx,vy=-uy,ux
        points=[cx-5*vx,cy-5*vy,cx+25*ux-6*vx,cy+25*uy-6*vy,
                cx+32*ux-3*vx,cy+32*uy-3*vy,cx+32*ux+3*vx,cy+32*uy+3*vy,
                cx+25*ux+6*vx,cy+25*uy+6*vy,cx+5*vx,cy+5*vy]
        self.create_polygon(points,fill='#b9b2a2',outline='#786e5e',width=1.5)
        self.create_line(cx+20*ux,cy+20*uy,cx+29*ux,cy+29*uy,fill=ACCENT,width=6,capstyle='round')
        self.create_oval(cx-8,cy-8,cx+8,cy+8,fill='#d6d0c0',outline='#8f846f')
        self.create_line(cx-3,cy+3,cx+3,cy-3,fill='#6f675a',width=1.5)
        label=f'{int(self.progress*100):02d}%' if self.active else '开始转换'
        panel_text(self,100,32,label,self.fonts,21 if self.active else 16)
        sub=f'{self.completed} / {self.total}' if self.active or self.result else 'NEF → RW2'
        if self.result:
            sub=f'{self.result}  {self.completed}/{self.total}'
        panel_text(self,101,62,sub,self.fonts,10,fill='#aab49d')
