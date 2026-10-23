import json
import os
from pathlib import Path
import queue
import subprocess
import threading
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

HERE = Path(__file__).resolve().parent
RUNTIME = Path.home()/'.cache/codex-runtimes/codex-primary-runtime/dependencies/python/python.exe'

class App:
    def __init__(self, root):
        self.root, self.process, self.events = root, None, queue.Queue()
        self.result = None
        root.title('Transcriptor local')
        root.geometry('860x710')
        root.minsize(720, 640)
        root.configure(bg='#f4f5f3')
        style = ttk.Style()
        style.theme_use('clam')
        style.configure('.', font=('Segoe UI', 11), background='#f4f5f3', foreground='#202c29')
        style.configure('TButton', padding=(14,9))
        style.configure('Accent.TButton', background='#176750', foreground='white')
        style.map('Accent.TButton', background=[('active','#0d503c'),('disabled','#bdc9c3')])
        style.configure('TProgressbar', background='#176750', troughcolor='#dce3de')
        box = ttk.Frame(root, padding=28)
        box.pack(fill='both', expand=True)
        ttk.Label(box, text='Transcriptor local', font=('Segoe UI',26,'bold')).pack(anchor='w')
        ttk.Label(box, text='Convierte video y audio en texto, sin subir tus archivos.', wraplength=740).pack(anchor='w', pady=(4,24))
        self.source, self.destination = tk.StringVar(), tk.StringVar(value=str(HERE/'Transcripciones'))
        self.field(box, 'Archivo de video o audio', self.source, self.choose_source, 'Seleccionar archivo')
        self.field(box, 'Guardar transcripciones en', self.destination, self.choose_destination, 'Elegir carpeta')
        options = ttk.Frame(box)
        options.pack(fill='x', pady=(8,18))
        self.language, self.mode = tk.StringVar(value='Español'), tk.StringVar(value='Automático (GPU / CPU)')
        for label,var,values in [('Idioma',self.language,['Español','Detectar automáticamente','Inglés']),('Procesamiento',self.mode,['Automático (GPU / CPU)','CPU'])]:
            group=ttk.Frame(options)
            group.pack(side='left',fill='x',expand=True,padx=(0,16))
            ttk.Label(group,text=label).pack(anchor='w',pady=(0,6))
            ttk.Combobox(group,textvariable=var,values=values,state='readonly').pack(fill='x')
        actions=ttk.Frame(box)
        actions.pack(fill='x')
        self.start_button=ttk.Button(actions,text='Transcribir archivo',style='Accent.TButton',command=self.start)
        self.start_button.pack(side='left')
        self.cancel_button=ttk.Button(actions,text='Cancelar',command=self.cancel,state='disabled')
        self.cancel_button.pack(side='left',padx=10)
        self.open_button=ttk.Button(actions,text='Abrir resultado',command=self.open_result,state='disabled')
        self.open_button.pack(side='right')
        self.status=tk.StringVar(value='Listo. Modelo Medium instalado · exportación MD, TXT y SRT.')
        ttk.Label(box,textvariable=self.status,wraplength=760).pack(anchor='w',pady=(20,8))
        self.progress=ttk.Progressbar(box,mode='determinate')
        self.progress.pack(fill='x')
        ttk.Label(box,text='Vista previa',font=('Segoe UI',11,'bold')).pack(anchor='w',pady=(18,7))
        frame=ttk.Frame(box)
        frame.pack(fill='both',expand=True)
        self.preview=tk.Text(frame,wrap='word',font=('Segoe UI',11),bg='white',fg='#202c29',relief='flat',padx=14,pady=12,state='disabled')
        scroll=ttk.Scrollbar(frame,command=self.preview.yview)
        self.preview.configure(yscrollcommand=scroll.set)
        scroll.pack(side='right',fill='y')
        self.preview.pack(fill='both',expand=True)
        ttk.Label(box,text='Revisa nombres propios y términos técnicos. Las voces no se identifican.',font=('Segoe UI',9),wraplength=740).pack(anchor='w',pady=(10,0))
        root.protocol('WM_DELETE_WINDOW',self.close)
        root.after(150,self.poll)

    def field(self,parent,label,var,command,button):
        ttk.Label(parent,text=label).pack(anchor='w',pady=(0,6))
        row=ttk.Frame(parent)
        row.pack(fill='x',pady=(0,14))
        ttk.Entry(row,textvariable=var).pack(side='left',fill='x',expand=True,padx=(0,10))
        ttk.Button(row,text=button,command=command).pack(side='right')

    def choose_source(self):
        path=filedialog.askopenfilename(title='Seleccionar video o audio',filetypes=[('Video y audio','*.mp4 *.mkv *.mov *.avi *.webm *.mp3 *.wav *.m4a *.aac *.flac *.ogg'),('Todos los archivos','*.*')])
        if path: self.source.set(path)

    def choose_destination(self):
        path=filedialog.askdirectory(title='Guardar transcripciones en')
        if path: self.destination.set(path)

    def start(self):
        if self.process: return
        source=Path(self.source.get().strip().strip('"'))
        if not source.is_file():
            messagebox.showerror('Selecciona un archivo','Elige un archivo de video o audio que exista.')
            return
        if not self.destination.get().strip():
            messagebox.showerror('Selecciona una carpeta','Elige dónde guardar las transcripciones.')
            return
        if not RUNTIME.is_file():
            messagebox.showerror('Falta el motor','No se encontró el Python del motor. Consulta LEEME.md.')
            return
        self.result=None
        self.progress['value']=0
        self.preview.configure(state='normal'); self.preview.delete('1.0','end'); self.preview.configure(state='disabled')
        self.status.set('Preparando audio… Esto puede tardar antes de mostrar el primer texto.')
        self.start_button.configure(state='disabled'); self.cancel_button.configure(state='normal'); self.open_button.configure(state='disabled')
        language={'Español':'es','Detectar automáticamente':'auto','Inglés':'en'}[self.language.get()]
        args=[str(RUNTIME),'-u',str(HERE/'worker.py'),str(source),self.destination.get(),language,self.mode.get()]
        try:
            self.process=subprocess.Popen(args,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,encoding='utf-8',errors='replace',creationflags=subprocess.CREATE_NO_WINDOW)
        except Exception as e:
            self.finish(); messagebox.showerror('No se pudo iniciar',str(e)); return
        process=self.process
        threading.Thread(target=self.read,args=(process,),daemon=True).start()

    def read(self,process):
        errors=[]
        threading.Thread(target=lambda: errors.append(process.stderr.read()),daemon=True).start()
        for line in process.stdout:
            try: self.events.put(json.loads(line))
            except ValueError: pass
        code=process.wait()
        self.events.put({'exit':code,'details':''.join(errors)[-1800:]})

    def poll(self):
        while not self.events.empty():
            event=self.events.get()
            if 'status' in event:self.status.set(event['status'])
            if 'progress' in event:self.progress['value']=event['progress']
            if 'text' in event:
                self.preview.configure(state='normal'); self.preview.insert('end',event['text']+'\n'); self.preview.see('end'); self.preview.configure(state='disabled')
            if 'done' in event:
                self.result=event['done'];self.open_button.configure(state='normal')
            if 'error' in event:
                self.status.set('No se completó la transcripción. Puedes corregir el problema y reintentar.')
                messagebox.showerror('Error de transcripción',event['error'])
            if 'exit' in event:
                if event['exit'] and self.status.get()!='Cancelado.' and 'No se completó' not in self.status.get():
                    self.status.set('El motor se detuvo. Puedes volver a intentar con CPU.')
                    messagebox.showerror('El motor se detuvo',event['details'] or 'Intenta de nuevo usando CPU.')
                self.finish()
        self.root.after(150,self.poll)

    def finish(self):
        self.process=None
        self.start_button.configure(state='normal');self.cancel_button.configure(state='disabled')

    def cancel(self):
        if self.process:
            self.process.terminate()
            self.status.set('Cancelado.')

    def open_result(self):
        if self.result: os.startfile(self.result)

    def close(self):
        if self.process and not messagebox.askyesno('Transcripción en curso','¿Cancelar la transcripción y cerrar?'):return
        if self.process:self.process.terminate()
        self.root.destroy()

if __name__=='__main__':
    App(tk.Tk())
    tk.mainloop()
