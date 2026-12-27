"""Motor de desarrollo con fallos simulados. No forma parte de la distribución.

  python motor_simulado.py <escenario> <origen> <destino> <idioma> <modo>

Ejecuta worker.main() con dobles de CTranslate2 y faster-whisper. Los escenarios que empiezan por real_ usan el modelo
y la GPU auténticos y solo inyectan la excepción a mitad de la transcripción.
"""
import sys
import time
import types
import weakref
from pathlib import Path

sys.dont_write_bytecode = True
sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[1])]
import ganchos
import worker

OOM = 'CUDA failed with error out of memory'
# Mensajes auténticos de CTranslate2, salvo los que indican otra cosa. (momento, excepción) en GPU.
GPU_ERRORS = {
    'dependencia': ('inicio', RuntimeError('Library cublas64_12.dll is not found or cannot be loaded')),
    'memoria_inicio': ('carga', RuntimeError(OOM)),
    'memoria_mitad': ('mitad', RuntimeError(OOM)),
    'fallo_mitad': ('mitad', RuntimeError('cuBLAS failed with status CUBLAS_STATUS_EXECUTION_FAILED')),
    'desconocido_mitad': ('mitad', RuntimeError('algo inesperado')),
    'ram_mitad': ('mitad', MemoryError('bad allocation')),
    'modelo': ('carga', RuntimeError("Variable 'decoder/embeddings/weight' has an invalid payload size")),
    'cpu_tambien': ('mitad', RuntimeError(OOM)),
    'transicion_lenta': ('mitad', RuntimeError(OOM)),
}


def simulate(scenario):
    def count():
        if scenario == 'deteccion':
            raise OSError('nvcuda.dll')
        return 0 if scenario in ('sin_gpu', 'controlador') else 1

    def types_of(device):
        if scenario == 'sin_gpu':
            raise RuntimeError('CUDA failed with error no CUDA-capable device is detected')
        if scenario == 'controlador':
            raise RuntimeError('CUDA failed with error CUDA driver version is insufficient for CUDA runtime version')
        return {'float32'} if scenario == 'calculo' else {'int8_float16', 'float32'}

    def forbidden(*_):
        raise AssertionError('el modo CPU no debe consultar CUDA')

    only_cpu = worker.parse_mode(sys.argv[4]) == 'cpu'
    sys.modules['ctranslate2'] = types.SimpleNamespace(
        get_cuda_device_count=forbidden if only_cpu else count,
        get_supported_compute_types=forbidden if only_cpu else types_of)
    moment, failure = GPU_ERRORS.get(scenario, (None, None))

    class Model:
        gpu = staticmethod(lambda: None)

        def __init__(self, path, device, **options):
            self.device = device
            if device == 'cuda':
                Model.gpu = weakref.ref(self)
                if moment == 'carga':
                    raise type(failure)(*failure.args)
            else:
                assert Model.gpu() is None, 'el modelo de la GPU sigue en memoria'
                if scenario == 'transicion_lenta':
                    time.sleep(30)

        def transcribe(self, source, **options):
            return self.segments(), types.SimpleNamespace(language='es', duration=None if scenario == 'sin_duracion' else 10.0)

        def segments(self):
            if scenario == 'sin_voz':
                return
            if self.device == 'cuda' and moment == 'inicio':
                raise type(failure)(*failure.args)
            for number in range(5):
                if number == 3 and self.device == 'cuda' and moment == 'mitad':
                    raise type(failure)(*failure.args)
                if number == 3 and self.device == 'cpu' and scenario == 'cpu_tambien':
                    raise RuntimeError('fallo propio de la CPU')
                if scenario in ('lento', 'sin_duracion'):
                    time.sleep(0.4)
                yield types.SimpleNamespace(start=number * 2.0, end=number * 2.0 + 1.5, text=f' {self.device} número {number}')

    sys.modules['faster_whisper'] = types.SimpleNamespace(WhisperModel=Model)
    worker.check_model = lambda folder: None


def interfere(scenario):
    """Fallos y demoras durante el guardado."""
    def callback(action, ext, path):
        if ext != '.srt' or action not in ('escribir', 'publicar'):
            return
        if scenario == 'guardado_lento':
            time.sleep(2)  # con el MD y el TXT ya publicados
        else:
            raise OSError(28, 'No space left on device')
    ganchos.intercept(callback).__enter__()


def inject_real_failure(after=4):
    import faster_whisper

    class Model(faster_whisper.WhisperModel):
        def __init__(self, *args, device, **options):
            super().__init__(*args, device=device, **options)
            self.requested = device

        def transcribe(self, *args, **options):
            segments, info = super().transcribe(*args, **options)
            if self.requested != 'cuda':
                return segments, info

            def broken():
                for number, segment in enumerate(segments):
                    if number == after:
                        raise RuntimeError(OOM)
                    yield segment
            return broken(), info
    faster_whisper.WhisperModel = Model


if __name__ == '__main__':
    scenario = sys.argv.pop(1)
    if scenario == 'real_memoria_mitad':
        worker.add_gpu_libraries()
        inject_real_failure()
    elif scenario == 'cierre_inesperado':
        import os
        print('{"status": "Cargando"}', flush=True)
        os._exit(3)
    else:
        simulate(scenario)
        if scenario in ('escritura', 'guardado_lento'):
            interfere(scenario)
    sys.exit(worker.main())
