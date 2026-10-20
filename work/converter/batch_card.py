"""Folded lab label and in-window, keyboard-accessible paper inspection card."""
from pathlib import Path
import tkinter as tk
from tkinter import font as tkfont

from filmstrip import STATE_LABELS
from retro_ui import PhysicalKey

PAPER = '#e7dcc4'
INK = '#754c3b'


class StampKey(PhysicalKey):
    """Paper-printed action; retain the existing mouse and keyboard contract."""
    def _draw(self):
        self.delete('all')
        w,h=int(self.cget('width')),int(self.cget('height'))
        ink='#aa967b' if self.control_state=='disabled' else INK
        self.create_rectangle(2,3,w-3,h-3,outline=ink,width=1,
                              fill='#cebc9b' if self.pressed else '#ded0b3')
        self.create_text(w/2,h/2,text=self.text,font=(self.fonts['body'],10),fill=ink)
        if self.focused:
            self.create_rectangle(5,6,w-6,h-6,outline=ink,dash=(2,2))


class BatchLabel(tk.Canvas):
    def __init__(self, master, fonts, command):
        super().__init__(master, width=310, height=28, bg='#242b27', bd=0,
                         highlightthickness=0, takefocus=True, cursor='hand2')
        self.fonts, self.command = fonts, command
        self.value = ''
        self.bind('<ButtonRelease-1>', lambda e: command())
        self.bind('<Return>', lambda e: command())
        self.bind('<space>', lambda e: command())
        self.bind('<FocusIn>', lambda e: self.paint(True))
        self.bind('<FocusOut>', lambda e: self.paint(False))

    def set(self, number, date):
        self.value = f'No. {number}  ·  {date}  ·  E-6'
        self.paint()

    def paint(self, focused=False):
        self.delete('all')
        self.create_rectangle(2,4,308,27,fill='#111710',outline='')
        self.create_rectangle(0,1,304,24,fill=PAPER,outline='#ad9b7c')
        self.create_polygon(293,1,304,12,293,12,fill='#f4ead5',outline='#bcaa8b')
        self.create_text(12,13,text=self.value,anchor='w',fill=INK,font=(self.fonts['mono'],9))
        if focused:
            self.create_rectangle(4,4,288,21,outline=INK)


class InspectionCard(tk.Frame):
    """A single overlay; records are supplied by the application, never inferred."""
    def __init__(self, master, fonts, locate, detail):
        super().__init__(master, bg=PAPER, highlightbackground='#b6a180', highlightthickness=2,
                         padx=16, pady=12)
        self.fonts, self.locate, self.detail = fonts, locate, detail
        available = set(tkfont.families(self))
        self.hand = next((name for name in ('LXGW WenKai Mono', 'Kaiti SC', 'KaiTi') if name in available), fonts['body'])
        self.visible = False
        self.return_focus = None
        self.title = tk.Label(self, bg=PAPER, fg=INK, font=(fonts['body'],18), anchor='w')
        self.title.pack(fill='x', padx=(0,70))
        self.close_button = StampKey(self,'收起',self.hide,fonts,width=64,height=28,bg=PAPER)
        self.close_button.place(relx=1,x=0,y=0,anchor='ne')
        self.subtitle = tk.Frame(self, bg=PAPER)
        self.subtitle.pack(fill='x', pady=(7,9))
        tk.Frame(self,bg='#c4b394',height=1).pack(fill='x')
        body = self.body = tk.Frame(self,bg=PAPER)
        body.pack(fill='both',expand=True,pady=(8,0))
        self.text = tk.Text(body, bg=PAPER, fg='#4e4b3e', font=(fonts['body'],11),
                            wrap='word', bd=0, highlightthickness=0, padx=2, pady=4,
                            cursor='arrow', spacing1=3, spacing3=5, height=8)
        self.text.pack(side='left',fill='both',expand=True)
        scrollbar = PaperScroll(body,self.text)
        scrollbar.pack(side='right',fill='y')
        self.text.configure(yscrollcommand=scrollbar.set)
        self.text.tag_configure('heading',foreground=INK,font=(fonts['body'],12,'bold'))
        self.text.tag_configure('failure',foreground='#984e3c')
        self.text.tag_configure('muted',foreground='#77705e')
        self.text.tag_configure('hand',foreground='#484f60',font=(self.hand,12))
        self.text.tag_configure('hand-failure',foreground='#8b5149',font=(self.hand,12))
        self.text.tag_configure('link',foreground=INK,underline=False,
                                font=(fonts['body'],10),background='#d9c9aa',
                                relief='solid',borderwidth=1)
        self.text.tag_bind('link','<Enter>',lambda e:self.text.configure(cursor='hand2'))
        self.text.tag_bind('link','<Leave>',lambda e:self.text.configure(cursor='arrow'))
        self.actions = tk.Frame(self,bg=PAPER)
        self.actions.pack(side='bottom',fill='x',pady=(6,0),before=body)
        self.bind('<Escape>',lambda e: self.hide())
        for child in (self.text,self.close_button):
            child.bind('<Escape>',lambda e: self.hide())
        self.bind('<Configure>',self._wrap_subtitle)

    def show(self, title, subtitle):
        if not self.visible:
            self.return_focus = self.focus_get()
        self.visible = True
        self.title.configure(text=title)
        self._subtitle([(subtitle,False)])
        self.place(relx=.5,y=4,anchor='n',relwidth=.94,relheight=.96)
        self.lift()
        self.text.configure(state='normal')
        self.text.delete('1.0','end')
        for tag in self.text.tag_names():
            if tag.startswith('action-'):
                self.text.tag_delete(tag)
        for child in self.actions.winfo_children():
            child.destroy()
        self.actions.pack(side='bottom',fill='x',pady=(6,0),before=self.body)
        self.close_button.focus_set()

    def _subtitle(self, parts):
        for child in self.subtitle.winfo_children():
            child.destroy()
        for text, handwritten in parts:
            tk.Label(self.subtitle,text=text,bg=PAPER,
                     fg='#484f60' if handwritten else INK,
                     font=(self.hand,11) if handwritten else (self.fonts['mono'],10),
                     padx=0,pady=0,anchor='w').pack(side='left')
        self._wrap_subtitle()

    def _wrap_subtitle(self, event=None):
        children=self.subtitle.winfo_children()
        if len(children)==1:
            children[0].configure(wraplength=max(200,self.winfo_width()-40))

    def hide(self):
        was_visible = self.visible
        self.visible = False
        self.place_forget()
        if was_visible:
            self._expose_underlay(self.master)
        if self.return_focus is not None and self.return_focus.winfo_exists():
            self.return_focus.focus_set()
        return 'break'

    @staticmethod
    def _expose_underlay(widget):
        # On macOS, unmapping a placed Frame inside a Canvas window can leave
        # its pixels in the backing store. Repaint the parent background and
        # its mapped children, including the film and scroll canvases.
        if not widget.winfo_ismapped():
            return
        widget.event_generate('<Expose>', width=widget.winfo_width(),
                              height=widget.winfo_height(), when='tail')
        for child in widget.winfo_children():
            InspectionCard._expose_underlay(child)

    def action(self, label, command):
        width=max(64,tkfont.Font(self,font=(self.fonts['body'],10)).measure(label)+28)
        button = StampKey(self.actions,label,command,self.fonts,bg=PAPER,width=width,height=28)
        button.pack(side='left',padx=(0,8))
        button.bind('<Escape>',lambda e:self.hide())

    def show_batch(self, number, date, records, output, outcome, selected=None):
        success = sum(r['state'] in ('complete','complete-warning') for r in records)
        failed = sum(r['state']=='failed' for r in records)
        waiting = len(records)-success-failed
        self.show('冲印记录', f'No. {number}   ·   {date}   ·   E-6')
        self._subtitle([('No. ',False),(str(number),True),('   ·   ',False),
                        (date,True),('   ·   E-6',False)])
        self.text.insert('end',outcome,'hand')
        for label,value,suffix in [('  ·  共 ',len(records),' 张'),('  ·  成功 ',success,''),
                                   ('  ·  失败 ',failed,''),('  ·  待完成 ',waiting,'')]:
            self.text.insert('end',label,'heading')
            self.text.insert('end',str(value),'hand')
            self.text.insert('end',suffix,'heading')
        self.text.insert('end','\n输出目录  ','muted')
        self.text.insert('end',str(output),'hand')
        self.text.insert('end','\n\n')
        for index,record in enumerate(records):
            key = record['key']
            self.text.insert('end', f'{index+1:02}  {Path(key).name}  ·  {STATE_LABELS.get(record["state"],record["state"])}\n',
                             'hand-failure' if record['state']=='failed' else 'hand')
            for label,command in [('查看详情',lambda k=key:self.detail(k)),
                                  ('定位照片',lambda k=key:self.locate(k))]:
                tag=f'action-{index}-{label}'
                self.text.insert('end','  '+label+'  ',('link',tag))
                self.text.insert('end','    ')
                self.text.tag_bind(tag,'<Button-1>',lambda e,cmd=command:cmd())
            self.text.insert('end','\n')
        self.text.configure(state='disabled')
        # All row actions have keyboard equivalents, independent of Text tags.
        keys = [r['key'] for r in records]
        if keys:
            self.row_index = keys.index(selected) if selected in keys else 0
            self.row_choice = tk.StringVar(value=Path(keys[self.row_index]).name)
            def move(delta):
                self.row_index = max(0,min(len(keys)-1,self.row_index+delta))
                self.row_choice.set(Path(keys[self.row_index]).name)
            self.action('上一张',lambda:move(-1))
            self.action('下一张',lambda:move(1))
            self.action('查看详情',lambda:self.detail(keys[self.row_index]))
            self.action('定位照片',lambda:self.locate(keys[self.row_index]))
            tk.Label(self.actions,textvariable=self.row_choice,bg=PAPER,fg=INK,
                     font=(self.hand,10),anchor='w').pack(side='left',fill='x',expand=True)

    def show_detail(self, record, number, back=None):
        self.show('检片详情',f'No. {number}  ·  {Path(record["key"]).name}')
        self._subtitle([('No. ',False),(str(number),True),('  ·  ',False),
                        (Path(record['key']).name,True)])
        handwriting = 'hand-failure' if record['state']=='failed' else 'hand'
        self.text.insert('end','状态  ','heading')
        self.text.insert('end',STATE_LABELS.get(record['state'],record['state'])+'\n',handwriting)
        self.text.insert('end','源文件\n','muted')
        self.text.insert('end',record['key']+'\n\n','hand')
        self.text.insert('end',record.get('detail') or '尚无转换结果。',handwriting)
        self.text.configure(state='disabled')
        if back is not None:
            self.action('返回记录',back)
            self.action('定位照片',lambda:self.locate(record['key']))
        else:
            self.actions.pack_forget()


class PaperScroll(tk.Canvas):
    """A subtle vertical position rail, blank when the entire card fits."""
    def __init__(self, master, text):
        super().__init__(master,width=10,bg=PAPER,bd=0,highlightthickness=0)
        self.text = text
        self.first,self.last = 0.,1.
        self.bind('<Configure>',lambda e:self.paint())
        self.bind('<Button-1>',self.press)
        self.bind('<B1-Motion>',self.drag)

    def set(self, first, last):
        self.first,self.last = float(first),float(last)
        self.paint()

    def paint(self):
        self.delete('all')
        if self.last-self.first >= .999:
            return
        height = max(1,self.winfo_height()-8)
        self.create_line(5,4,5,height+4,fill='#c7b897',width=1)
        self.create_line(5,4+self.first*height,5,4+self.last*height,
                         fill='#a99572',width=3,capstyle='round')

    def press(self,event):
        height = max(1,self.winfo_height()-8)
        fraction = (event.y-4)/height
        if not self.first <= fraction <= self.last:
            self.text.yview_moveto(fraction-(self.last-self.first)/2)
        self.start_y,self.start_view = event.y,self.text.yview()[0]

    def drag(self,event):
        self.text.yview_moveto(self.start_view+(event.y-self.start_y)/max(1,self.winfo_height()-8))
