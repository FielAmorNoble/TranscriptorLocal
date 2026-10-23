# Transcriptor local

Haz doble clic en **Iniciar.cmd**. Selecciona un video o audio, elige la carpeta de destino y pulsa **Transcribir archivo**.

Se generan tres archivos: Markdown con marcas de tiempo, texto plano y subtítulos SRT. Si ya existe el nombre, se crea otro con un número; no se reemplaza la transcripción anterior. El resultado se abre con la aplicación asociada a Markdown en Windows.

La aplicación funciona sin internet con el modelo Medium ya descargado. En modo automático utiliza la GPU NVIDIA si está disponible y recurre a CPU si falla la inicialización. CPU es más lento. La preparación inicial del audio puede tardar y la barra avanza cuando empieza a producir texto. Cancelar interrumpe el proceso sin guardar la transcripción incompleta.

## Ubicación y dependencias

Esta versión está configurada para este computador. Conserva esta carpeta dentro de `outputs` y conserva `work/transcription-deps`, `work/gpu-deps` y `work/models` del mismo espacio de trabajo. Esas carpetas contienen el motor, las bibliotecas de GPU y el modelo, que ocupan varios GB. La aplicación en sí es pequeña, pero no es un paquete portable independiente.

La ventana usa `C:\Python314\pythonw.exe` y el motor usa el Python 3.12 incluido en el runtime local de Codex. No requiere mantener Codex abierto, pero sí conservar ese runtime. Código fuente: `app.py` (ventana) y `worker.py` (transcripción y exportación).

Los archivos se procesan localmente. No hay identificación de hablantes. Revisa nombres propios, siglas y términos técnicos antes de usar la transcripción como registro definitivo.
