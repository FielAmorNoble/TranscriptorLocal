# Transcriptor local

Aplicación de escritorio para Windows x64 que convierte audio y video en texto con [faster-whisper](https://github.com/SYSTRAN/faster-whisper) y el modelo Whisper Medium. Una vez preparado el modelo, la transcripción funciona sin conexión.

## Uso

Si tienes la aplicación compilada, conserva la carpeta completa y abre **TranscriptorLocal.exe**. La ventana inicia `MotorTranscripcion.exe` cuando se necesita. El paquete incluye el intérprete y el modelo.

1. Elige el archivo de audio o video y la carpeta de destino.
2. Confirma el idioma. Puedes elegir español, inglés o detección automática.
3. Pulsa **Transcribir**. Automático intenta usar una GPU NVIDIA compatible y puede reiniciar una vez con CPU si la GPU falla. También puedes forzar la CPU o elegir GPU NVIDIA para que se pida confirmación antes de cambiar a CPU.
4. Usa **Abrir texto** o **Abrir carpeta** para acceder al resultado. Se guardan texto plano (`.txt`), Markdown con tiempos (`.md`) y subtítulos (`.srt`). Si existe un nombre se numera el conjunto completo.

Puedes cancelar hasta que comience el guardado. Si aparece un aviso de archivos incompletos, consulta **Ver detalles** antes de iniciar otro trabajo. La ayuda está disponible con **F1**.

El paquete propone `%USERPROFILE%\Transcripciones` como destino. Las carpetas sincronizadas pueden subir los resultados a otros servicios. La aplicación no identifica hablantes. Revisa nombres, términos técnicos y cifras.

## Desarrollo en Windows

El repositorio contiene el código, las pruebas y las herramientas de compilación. Para ejecutar el código fuente se necesita [Python 3.14 x64](https://www.python.org/downloads/windows/) con Tkinter. Desde PowerShell en la raíz del proyecto, ejecuta lo siguiente.

```powershell
.\scripts\preparar_entorno.ps1
.\Iniciar.cmd
```

La preparación crea `.venv`, instala las dependencias fijadas y verifica la huella del [modelo Medium](https://huggingface.co/Systran/faster-whisper-medium) en `models\faster-whisper-medium`. La primera descarga requiere conexión y unos 1,5 GB para el modelo. Para las siguientes ejecuciones basta con abrir `Iniciar.cmd`.

| Opción de preparación | Función |
| --- | --- |
| `-Gpu` | Instala también las bibliotecas NVIDIA para desarrollo. |
| `-ModeloOrigen <carpeta>` | Usa una copia local del modelo. |
| `-Python <python.exe>` | Selecciona el intérprete de Python 3.14 x64. |

En desarrollo, `TRANSCRIPTOR_MODEL_DIR` permite indicar otra ubicación del modelo. Las rutas relativas parten de la raíz del proyecto. Si mueves el proyecto, vuelve a crear los entornos virtuales.

## Pruebas

Ejecuta las pruebas con datos sintéticos en una sesión de escritorio de Windows.

```powershell
.\.venv\Scripts\python.exe -B -m unittest discover -s tests -p "test_*.py"
```

Para probar el motor real, proporciona un archivo con voz y una carpeta de salida nueva o vacía.

```powershell
.\.venv\Scripts\python.exe -B tests\integracion_local.py --entrada "C:\Pruebas\muestra.wav" --destino ".local-tests\cpu" --modo cpu --dispositivo cpu
```

## Compilación para uso local

Con el modelo preparado en su ubicación predeterminada, elige un nombre de compilación nuevo.

```powershell
.\scripts\compilar.ps1 -Version local
```

El script instala las herramientas en `.venv-build`, verifica orígenes, contenido y avisos, y genera `dist\local\TranscriptorLocal`. La aplicación compilada usa su propio modelo. Los binarios, modelos, grabaciones y resultados se mantienen fuera de Git.

**Distribución pendiente de revisión.** Consulta los [avisos de terceros](empaquetado/AVISOS_TERCEROS.md) antes de entregar una copia. El verificador comprueba que los textos estén presentes e íntegros. Quedan pendientes los permisos de redistribución.
