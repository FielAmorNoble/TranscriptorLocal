# Dos ejecutables en una carpeta, con recursos compartidos en _internal:
#   TranscriptorLocal.exe    ventana, sin consola
#   MotorTranscripcion.exe   motor con salida estándar; la ventana lo lanza oculto
# Se invoca desde scripts/compilar.ps1, que antes verifica versiones y modelo.
import sys
from pathlib import Path
from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs

ROOT = Path(SPECPATH).parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT))
import worker

SITE = Path(sys.prefix) / 'Lib/site-packages'
# Únicas DLL de NVIDIA que carga el motor con Whisper. cuDNN y nvrtc no se usan.
GPU_FILES = ('nvidia/cublas/bin/cublas64_12.dll', 'nvidia/cublas/bin/cublasLt64_12.dll')
UNUSED = ['pip', 'setuptools', 'wheel', 'pytest', 'IPython', 'matplotlib', 'PIL', 'torch', 'transformers', 'pandas', 'scipy']

window = Analysis([str(ROOT / 'app.py')], excludes=UNUSED + ['numpy'], noarchive=False)
engine = Analysis(
    [str(ROOT / 'worker.py')],
    binaries=collect_dynamic_libs('ctranslate2'),
    datas=collect_data_files('faster_whisper', includes=['assets/*.onnx']),
    excludes=UNUSED + ['tkinter'],
    noarchive=False,
)
# Windows 10 y 11 ya incluyen UCRT.
for analysis in (window, engine):
    analysis.binaries = [item for item in analysis.binaries if not item[0].lower().startswith(('api-ms-win-', 'ucrtbase'))]
# Tras el análisis, para conservar la estructura y no duplicar bibliotecas en la raíz.
engine.datas += [(name, str(SITE / name), 'DATA') for name in GPU_FILES]
engine.datas += [(f'models/faster-whisper-medium/{name}', str(worker.model_dir() / name), 'DATA') for name in worker.MODEL_FILES]

COMMON = dict(exclude_binaries=True, debug=False, strip=False, upx=False)
window_exe = EXE(PYZ(window.pure), window.scripts, name='TranscriptorLocal', console=False, **COMMON)
engine_exe = EXE(PYZ(engine.pure), engine.scripts, name='MotorTranscripcion', console=True, **COMMON)
COLLECT(window_exe, window.binaries, window.datas, engine_exe, engine.binaries, engine.datas,
        name='TranscriptorLocal', strip=False, upx=False)
