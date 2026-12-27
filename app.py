import ctypes
from ctypes import wintypes
from datetime import datetime
import json
import os
from pathlib import Path
import queue
import re
import subprocess
import sys
import threading
import tkinter as tk
from tkinter import ttk, filedialog, font, messagebox

VERSION = '0.4a'
HERE = Path(__file__).resolve().parent
FROZEN = getattr(sys, 'frozen', False)
if FROZEN:
    RUNTIME = Path(sys.executable).with_name('MotorTranscripcion.exe')
    ENGINE = [str(RUNTIME)]
    MISSING = 'No se encontró MotorTranscripcion.exe. Vuelve a copiar la carpeta completa de Transcriptor local.'
else:
    RUNTIME = HERE/'.venv/Scripts/python.exe'
    ENGINE = [str(RUNTIME), '-u', str(HERE/'worker.py')]
    MISSING = 'No se encontró el entorno del motor (.venv). Ejecuta scripts\\preparar_entorno.ps1. Consulta README.md.'

# Textos de los selectores y códigos estables que recibe el motor.
AUTO = 'Automático (recomendado)'
MODES = {AUTO: 'auto', 'CPU': 'cpu', 'GPU NVIDIA': 'gpu'}
MODE_HINTS = {
    'auto': 'Usa la tarjeta NVIDIA si es compatible y, si no, el procesador del equipo.',
    'cpu': 'Usa siempre el procesador del equipo. Funciona en todos, pero es más lento.',
    'gpu': 'Usa solo la tarjeta NVIDIA. Si no puede, te preguntará qué hacer.',
}
LANGUAGES = {'Español': 'es', 'Inglés': 'en', 'Detectar automáticamente': 'auto'}
DEVICES = {'cpu': 'CPU', 'cuda': 'GPU NVIDIA'}

# Con esta opción, el motor pide permiso antes de guardar y espera la respuesta.
CONFIRM, SAVE = '--confirmar-guardado', 'guardar'

# Fase del motor -> título y explicación. El motor nunca envía textos que dependan del idioma de Windows.
PHASES = {
    'inicio': ('Iniciando', 'Preparando el motor de transcripción.'),
    'preparacion': ('Comprobando el archivo', 'Se revisan el audio y la carpeta de destino.'),
    'carga': ('Cargando el modelo de voz', 'Puede tardar un poco, sobre todo la primera vez.'),
    'analisis': ('Analizando el audio', 'El texto aparecerá en unos momentos.'),
    'transcripcion': ('Transcribiendo', 'Puedes seguir usando el equipo mientras termina.'),
    'cambio_cpu': ('Empezando de nuevo con CPU', 'La GPU NVIDIA falló y se repite desde el principio con el procesador.'),
    'guardado': ('Guardando los resultados', 'Está terminando. Ya no se puede cancelar.'),
}
READY = ('Listo para empezar', 'Elige un archivo de audio o video y pulsa Transcribir.')
CHOSEN = 'Confirma la carpeta donde se guardará el texto y pulsa Transcribir.'
# Código de error -> título y campo que conviene corregir. La explicación llega del motor o de START_ERRORS.
ERROR_TITLES = {
    'origen': ('Elige un archivo de audio o video', 'source'),
    'entrada': ('No se pudo leer el archivo', 'source'),
    'sin_audio': ('El archivo no tiene audio', 'source'),
    'sin_voz': ('No se detectó voz', 'source'),
    'destino': ('No se puede guardar en esa carpeta', 'destination'),
    'guardado': ('No se pudieron guardar los resultados', 'destination'),
    'modelo': ('Falta el modelo de voz o está dañado', None),
    'componente': ('Falta un componente de la aplicación', None),
    'memoria': ('No hay memoria suficiente', None),
    'windows_bloqueo': ('Windows bloqueó el motor de transcripción', None),
    'motor_ausente': ('Falta el motor de transcripción', None),
    'motor_permisos': ('Windows no permitió abrir el motor', None),
    'motor_inicio': ('No se pudo iniciar el motor', None),
    'motor_detenido': ('El motor se detuvo de forma inesperada', None),
}
START_ERRORS = {
    'windows_bloqueo': 'El trabajo no llegó a iniciarse. Pide una versión autorizada al responsable de la aplicación. No es un problema de tu archivo ni de la tarjeta gráfica.',
    'motor_ausente': MISSING,
    'motor_permisos': 'El trabajo no llegó a iniciarse. Comprueba que puedes leer la carpeta de Transcriptor local o vuelve a copiarla completa.',
    'motor_inicio': 'El trabajo no llegó a iniciarse. Cierra otros programas y vuelve a intentarlo. Si continúa, avisa al responsable de la aplicación.',
}

HELP = [
    ('Cómo se usa', 'Elige un archivo, confirma la carpeta y pulsa Transcribir. Puedes cancelar en cualquier momento antes de que empiece el guardado.'),
    ('Qué archivos se crean', 'TXT: solo el texto. MD: el texto con marcas de tiempo. SRT: subtítulos para reproducir con el video. Los tres comparten nombre. Si ya existe, se añade un número y no se reemplaza nada.'),
    ('Dónde se guardan', 'En la carpeta que elijas. Al terminar, usa Abrir texto o Abrir carpeta.'),
    ('Privacidad', 'Todo se procesa en este equipo y nada se envía a internet. Si eliges una carpeta de OneDrive u otro servicio que se sincroniza, ese servicio puede subir los resultados.'),
    ('Procesamiento', 'Automático usa la tarjeta NVIDIA si es compatible y, si falla, empieza de nuevo con el procesador. CPU usa siempre el procesador. GPU NVIDIA usa solo la tarjeta y pregunta antes de cambiar.'),
    ('Si algo falla', 'Lee el mensaje de la ventana: explica qué ocurrió y qué puedes hacer. Tus opciones se conservan para volver a intentarlo. Si no cabe, pulsa Ver detalles.\n'
                      'Si Windows bloquea el motor, pide una versión autorizada al responsable de la aplicación.\n'
                      'Copiar diagnóstico copia un registro con fechas, códigos y dispositivo. No incluye nombres de archivos, rutas ni texto transcrito.'),
    ('Revisa el resultado', 'La transcripción es automática. Comprueba nombres propios, cifras y términos técnicos. Las voces no se identifican.'),
]

BACK, PANEL, INK, MUTED, LINE = '#f4f5f3', '#ffffff', '#202c29', '#55625d', '#c3ccc7'
GREEN, GREEN_DARK, RED, AMBER = '#176750', '#0d503c', '#9b2c1f', '#7a4b00'
# El motor añade esta frase y las rutas a un error de guardado que deja restos.
REMAINS = ' Pueden quedar archivos incompletos de este intento. Revísalos antes de borrarlos: '
NOTICE = 'Aviso: Pueden quedar archivos incompletos. Pulsa «Ver detalles» para consultar las rutas.\n'
KINDS = {'normal': INK, 'success': GREEN, 'error': RED}

def default_destination():
    # No se usa Documentos: OneDrive suele sincronizarla y subiría las transcripciones.
    return (Path.home() if FROZEN else HERE)/'Transcripciones'

def diagnostics_file():
    """Fuera de la carpeta del programa y de Git."""
    return Path(os.environ.get('LOCALAPPDATA') or Path.home())/'Transcriptor local'/'diagnostico.txt'

def record(**fields):
    """Añade una línea con códigos. Nunca recibe nombres de archivos, rutas, texto transcrito ni excepciones."""
    try:
        path = diagnostics_file()
        path.parent.mkdir(parents=True, exist_ok=True)
        lines = path.read_text(encoding='utf-8').splitlines()[-199:] if path.exists() else []
        values = ' '.join(f'{name}={value}' for name, value in fields.items() if value not in (None, ''))
        path.write_text('\n'.join([*lines, f'{datetime.now():%Y-%m-%d %H:%M:%S} version={VERSION} {values}'])+'\n', encoding='utf-8')
    except (OSError, ValueError):
        pass  # el diagnóstico nunca debe impedir una transcripción

def read_diagnostics():
    try:
        return diagnostics_file().read_text(encoding='utf-8')
    except (OSError, ValueError):
        return f'Transcriptor local {VERSION}. Sin registros.'

def classify_start(error):
    """Código estable de un fallo al lanzar el motor, por el número de Windows y no por su mensaje."""
    number = getattr(error, 'winerror', None)
    if number in (4551, 1260):  # directiva de Control de aplicaciones y directiva de restricción de software
        return 'windows_bloqueo', number
    if number in (2, 3) or isinstance(error, FileNotFoundError):
        return 'motor_ausente', number
    if number == 5 or isinstance(error, PermissionError):
        return 'motor_permisos', number
    return 'motor_inicio', number

def enable_dpi():
    """Sin esto, Windows amplía la ventana como una imagen borrosa cuando el escalado no es del 100 %."""
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except (AttributeError, OSError):
        pass

class MonitorInfo(ctypes.Structure):
    _fields_ = [('size', wintypes.DWORD), ('full', wintypes.RECT), ('work', wintypes.RECT), ('flags', wintypes.DWORD)]

def work_area(window=None):
    """Pantalla de esa ventana, o la principal, sin la barra de tareas: x, y, ancho y alto."""
    user, info = ctypes.WinDLL('user32'), MonitorInfo(size=ctypes.sizeof(MonitorInfo))
    user.MonitorFromWindow.restype = wintypes.HANDLE
    monitor = user.MonitorFromWindow(wintypes.HWND(window), 2 if window else 1)
    if not user.GetMonitorInfoW(wintypes.HANDLE(monitor), ctypes.byref(info)):
        return 0, 0, 1024, 720
    area = info.work
    return area.left, area.top, area.right-area.left, area.bottom-area.top

def icon(root):
    """Hoja verde con tres líneas de texto, dibujada aquí para no depender de otro archivo."""
    image = tk.PhotoImage(master=root, width=32, height=32)
    image.put(GREEN, to=(3, 1, 29, 31))
    for top, right in ((9, 24), (15, 24), (21, 18)):
        image.put('#ffffff', to=(8, top, right, top+3))
    return image

class App:
    note = ''  # explicación del motor sobre el dispositivo usado

    def __init__(self, root, area=None):
        self.root, self.process, self.events = root, None, queue.Queue()
        self.failure = self.job = self.files = self.device = self.phase = self.help = self.details = self.invalid = None
        self.cancelled = self.closing = self.saving = self.close_after = self.busy = False
        self.leftovers, self.scrolls, self.timer = [], (False, False), None
        self.scale = root.winfo_fpixels('1i')/96
        root.title('Transcriptor local')
        root.configure(bg=BACK)
        root.iconphoto(True, icon(root))
        self.style()
        self.build()
        self.clear()
        self.place(*(area or work_area()))
        self.show(*READY)
        root.protocol('WM_DELETE_WINDOW', self.close)
        root.bind('<F1>', lambda event: self.show_help())
        root.bind('<Destroy>', self.destroyed)
        self.timer = root.after(150, self.poll)
        self.source_button.focus_set()

    # --- Presentación -----------------------------------------------------------------------------------------------

    def px(self, value):
        return round(value*self.scale)

    def style(self):
        px = self.px
        for name in ('TkDefaultFont', 'TkTextFont', 'TkFixedFont', 'TkMenuFont'):
            font.nametofont(name, self.root).configure(family='Segoe UI', size=10)
        style = ttk.Style(self.root)
        style.theme_use('clam')
        style.configure('.', background=BACK, foreground=INK, bordercolor=LINE, lightcolor=PANEL, darkcolor=PANEL, focuscolor=GREEN)
        for name, back in (('', BACK), ('Panel.', PANEL)):
            style.configure(f'{name}TFrame', background=back)
            style.configure(f'{name}TLabel', background=back)
            style.configure(f'{name}Muted.TLabel', background=back, foreground=MUTED, font=('Segoe UI', 9))
            style.configure(f'{name}Bold.TLabel', background=back, font=('Segoe UI', 10, 'bold'))
        style.configure('Title.TLabel', font=('Segoe UI', 16, 'bold'))
        style.configure('State.TLabel', background=PANEL, font=('Segoe UI', 13, 'bold'))
        style.configure('TButton', background=PANEL, lightcolor=PANEL, darkcolor=PANEL, padding=(px(12), px(5)), relief='raised', borderwidth=1)
        style.map('TButton', background=[('disabled', '#eceeec'), ('pressed', '#dfe5e1'), ('active', '#eaf0ec')], foreground=[('disabled', '#737e79')],
                  bordercolor=[('disabled', '#dce1de'), ('focus', GREEN)], lightcolor=[('disabled', '#eceeec'), ('focus', GREEN)], darkcolor=[('disabled', '#eceeec'), ('focus', GREEN)])
        style.configure('Accent.TButton', background=GREEN, foreground='white', bordercolor=GREEN, lightcolor=GREEN, darkcolor=GREEN,
                        focuscolor='white', font=('Segoe UI', 10, 'bold'), padding=(px(14), px(7)))
        style.map('Accent.TButton', background=[('disabled', '#dfe5e1'), ('pressed', GREEN_DARK), ('active', GREEN_DARK)], foreground=[('disabled', '#66716c')],
                  bordercolor=[('disabled', '#dfe5e1'), ('focus', INK)], lightcolor=[('disabled', '#dfe5e1'), ('focus', INK)], darkcolor=[('disabled', '#dfe5e1'), ('focus', INK)])
        for name in ('TEntry', 'TCombobox'):
            style.configure(name, fieldbackground=PANEL, background=PANEL, bordercolor=LINE, lightcolor=PANEL, darkcolor=PANEL, padding=px(5), arrowsize=px(13))
            style.map(name, fieldbackground=[('disabled', '#eceeec'), ('readonly', PANEL)], background=[('disabled', '#eceeec')], foreground=[('disabled', MUTED)], bordercolor=[('focus', GREEN)],
                      lightcolor=[('focus', GREEN)], darkcolor=[('focus', GREEN)], selectbackground=[('readonly', '!focus', PANEL), ('readonly', '#dcebe4')], selectforeground=[('readonly', INK)])
        style.map('TEntry', fieldbackground=[('readonly', '#eceeec')])
        style.configure('Wrong.TEntry', bordercolor=RED, lightcolor=RED, darkcolor=RED)
        style.map('Wrong.TEntry', bordercolor=[('focus', RED)], lightcolor=[('focus', RED)], darkcolor=[('focus', RED)])
        style.configure('TProgressbar', background=GREEN, lightcolor=GREEN, darkcolor=GREEN, bordercolor='#dce3de', troughcolor='#dce3de', thickness=px(10))
        for name in ('Vertical.TScrollbar', 'Horizontal.TScrollbar'):
            style.configure(name, background='#d5dcd8', troughcolor=BACK, bordercolor=BACK, lightcolor='#d5dcd8', darkcolor='#d5dcd8', arrowsize=px(13))
        self.root.option_add('*TCombobox*Listbox.selectBackground', GREEN)
        self.root.option_add('*TCombobox*Listbox.selectForeground', 'white')
        self.root.bind_class('TButton', '<Return>', lambda event: event.widget.invoke())

    def build(self):
        px = self.px
        # Si la pantalla es menor que el contenido, aparecen barras de desplazamiento y nada queda fuera de alcance.
        self.canvas = tk.Canvas(self.root, bg=BACK, highlightthickness=0, borderwidth=0)
        self.bars = [ttk.Scrollbar(self.root, orient='vertical', command=self.canvas.yview, takefocus=0),
                     ttk.Scrollbar(self.root, orient='horizontal', command=self.canvas.xview, takefocus=0)]
        self.canvas.configure(yscrollcommand=self.bars[0].set, xscrollcommand=self.bars[1].set)
        self.canvas.grid(row=0, column=0, sticky='nsew')
        self.root.rowconfigure(0, weight=1)
        self.root.columnconfigure(0, weight=1)
        page = self.page = ttk.Frame(self.canvas, padding=(px(20), px(12), px(20), px(10)))
        self.canvas.create_window(0, 0, window=page, anchor='nw', tags='page')
        self.root.bind('<Configure>', lambda event: self.fit() if event.widget is self.root else None)
        self.root.bind('<FocusIn>', self.reveal)
        page.columnconfigure(1, weight=1)
        page.rowconfigure(1, weight=1)

        header = self.header = ttk.Frame(page)
        header.grid(row=0, column=0, columnspan=2, sticky='ew', pady=(0, px(10)))
        ttk.Label(header, text='Transcriptor local', style='Title.TLabel').pack(side='left')
        ttk.Label(header, text='Convierte audio y video en texto sin salir de este equipo.', style='Muted.TLabel').pack(side='left', padx=px(14), pady=(px(6), 0))

        form = ttk.Frame(page, width=px(300))
        form.grid(row=1, column=0, sticky='nsw', padx=(0, px(18)))
        form.columnconfigure(0, weight=1, minsize=px(210))
        self.source, self.destination = tk.StringVar(self.root), tk.StringVar(self.root, value=str(default_destination()))
        self.language, self.mode = tk.StringVar(self.root, value='Español'), tk.StringVar(self.root, value=AUTO)
        # Antes de crear los campos: Tk avisa primero al último en llegar, y así cada campo ya tiene su texto nuevo.
        self.source.trace_add('write', lambda *_: self.describe_source())
        self.destination.trace_add('write', lambda *_: self.describe_destination())
        self.source_entry, self.source_button = self.field(form, 0, 'Archivo de audio o video', self.source, 'Elegir archivo…', self.choose_source)
        self.source_name = ttk.Label(form, style='Muted.TLabel', wraplength=px(320))
        self.source_name.grid(row=2, column=0, columnspan=2, sticky='w', pady=(px(2), px(7)))
        self.destination_entry, self.destination_button = self.field(form, 3, 'Guardar en', self.destination, 'Elegir carpeta…', self.choose_destination)
        self.language_box = self.selector(form, 5, 'Idioma del audio', self.language, LANGUAGES)
        self.mode_box = self.selector(form, 7, 'Procesamiento', self.mode, MODES)
        self.mode_hint = ttk.Label(form, style='Muted.TLabel', wraplength=px(320))
        self.mode_hint.grid(row=9, column=0, columnspan=2, sticky='w', pady=(px(3), 0))
        actions = ttk.Frame(form)
        actions.grid(row=10, column=0, columnspan=2, sticky='ew', pady=(px(12), 0))
        actions.columnconfigure(0, weight=1)
        self.start_button = ttk.Button(actions, text='Transcribir', style='Accent.TButton', command=self.start)
        self.start_button.grid(row=0, column=0, sticky='ew')
        self.cancel_button = ttk.Button(actions, text='Cancelar', command=self.cancel, state='disabled')
        self.cancel_button.grid(row=0, column=1, sticky='ns', padx=(px(8), 0))

        work = ttk.Frame(page)
        work.grid(row=1, column=1, sticky='nsew')
        work.columnconfigure(0, weight=1)
        work.rowconfigure(2, weight=1)
        card = tk.Frame(work, bg=PANEL, highlightthickness=1, highlightbackground=LINE)
        card.grid(row=0, column=0, sticky='ew')
        inner = ttk.Frame(card, style='Panel.TFrame', padding=(px(14), px(9), px(14), px(11)))
        inner.pack(fill='both', expand=True)
        inner.columnconfigure(0, weight=1)
        self.status, self.percent, self.task = tk.StringVar(self.root), tk.StringVar(self.root), tk.StringVar(self.root)
        self.title_label = ttk.Label(inner, textvariable=self.status, style='State.TLabel', width=1)  # el texto se ajusta al ancho, no al revés
        self.title_label.grid(row=0, column=0, sticky='ew')
        ttk.Label(inner, textvariable=self.percent, style='State.TLabel').grid(row=0, column=1, sticky='e')
        self.task_label = ttk.Label(inner, textvariable=self.task, style='Panel.Muted.TLabel', width=1)
        self.task_label.grid(row=1, column=0, columnspan=2, sticky='ew')
        self.detail = tk.Text(inner, wrap='word', height=1, width=20, bg=PANEL, fg=INK, relief='flat', borderwidth=0, highlightthickness=0, padx=px(2), pady=px(3), state='disabled', takefocus=0)
        self.detail.grid(row=2, column=0, columnspan=2, sticky='ew')
        foot = ttk.Frame(inner, style='Panel.TFrame')
        foot.grid(row=3, column=0, columnspan=2, sticky='ew', pady=(px(5), 0))
        foot.columnconfigure(0, weight=1)
        self.progress = ttk.Progressbar(foot, mode='determinate')
        self.progress.grid(row=0, column=0, sticky='ew')
        self.details_button = ttk.Button(foot, text='Ver detalles', command=self.show_details)
        self.details_button.grid(row=0, column=1, padx=(px(12), 0))
        self.details_button.grid_remove()  # solo aparece si hay restos o el mensaje no cabe
        self.detail.tag_configure('notice', font=('Segoe UI', 10, 'bold'), foreground=AMBER)

        ttk.Label(work, text='Vista previa', style='Bold.TLabel').grid(row=1, column=0, sticky='w', pady=(px(9), px(4)))
        paper = tk.Frame(work, bg=PANEL, highlightthickness=1, highlightbackground=LINE)
        paper.grid(row=2, column=0, sticky='nsew')
        paper.columnconfigure(0, weight=1)
        paper.rowconfigure(0, weight=1)
        self.preview = tk.Text(paper, wrap='word', width=30, height=4, bg=PANEL, fg=INK, relief='flat', borderwidth=0, padx=px(12), pady=px(8), spacing3=px(3),
                               highlightthickness=px(1), highlightbackground=PANEL, highlightcolor=GREEN, state='disabled', takefocus=1)
        self.preview.grid(row=0, column=0, sticky='nsew')
        scroll = ttk.Scrollbar(paper, command=self.preview.yview, takefocus=0)
        scroll.grid(row=0, column=1, sticky='ns')
        self.follow, size = True, [None]
        def scrolled(first, last):
            scroll.set(first, last)
            if size[0] == (self.preview.winfo_width(), self.preview.winfo_height()):
                self.follow = float(last) > 0.999  # solo cuenta el desplazamiento de la persona, no un cambio de tamaño
        def resized(event):
            size[0] = event.width, event.height
            if self.follow:
                self.preview.see('end')
        self.preview.configure(yscrollcommand=scrolled)
        self.preview.bind('<Configure>', resized)
        self.placeholder = tk.Label(paper, text='El texto aparecerá aquí a medida que se reconozca.', bg=PANEL, fg=MUTED)
        for text in (self.detail, self.preview):
            self.readable(text)
        results = ttk.Frame(work)
        results.grid(row=3, column=0, sticky='ew', pady=(px(9), 0))
        self.text_button = ttk.Button(results, text='Abrir texto', command=self.open_text, state='disabled')
        self.text_button.pack(side='left')
        self.folder_button = ttk.Button(results, text='Abrir carpeta', command=self.open_folder, state='disabled')
        self.folder_button.pack(side='left', padx=px(8))
        self.help_button = ttk.Button(results, text='Ayuda', command=self.show_help)
        self.help_button.pack(side='right')

        ttk.Label(page, text='Revisa los nombres propios y los términos técnicos. Las voces de los hablantes no se identifican.',
                  style='Muted.TLabel').grid(row=2, column=0, columnspan=2, sticky='w', pady=(px(8), 0))
        self.mode.trace_add('write', lambda *_: self.mode_hint.configure(text=MODE_HINTS[MODES[self.mode.get()]]))
        self.mode_hint.configure(text=MODE_HINTS['auto'])
        self.describe_source()

    def field(self, parent, row, label, var, text, command):
        ttk.Label(parent, text=label, style='Bold.TLabel').grid(row=row, column=0, columnspan=2, sticky='w', pady=(0, self.px(3)))
        entry = ttk.Entry(parent, textvariable=var, width=24)
        entry.grid(row=row+1, column=0, sticky='nsew')
        button = ttk.Button(parent, text=text, command=command)
        button.grid(row=row+1, column=1, sticky='nsew', padx=(self.px(8), 0))
        return entry, button

    def selector(self, parent, row, label, var, values):
        ttk.Label(parent, text=label, style='Bold.TLabel').grid(row=row, column=0, columnspan=2, sticky='w', pady=(self.px(8), self.px(3)))
        box = ttk.Combobox(parent, textvariable=var, values=list(values), state='readonly')
        box.grid(row=row+1, column=0, columnspan=2, sticky='ew')
        return box

    def readable(self, text):
        """Texto de solo lectura que se puede seleccionar y copiar con el ratón o el teclado."""
        def select_all(event=None):
            text.tag_add('sel', '1.0', 'end-1c')
            return 'break'
        menu = tk.Menu(text, tearoff=0)
        menu.add_command(label='Copiar', command=lambda: text.event_generate('<<Copy>>'))
        menu.add_command(label='Seleccionar todo', command=select_all)
        text.configure(selectbackground='#cfe3da', selectforeground=INK, inactiveselectbackground='#cfe3da')
        text.bind('<Button-1>', lambda event: text.focus_set())
        text.bind('<Button-3>', lambda event: (text.focus_set(), menu.tk_popup(event.x_root, event.y_root)))
        text.bind('<Control-a>', select_all)

    def place(self, x, y, width, height):
        """Tamaño inicial según el área útil. Se descuentan los bordes y la barra de título."""
        px, frame = self.px, self.px(32)
        self.root.minsize(min(px(800), width-px(8)), min(px(360), height-frame-px(8)))
        w, h = min(px(1040), width-px(8)), min(px(680), height-frame-px(8))
        self.root.geometry(f'{w}x{h}+{x+(width-w)//2}+{y+max(0, (height-h-frame)//2)}')
        self.size = w, h

    def fit(self):
        """Ajusta la altura de la explicación y reparte el espacio. Solo desplaza si el contenido no cabe."""
        width, height = self.root.winfo_width(), self.root.winfo_height()
        if width <= 1:  # todavía sin dibujar
            width, height = self.size
        bar = self.px(16)
        needed_w = self.page.winfo_reqwidth()
        # En pantallas bajas se retira el encabezado antes de recurrir al desplazamiento: el nombre sigue en la barra de título.
        header = self.header.winfo_reqheight()+self.px(10)
        shown = bool(self.header.winfo_manager())
        fits = self.page.winfo_reqheight()+(0 if shown else header) <= height
        if fits != shown:
            self.header.grid() if fits else self.header.grid_remove()
            self.root.update_idletasks()
        limit = 6
        for _ in range(8):
            needed_h = self.page.winfo_reqheight()
            tall = needed_h > height
            wide = needed_w > width-(bar if tall else 0)
            tall = needed_h > height-(bar if wide else 0)
            w, h = max(needed_w, width-(bar if tall else 0)), max(needed_h, height-(bar if wide else 0))
            self.canvas.itemconfigure('page', width=w, height=h)
            self.canvas.configure(scrollregion=(0, 0, w, h))
            self.root.update_idletasks()
            room = max(1, self.detail.winfo_width())
            self.title_label.configure(wraplength=max(1, room-self.px(70)))  # junto al porcentaje
            self.task_label.configure(wraplength=room)
            total = 1+(self.detail.count('1.0', 'end-1c', 'displaylines', return_ints=True) or 0)
            if tall and limit > 3:
                limit -= 1  # en pantallas bajas el mensaje cede sitio: lo que falte está en «Ver detalles»
            lines, more = min(limit, total), bool(total > limit or self.leftovers)
            if lines == int(self.detail['height']) and more == bool(self.details_button.winfo_manager()):
                break
            self.detail.configure(height=lines)
            self.details_button.grid() if more else self.details_button.grid_remove()
            self.root.update_idletasks()
        self.bars[0].grid(row=0, column=1, sticky='ns') if tall else self.bars[0].grid_remove()
        self.bars[1].grid(row=1, column=0, sticky='ew') if wide else self.bars[1].grid_remove()
        self.scrolls = tall, wide

    def reveal(self, event):
        """Con desplazamiento, acerca a la vista el control que recibe el foco."""
        if not isinstance(event.widget, tk.Misc) or not any(self.scrolls) or not str(event.widget).startswith(str(self.page)):
            return
        for view, start, size, visible, total in (
                (self.canvas.yview_moveto, event.widget.winfo_rooty()-self.page.winfo_rooty(), event.widget.winfo_height(), self.canvas.winfo_height(), self.page.winfo_height()),
                (self.canvas.xview_moveto, event.widget.winfo_rootx()-self.page.winfo_rootx(), event.widget.winfo_width(), self.canvas.winfo_width(), self.page.winfo_width())):
            offset = self.canvas.canvasy(0) if view == self.canvas.yview_moveto else self.canvas.canvasx(0)
            if start < offset or start+size > offset+visible:
                view(max(0, start-self.px(30))/total)

    def show(self, title, detail='', kind='normal', bar=0):
        """Único lugar que cambia el estado visible. bar: un porcentaje, o None si no se puede estimar."""
        self.status.set(title)
        self.title_label.configure(foreground=KINDS[kind])
        self.detail.configure(state='normal')
        self.detail.delete('1.0', 'end')
        if self.leftovers:  # el aviso va primero para que se vea siempre; las rutas, al final
            self.detail.insert('end', NOTICE, 'notice')
            detail += '\n'+remains(self.leftovers)
        self.detail.insert('end', detail)
        self.detail.configure(state='disabled')
        self.set_progress(bar)
        self.task_label.grid() if self.task.get() else self.task_label.grid_remove()
        self.fit()

    def set_progress(self, value):
        self.busy = value is None
        self.progress.configure(mode='indeterminate' if self.busy else 'determinate', value=0 if self.busy else value)
        self.percent.set(f'{int(value)} %' if value else '')
        name = self.status.get()
        self.root.title(f'{int(value)} % · {name} · Transcriptor local' if value else f'{name} · Transcriptor local' if self.job else 'Transcriptor local')

    def describe_task(self):
        """Archivo y ajustes del trabajo en marcha, que no cambian aunque se toquen los campos."""
        source, _, language, mode = self.job
        names = [next(name for name, code in values.items() if code == value) for values, value in ((LANGUAGES, language), (MODES, mode))]
        used = f'usando {DEVICES[self.device]}' if self.device else names[1].partition(' (')[0]
        self.task.set(f'{shorten(Path(source).name)}  ·  {names[0]}  ·  {used}')

    def describe_source(self):
        self.source_entry.configure(style='TEntry')
        name = Path(self.source.get().strip().strip('"')).name
        self.source_name.configure(text=f'Archivo: {shorten(name, 90)}' if name else 'Ningún archivo elegido.')
        self.source_entry.xview_moveto(1)
        self.corrected('source')

    def describe_destination(self):
        self.destination_entry.configure(style='TEntry')
        self.destination_entry.xview_moveto(1)
        self.corrected('destination')

    def corrected(self, field):
        """Al cambiar un campo solo se retira su propia validación. Los errores del motor y los resultados se conservan."""
        if self.status.get() == READY[0] or self.invalid == field:
            self.invalid = None
            self.show(READY[0], CHOSEN if self.source.get().strip() else READY[1])

    # --- Elección y validación --------------------------------------------------------------------------------------

    def choose_source(self):
        path = filedialog.askopenfilename(parent=self.root, title='Elegir archivo de audio o video', filetypes=[('Audio y video', '*.mp4 *.mkv *.mov *.avi *.webm *.mp3 *.wav *.m4a *.aac *.flac *.ogg'), ('Todos los archivos', '*.*')])
        if path:
            self.source.set(str(Path(path)))
            self.start_button.focus_set()

    def choose_destination(self):
        path = filedialog.askdirectory(parent=self.root, title='Elegir carpeta para guardar', initialdir=self.destination.get() if Path(self.destination.get()).is_dir() else None)
        if path:
            self.destination.set(str(Path(path)))

    def start(self):
        if self.process:
            return
        self.reset()
        self.phase = 'validacion'
        source, target = (value.get().strip().strip('"') for value in (self.source, self.destination))
        if not source or not Path(source).is_file():
            self.fail('origen', 'El archivo no existe o no está disponible. Elige otro.' if source else 'Todavía no has elegido ningún archivo.')
        elif not Path(target).is_absolute():
            self.fail('destino', 'Elige la carpeta donde se guardarán las transcripciones.')
        elif Path(target).exists() and not Path(target).is_dir():
            self.fail('destino', 'La ruta indicada es un archivo, no una carpeta. Elige una carpeta.')
        else:
            self.launch((source, target, LANGUAGES[self.language.get()], MODES[self.mode.get()]))

    # --- Trabajo ----------------------------------------------------------------------------------------------------

    def reset(self):
        """Olvida el trabajo anterior y vacía su vista previa. Sus archivos siguen en el disco."""
        self.job = self.files = self.failure = self.device = self.invalid = None
        self.note, self.leftovers = '', []
        self.task.set('')
        for entry in (self.source_entry, self.destination_entry):
            entry.configure(style='TEntry')
        self.clear()

    def launch(self, job):
        # El trabajo queda fijado aquí: cambiar los selectores después no lo afecta.
        self.reset()
        self.job, self.phase = job, 'inicio'
        self.cancelled = self.saving = self.close_after = False
        self.events = queue.Queue()  # los eventos atrasados del intento anterior quedan en su propia cola
        self.controls(working=True)
        self.describe_task()
        self.show(*PHASES['inicio'], bar=None)
        try:
            if not RUNTIME.is_file():
                raise FileNotFoundError(2, 'motor ausente')
            self.process = subprocess.Popen([*ENGINE, *job, CONFIRM], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding='utf-8', errors='replace', creationflags=subprocess.CREATE_NO_WINDOW)
        except Exception as error:
            code, number = classify_start(error)
            self.finish()
            self.fail(code, START_ERRORS[code], number)
            return
        threading.Thread(target=self.read, args=(self.process, self.events), daemon=True).start()

    def controls(self, working):
        """Durante un trabajo, los campos se pueden leer y copiar, pero no cambiar."""
        for entry in (self.source_entry, self.destination_entry):
            entry.configure(state='readonly' if working else 'normal')
        for box in (self.language_box, self.mode_box):
            box.configure(state='disabled' if working else 'readonly')
        for button in (self.source_button, self.destination_button, self.start_button):
            button.configure(state='disabled' if working else 'normal')
        self.cancel_button.configure(state='normal' if working else 'disabled')
        for button in (self.text_button, self.folder_button):
            button.configure(state='normal' if self.files and not working else 'disabled')

    def clear(self):
        self.preview.configure(state='normal')
        self.preview.delete('1.0', 'end')
        self.follow = True
        self.preview.configure(state='disabled')
        self.placeholder.place(relx=0.5, rely=0.5, anchor='center')

    def read(self, process, events=None):
        errors, events = [], events or self.events
        with process.stdout, process.stderr:
            drain = threading.Thread(target=lambda: errors.append(process.stderr.read()), daemon=True)
            drain.start()
            for line in process.stdout:
                try:
                    events.put(json.loads(line))
                except ValueError:
                    pass
            code = process.wait()
            drain.join()
        if process.stdin:
            try:
                process.stdin.close()
            except OSError:
                pass
        events.put({'exit': code, 'details': ''.join(errors)[-1800:]})

    def poll(self):
        # Un único temporizador atiende los eventos y mueve la barra cuando no hay avance que estimar.
        self.timer = self.root.after(40 if self.busy else 150, self.poll)
        if self.busy:
            self.progress.step(1.5)
        while not self.closing:
            try:
                event = self.events.get_nowait()
            except queue.Empty:
                return
            self.handle(event)

    def destroyed(self, event):
        # Tk conserva los temporizadores de una ventana destruida: hay que retirarlo.
        if event.widget is self.root and self.timer:
            self.closing = True
            self.root.after_cancel(self.timer)
            self.timer = None

    def handle(self, event):
        if 'exit' in event:
            self.ended(event)
            return
        if self.cancelled:
            return
        if event.get('saving'):
            self.allow_saving()
        if event.get('restart'):
            self.clear()
            self.device = None
            record(resultado='cambio_cpu', motivo=event.get('reason'))
        if 'note' in event:
            self.note = event['note']
        if 'device' in event:
            self.device = event['device']
            self.describe_task()
        if event.get('phase') in PHASES:
            self.phase = event['phase']
            title, detail = PHASES[self.phase]
            self.describe_task()
            self.show(title, f'{detail} {self.note}'.strip(), bar=None)
        if 'progress' in event and not event.get('restart') and 'done' not in event:
            self.set_progress(event['progress'])
        if 'text' in event:
            self.add_text(event['text'])
        if 'done' in event:
            self.files = event['files']
            self.leftovers = event['leftovers']
        if 'error' in event:
            self.failure = event

    def add_text(self, line):
        """Sigue el texto nuevo solo si ya se estaba viendo el final."""
        self.placeholder.place_forget()
        self.preview.configure(state='normal')
        self.preview.insert('end', line if self.preview.compare('end-1c', '==', '1.0') else '\n'+line)
        self.preview.configure(state='disabled')
        if self.follow:
            self.preview.see('end')

    def ended(self, event):
        """El proceso ya terminó: solo aquí se decide qué mostrar o si se ofrece otro intento."""
        self.finish()
        if self.files:
            record(resultado='correcto', solicitado=self.job[3], dispositivo=self.device, restos=len(self.leftovers) or None)
            stay = bool(self.close_after and self.leftovers)
            self.show_saved('La ventana sigue abierta para que puedas revisar el aviso.' if stay else '')
            if self.close_after and not stay:
                self.root.destroy()
            elif self.root.focus_get() in (None, self.cancel_button, self.start_button):
                (self.details_button if self.leftovers else self.text_button).focus_set()
            self.close_after = False
        elif self.cancelled:
            record(resultado='cancelado', fase=self.phase, solicitado=self.job[3], dispositivo=self.device)
            self.show('Transcripción cancelada', 'No se guardó ningún archivo. Puedes cambiar las opciones y volver a empezar.')
        elif self.failure:
            offer = self.failure.get('retry') == 'cpu' and self.job[3] == 'gpu'
            self.fail(self.failure['code'], self.failure['error'])
            if offer:
                self.offer_cpu(self.failure['error'])
        else:
            self.fail('motor_detenido', 'No se guardó ningún archivo. Vuelve a intentarlo o elige otro procesamiento.', event['exit'])

    def show_saved(self, problem=''):
        """Resultado guardado. Un problema posterior se añade, sin ocultar el éxito, el nombre final ni los avisos."""
        path = Path(self.files['txt'])
        saved = f'Se guardaron los archivos TXT, MD y SRT con el nombre «{path.stem}» en:\n{path.parent}'
        self.show('Transcripción terminada', '\n'.join(filter(None, [problem, saved, self.note])), 'success', 100)

    def fail(self, code, explanation, number=None):
        """Deja un aviso persistente en la ventana y la prepara para corregir y reintentar."""
        explanation, _, paths = explanation.partition(REMAINS)
        self.leftovers = re.split(r', (?=[A-Za-z]:[\\/]|\\\\)', paths.removesuffix('.')) if paths else []
        self.files = None
        self.close_after = False
        self.controls(working=False)
        default = 'La GPU NVIDIA no pudo completar el trabajo' if code.startswith('gpu_') else 'No se completó la transcripción'
        title, field = ERROR_TITLES.get(code, (default, None))
        self.invalid = field if self.phase == 'validacion' else None
        technical = f'Detalles: código {number or code} · fase {self.phase} · versión {VERSION}'
        record(resultado=code, numero=number, fase=self.phase, solicitado=self.job[3] if self.job else None, dispositivo=self.device, restos=len(self.leftovers) or None)
        self.show(title, f'{explanation}\n{technical}', 'error')
        if field:
            entry = {'source': self.source_entry, 'destination': self.destination_entry}[field]
            entry.configure(style='Wrong.TEntry')
            entry.focus_set()
        else:
            self.start_button.focus_set()

    def offer_cpu(self, reason):
        dialog, box = self.window('GPU NVIDIA no disponible')
        ttk.Label(box, text=reason, wraplength=self.px(420)).pack(anchor='w')
        ttk.Label(box, text='Puedes procesar el mismo archivo con CPU. Tardará más y empezará desde el principio.', wraplength=self.px(420)).pack(anchor='w', pady=(self.px(8), self.px(16)))
        def accept():
            dialog.destroy()
            self.launch((*self.job[:3], 'cpu'))
        # Se crean en el orden del tabulador y se colocan de derecha a izquierda.
        retry = ttk.Button(box, text='Reintentar con CPU', style='Accent.TButton', command=accept)
        cancel = ttk.Button(box, text='Ahora no', command=dialog.destroy)
        cancel.pack(side='right', fill='y')
        retry.pack(side='right', padx=self.px(8))
        self.present(dialog, retry)
        self.offer = dialog, retry, cancel

    def window(self, title):
        dialog = tk.Toplevel(self.root, bg=BACK)
        dialog.withdraw()
        dialog.title(title)
        dialog.transient(self.root)
        dialog.bind('<Escape>', lambda event: dialog.destroy())
        box = ttk.Frame(dialog, padding=self.px(20))
        box.pack(fill='both', expand=True)
        return dialog, box

    def present(self, dialog, focus, modal=True):
        """Centra el cuadro sobre la ventana, sin salirse del escritorio."""
        dialog.update_idletasks()
        x, y, width, height = work_area(self.root.winfo_id())
        w, h = dialog.winfo_reqwidth(), dialog.winfo_reqheight()
        left = self.root.winfo_rootx()+(self.root.winfo_width()-w)//2
        top = self.root.winfo_rooty()+(self.root.winfo_height()-h)//2
        dialog.geometry(f'+{max(x, min(left, x+width-w))}+{max(y, min(top, y+height-h-self.px(40)))}')
        def shown(event):
            if event.widget is dialog:
                if modal:
                    dialog.grab_set()
                focus.focus_force()
        dialog.bind('<Map>', shown)
        dialog.deiconify()

    def show_help(self):
        if self.help and self.help.winfo_exists():
            self.help.lift()
            self.help.focus_force()
            return
        def fill(text):
            text.tag_configure('title', font=('Segoe UI', 10, 'bold'), foreground=GREEN, spacing1=self.px(7), spacing3=self.px(2))
            for title, body in HELP:
                text.insert('end', title+'\n', 'title', body+'\n')
            text.insert('end', f'\nVersión {VERSION}')
        self.help = self.reader('Ayuda · Transcriptor local', fill, 'Copiar diagnóstico', read_diagnostics, 'Diagnóstico copiado')

    def show_details(self):
        """El estado completo, sin límite de líneas. Bloquea la ventana para que no quede desactualizado."""
        content = '\n'.join(filter(None, [self.status.get(), self.task.get(), self.detail.get('1.0', 'end-1c').replace(NOTICE, '')]))
        self.details = self.reader('Detalles · Transcriptor local', lambda text: text.insert('end', content), 'Copiar detalles', lambda: content, 'Detalles copiados', modal=True)

    def reader(self, title, fill, action, content, done, modal=False):
        """Cuadro con texto largo que se puede recorrer, seleccionar y copiar con el teclado o el ratón."""
        dialog, box = self.window(title)
        rows = max(8, min(24, int((work_area(self.root.winfo_id())[3]/self.scale-170)/21)))
        text = tk.Text(box, wrap='word', width=66, height=rows, bg=PANEL, fg=INK, relief='flat', padx=self.px(14), pady=self.px(10),
                       highlightthickness=1, highlightbackground=LINE, highlightcolor=GREEN, takefocus=1)
        fill(text)
        text.configure(state='disabled')
        self.readable(text)
        buttons = ttk.Frame(box)
        buttons.pack(side='bottom', fill='x', pady=(self.px(12), 0))
        scroll = ttk.Scrollbar(box, command=text.yview, takefocus=0)
        text.configure(yscrollcommand=scroll.set)
        scroll.pack(side='right', fill='y')
        text.pack(side='left', fill='both', expand=True)
        def copied():
            self.root.clipboard_clear()
            self.root.clipboard_append(content())
            copy.configure(text=done)
        copy = ttk.Button(buttons, text=action, command=copied)
        copy.pack(side='left')
        close = ttk.Button(buttons, text='Cerrar', command=dialog.destroy)
        close.pack(side='right')
        dialog.reader = text, copy
        self.present(dialog, close, modal)
        return dialog

    def allow_saving(self):
        """Único punto en que se decide entre cancelar y guardar. Desde aquí no se interrumpe al motor."""
        self.saving = True
        self.cancel_button.configure(state='disabled')
        try:
            self.process.stdin.write(SAVE+'\n')
            self.process.stdin.flush()
        except (OSError, ValueError):
            pass  # el motor ya terminó: su salida dirá por qué

    def finish(self):
        self.process = None
        self.saving = False
        self.controls(working=False)

    def cancel(self):
        if self.process and not self.cancelled and not self.saving:
            self.cancelled = True
            self.process.terminate()
            self.cancel_button.configure(state='disabled')
            self.show('Cancelando', 'Deteniendo el trabajo.', bar=None)

    # --- Resultados -------------------------------------------------------------------------------------------------

    def open_text(self):
        if self.files:
            path = Path(self.files['txt'])
            try:
                if not path.is_file():
                    raise FileNotFoundError(path)
                os.startfile(path)
            except OSError:
                self.show_saved(f'No se pudo abrir el texto. Puede que se haya movido o que Windows no tenga un programa para abrirlo. Se guardó como:\n{path}')

    def open_folder(self):
        if self.files:
            path = Path(self.files['txt'])
            try:
                if path.is_file():
                    subprocess.Popen(f'explorer /select,"{path}"')  # muestra la carpeta con el archivo seleccionado
                else:
                    os.startfile(path.parent)
            except OSError:
                self.show_saved('No se pudo abrir la carpeta. Puede que se haya movido.')

    def close(self):
        if self.process and self.saving:
            self.close_after = True
            self.show(PHASES['guardado'][0], 'La ventana se cerrará al terminar.', bar=None)
            return
        if self.process:
            self.closing = True  # mientras se pregunta no se abren otros diálogos ni se inicia otro intento
            self.closing = messagebox.askyesno('Transcripción en curso', '¿Cancelar la transcripción y cerrar?\n\nNo se guardará ningún archivo.', parent=self.root)
            if not self.closing:
                return
            self.cancelled = True
            self.process.terminate()
        self.root.destroy()

def shorten(name, limit=48):
    """Recorta por el centro para conservar el principio y la extensión."""
    return name if len(name) <= limit else f'{name[:limit//2]}…{name[-(limit//2-1):]}'

def remains(leftovers):
    return '\n'.join(['Archivos incompletos de este intento. Revísalos antes de borrarlos:', *leftovers])

def main():
    enable_dpi()
    root = tk.Tk()
    App(root)
    root.mainloop()

if __name__ == '__main__':
    main()
