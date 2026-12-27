# Avisos de terceros

Transcriptor Local incluye software de otros autores. Cada componente conserva su propia licencia. Los textos completos están en la carpeta `LICENCIAS`, que debe acompañar siempre al programa.

> **Compilación de prueba. No está preparada para entregarse a otras personas o empresas.** Reúne componentes con licencia GPL (x264 y x265) y bibliotecas propietarias en el mismo motor. Consulta al responsable de la aplicación antes de copiarla.

## Componentes

| Componente | Versión | Licencia | Textos en `LICENCIAS` |
| --- | --- | --- | --- |
| Python y su software incorporado | 3.14.3 | PSF-2.0 y otras | `Python.txt`, `Python/` |
| OpenSSL | 3.0.18 | Apache-2.0 | `Python/OpenSSL-LICENSE.txt` |
| Tcl/Tk | 8.6.15 | Tcl/Tk | `Python/` |
| SQLite | 3.50.4 | Dominio público | — |
| Cargador de PyInstaller | 6.22.3 | GPL-2.0 o posterior, con excepción para aplicaciones empaquetadas | `pyinstaller/` |
| faster-whisper | 1.2.1 | MIT | `faster-whisper/` |
| Modelo Whisper Medium de OpenAI, convertido por Systran ([revisión `08e178d`](https://huggingface.co/Systran/faster-whisper-medium)) | — | MIT; la ficha de OpenAI en Hugging Face indica Apache-2.0 | `openai-whisper.txt`, `Apache-2.0.txt` |
| Silero VAD | 6 | MIT | `silero-vad.txt` |
| CTranslate2 | 4.9.5 | MIT | `CTranslate2.txt`, `CTranslate2/` |
| Intel oneMKL, dentro de CTranslate2 | 2025 | Intel Simplified Software License | `Intel/oneMKL-LICENSE.txt` |
| Intel OpenMP | 2025.3.0 | Términos de Intel | `Intel/` |
| NVIDIA cuBLAS y cuBLASLt | 12.9.2.10 | CUDA EULA | `nvidia-cublas-cu12/` |
| NVIDIA cuDNN | 9.10.2.21 | Licencia de SDK de NVIDIA | `NVIDIA/` |
| ONNX Runtime | 1.32.0 | MIT | `onnxruntime/` |
| PyAV | 18.1.1 | BSD-3-Clause | `av/` |
| FFmpeg, con LAME incorporado | 8.1.3 | LGPL-3.0 o posterior según el binario. Incluye x264 y x265, que son GPL | `FFmpeg/` |
| x264 | 165 (`b35605a`) | GPL-2.0 o posterior | `codecs/`, `GPL-2.0.txt` |
| x265 | 4.3 | GPL-2.0 o posterior | `codecs/`, `GPL-2.0.txt` |
| Opus, libvpx, libwebp, libvmaf, dav1d, SVT-AV1, Intel VPL | Ver `FUENTES.md` | BSD o MIT, algunas con concesión de patentes | `codecs/` |
| GNU libiconv | 1.19 | LGPL-2.1 o posterior | `FFmpeg/COPYING.LGPLv2.1.txt` |
| Bibliotecas de GCC y MinGW-w64 | 16.2.0 | GPL-3.0 con excepción de GCC, MIT y BSD | `MinGW/` |
| NumPy, con OpenBLAS | 2.5.5 | BSD-3-Clause y otras | `numpy/` |
| PyYAML, con libyaml | 6.0.5 | MIT | `PyYAML/`, `libyaml-LICENSE.txt` |
| tokenizers | 0.23.3 | Apache-2.0 | `tokenizers.txt`, `Rust/` |
| huggingface_hub y hf-xet | 2.8.0 y 1.8.2 | Apache-2.0. Incluye componentes MPL-2.0 | `huggingface_hub/`, `hf-xet/`, `Rust/` |
| Bibliotecas de ejecución de Visual C++ | 14.40, 14.42 y 14.52 | Términos de Microsoft | — |
| Otras bibliotecas de Python | Ver `LICENCIAS` | MIT, BSD, Apache-2.0, PSF y MPL-2.0 | Una carpeta por biblioteca |

El controlador de NVIDIA no se incluye.

## Reconocimientos

- This software uses libraries from the FFmpeg project (<https://ffmpeg.org>). FFmpeg es una marca de Fabrice Bellard.
- This software is based in part on the work of the Independent JPEG Group.

Ninguno de estos autores patrocina ni respalda Transcriptor Local. Sus nombres solo identifican los componentes.

## Código fuente

`LICENCIAS/FUENTES.md` indica dónde publican su código los componentes GPL, LGPL y MPL. Nada de lo indicado aquí limita los derechos que esas licencias te conceden sobre sus componentes, incluido el de sustituir sus DLL.
