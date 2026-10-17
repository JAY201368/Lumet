import json, queue, subprocess, sys, threading, traceback
from pathlib import Path
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from converter import VERSION, HOME, collect, convert, cli
from platform_support import open_path

class Application:
 def __init__(self,root):
  self.root=root;self.files=[];self.running=False;self.events=queue.Queue();self.stop=threading.Event();self.finished=[]
  root.title('Zf2Lumix');root.geometry('900x680');root.minsize(820,630)
  style=ttk.Style();style.configure('Title.TLabel',font=('Segoe UI' if sys.platform == 'win32' else 'Helvetica Neue',26,'bold'));style.configure('Sub.TLabel',foreground='#686868');style.configure('Treeview',rowheight=28)
  shell=ttk.Frame(root,padding=24);shell.pack(fill='both',expand=True)
  ttk.Label(shell,text='Zf → LUMIX',style='Title.TLabel').pack(anchor='w')
  ttk.Label(shell,text='把 Nikon Zf 的 NEF 转为可交给 LUMIX Lab 显影的 RW2。',style='Sub.TLabel').pack(anchor='w',pady=(6,16))
  bar=ttk.Frame(shell);bar.pack(fill='x')
  self.add_button=ttk.Button(bar,text='添加照片…',command=self.add_files);self.add_button.pack(side='left')
  self.folder_button=ttk.Button(bar,text='添加文件夹…',command=self.add_folder);self.folder_button.pack(side='left',padx=8)
  self.clear_button=ttk.Button(bar,text='移除选中',command=self.remove);self.clear_button.pack(side='left')
  ttk.Button(bar,text='使用说明',command=lambda:self.open_item(HOME/'使用说明.html')).pack(side='right')
  table=ttk.Frame(shell);table.pack(fill='both',expand=True,pady=(12,14))
  self.tree=ttk.Treeview(table,columns=('name','folder','state'),show='headings',height=6,selectmode='extended')
  for key,title,width in [('name','照片',240),('folder','所在文件夹',340),('state','状态',160)]:self.tree.heading(key,text=title);self.tree.column(key,width=width,minwidth=90)
  scroll=ttk.Scrollbar(table,orient='vertical',command=self.tree.yview);self.tree.configure(yscrollcommand=scroll.set)
  self.tree.pack(side='left',fill='both',expand=True);scroll.pack(side='right',fill='y')
  opts=ttk.Frame(shell);opts.pack(fill='x')
  ttk.Label(opts,text='输出位置').grid(row=0,column=0,sticky='w',pady=5)
  self.output=tk.StringVar(value=str(Path.home()/'Pictures/Zf2Lumix'))
  self.out_entry=ttk.Entry(opts,textvariable=self.output);self.out_entry.grid(row=0,column=1,columnspan=3,sticky='ew',padx=10)
  self.output_button=ttk.Button(opts,text='选择…',command=self.choose_output);self.output_button.grid(row=0,column=4)
  ttk.Label(opts,text='颜色校准').grid(row=1,column=0,sticky='w',pady=7)
  self.profile=ttk.Combobox(opts,state='readonly',values=['自动（按拍摄白平衡）','日光校准','暖光校准'],width=24);self.profile.current(0);self.profile.grid(row=1,column=1,sticky='w',padx=10)
  ttk.Label(opts,text='镜头处理').grid(row=1,column=2,sticky='e')
  self.lens=ttk.Combobox(opts,state='readonly',values=['不套用模板畸变与暗角校正','复现上一轮模板处理'],width=26);self.lens.current(0);self.lens.grid(row=1,column=3,columnspan=2,sticky='ew',padx=(10,0))
  opts.columnconfigure(1,weight=1);opts.columnconfigure(3,weight=1)
  ttk.Label(shell,text='原片保留 · 同名自动另存 · 本机离线处理',style='Sub.TLabel').pack(anchor='w',pady=(10,12))
  self.progress=ttk.Progressbar(shell,mode='determinate');self.progress.pack(fill='x')
  self.status=tk.StringVar(value='添加 NEF 照片，或将照片拖到应用图标。')
  ttk.Label(shell,textvariable=self.status,wraplength=820).pack(anchor='w',pady=(9,4))
  bottom=ttk.Frame(shell);bottom.pack(fill='x',pady=(10,0))
  self.start_button=ttk.Button(bottom,text='开始转换',command=self.start);self.start_button.pack(side='right')
  self.stop_button=ttk.Button(bottom,text='完成当前后停止',command=self.request_stop,state='disabled');self.stop_button.pack(side='right',padx=8)
  ttk.Button(bottom,text='打开输出文件夹',command=self.reveal_output).pack(side='left')
  ttk.Label(bottom,text='v'+VERSION,style='Sub.TLabel').pack(side='left',padx=12)
  menu=tk.Menu(root);files_menu=tk.Menu(menu,tearoff=False)
  files_menu.add_command(label='添加照片…',command=self.add_files,accelerator='⌘O' if sys.platform == 'darwin' else 'Ctrl+O')
  files_menu.add_command(label='添加文件夹…',command=self.add_folder)
  files_menu.add_command(label='选择输出位置…',command=self.choose_output)
  files_menu.add_separator();files_menu.add_command(label='开始转换',command=self.start,accelerator='⌘Return' if sys.platform == 'darwin' else 'Ctrl+Enter')
  files_menu.add_command(label='完成当前后停止',command=self.request_stop)
  menu.add_cascade(label='文件',menu=files_menu);root.configure(menu=menu)
  modifier='Command' if sys.platform == 'darwin' else 'Control'
  root.bind(f'<{modifier}-o>',lambda e:self.add_files() if not self.running else None)
  root.bind(f'<{modifier}-Return>',lambda e:self.start())
  if sys.platform == 'darwin':
   root.createcommand('tk::mac::OpenDocument',lambda *paths:self.add(paths))
   root.createcommand('tk::mac::Quit',self.close)
  root.protocol('WM_DELETE_WINDOW',self.close)
  self.tree.bind('<Double-1>',self.show_detail)
  root.after(100,self.poll)

 def add_files(self):self.add(filedialog.askopenfilenames(title='选择 Nikon Zf 照片',filetypes=[('Nikon RAW','*.nef *.NEF')]))
 def add_folder(self):
  p=filedialog.askdirectory(title='选择照片文件夹（包含子文件夹）')
  if p:self.add([p])
 def add(self,paths):
  if self.running:self.status.set('正在转换，请完成后再添加照片。');return
  found=collect(paths);n=0
  for p in found:
   if p not in self.files:self.files.append(p);self.tree.insert('', 'end',iid=str(p),values=(p.name,str(p.parent),'待转换'));n+=1
  if paths:self.status.set(f'共 {len(self.files)} 张照片。' if found else '没有找到 NEF 文件。')
 def remove(self):
  if self.running:return
  for key in self.tree.selection():self.files.remove(Path(key));self.tree.delete(key)
  self.status.set(f'共 {len(self.files)} 张照片。')
 def choose_output(self):
  p=filedialog.askdirectory(title='选择输出文件夹')
  if p:self.output.set(p)
 def open_item(self,path):
  try:open_path(path)
  except OSError as e:messagebox.showerror('无法打开',str(e))
 def reveal_output(self):
  p=Path(self.output.get()).expanduser()
  if p.is_dir():self.open_item(p)
  else:self.status.set('首次转换时会创建输出文件夹。')
 def show_detail(self,event=None):
  selected=self.tree.selection()
  if selected:
   key=selected[0];details=getattr(self,'details',{}).get(key,key);messagebox.showinfo(Path(key).name,details)
 def lock(self,on):
  self.running=on
  for b in [self.add_button,self.folder_button,self.clear_button,self.output_button,self.start_button,self.out_entry]:b.configure(state='disabled' if on else 'normal')
  for b in [self.profile,self.lens]:b.configure(state='disabled' if on else 'readonly')
  self.stop_button.configure(state='normal' if on else 'disabled')
 def start(self):
  if self.running:return
  if not self.files:self.status.set('请先添加 NEF 照片。');return
  if not self.output.get().strip():self.status.set('请选择输出文件夹。');return
  self.stop.clear();self.details={};self.finished=[];self.lock(True);self.progress['value']=0;self.progress['maximum']=len(self.files)
  mode=['auto','daylight','lowlight'][self.profile.current()];lens=['neutral','template'][self.lens.current()]
  files=list(self.files);output=self.output.get()
  for p in files:self.tree.set(str(p),'state','等待')
  threading.Thread(target=self.worker,args=(files,output,mode,lens),daemon=True).start()
 def worker(self,files,output,mode,lens):
  success=0;fail=0
  for i,p in enumerate(files):
   if self.stop.is_set():break
   self.events.put(('stage',str(p),f'[{i+1}/{len(files)}] 正在转换 {p.name}'))
   try:
    out,report=convert(p,output,mode,lens,status=lambda s:self.events.put(('stage',str(p),f'[{i+1}/{len(files)}] {p.name}：{s}')))
    success+=1;self.events.put(('result',str(p),'完成' if not report['warnings'] else '完成（有提示）',str(out)+'\n'+'\n'.join(report['warnings'])))
   except Exception as e:
    fail+=1;self.events.put(('result',str(p),'失败',str(e)))
   self.events.put(('progress',i+1))
  self.events.put(('done',success,fail,self.stop.is_set()))
 def poll(self):
  try:
   while True:
    item=self.events.get_nowait();kind=item[0]
    if kind=='stage':self.tree.set(item[1],'state','处理中');self.status.set(item[2])
    elif kind=='result':self.tree.set(item[1],'state',item[2]);self.details[item[1]]=item[3]
    elif kind=='progress':self.progress['value']=item[1]
    elif kind=='done':
     self.lock(False);self.status.set(f'{"已停止" if item[3] else "转换结束"}：成功 {item[1]} 张，失败 {item[2]} 张。双击列表查看详情。')
  except queue.Empty:pass
  self.root.after(100,self.poll)
 def request_stop(self):self.stop.set();self.stop_button.configure(state='disabled');self.status.set('将在当前照片完成后停止。')
 def close(self):
  if self.running:self.request_stop();self.status.set('正在完成当前照片，请结束后关闭窗口。')
  else:self.root.destroy()

def main():
 if len(sys.argv)==3 and sys.argv[1]=='--self-test':
  from diagnostics import self_test
  return self_test(sys.argv[2])
 if '--cli' in sys.argv:return cli(sys.argv[sys.argv.index('--cli')+1:])
 root=tk.Tk();app=Application(root)
 paths=[p for p in sys.argv[1:] if not p.startswith('-psn_')]
 if paths:root.after(100,lambda:app.add(paths))
 root.mainloop();return 0
if __name__=='__main__':raise SystemExit(main())
