<#
Prepara .venv y el modelo Medium dentro del proyecto. Es la unica fase que usa internet.
  -Python        Ruta a un Python 3.14 x64 (por defecto: lanzador py y despues PATH)
  -ModeloOrigen  Carpeta con una copia existente del modelo, para no descargarlo
  -Gpu           Instala tambien las bibliotecas NVIDIA opcionales
Otra ubicacion del modelo: definir TRANSCRIPTOR_MODEL_DIR antes de preparar y de ejecutar.
Si es relativa, parte de la raiz del proyecto.
#>
param([string]$Python, [string]$ModeloOrigen, [switch]$Gpu)
$ErrorActionPreference = 'Stop'
$raiz = Split-Path -Parent $PSScriptRoot
$venv = Join-Path $raiz '.venv'
$motor = Join-Path $venv 'Scripts\python.exe'
$prueba = 'import sys,struct,tkinter; sys.exit(0 if sys.version_info[:2]==(3,14) and struct.calcsize(''P'')==8 else 1)'

function Test-Motor([string]$Ruta) {
    if (-not $Ruta -or -not (Test-Path -LiteralPath $Ruta)) { return $false }
    & $Ruta -c $prueba
    return $LASTEXITCODE -eq 0
}

if (-not (Test-Motor $motor)) {
    if (Test-Path -LiteralPath $venv) { throw "$venv existe pero no es un entorno Python 3.14 x64 valido. Revisalo o retiralo y repite." }
    if (-not $Python) {
        $candidatos = @()
        if (Get-Command py -ErrorAction SilentlyContinue) { $candidatos += (& py -3.14 -c 'import sys; print(sys.executable)') }
        $candidatos += (Get-Command python -All -ErrorAction SilentlyContinue | Where-Object { $_.Source -notlike '*\WindowsApps\*' }).Source
        $Python = $candidatos | Where-Object { Test-Motor $_ } | Select-Object -First 1
    }
    if (-not (Test-Motor $Python)) { throw 'Se necesita Python 3.14 x64 con Tkinter. Instalalo desde python.org o indica -Python <ruta a python.exe>.' }
    Write-Host "Creando .venv con $Python"
    & $Python -m venv $venv
    if ($LASTEXITCODE) { throw 'No se pudo crear .venv.' }
}

$requisitos = if ($Gpu) { 'requirements-gpu.txt' } else { 'requirements.txt' }
& $motor -m pip install --disable-pip-version-check --only-binary=:all: -r (Join-Path $raiz $requisitos)
if ($LASTEXITCODE) { throw 'No se pudieron instalar las dependencias.' }
& $motor -m pip check
if ($LASTEXITCODE) { throw 'Las dependencias instaladas no son coherentes.' }

$opciones = @((Join-Path $PSScriptRoot 'preparar_modelo.py'))
if ($ModeloOrigen) { $opciones += @('--origen', $ModeloOrigen) }
& $motor @opciones
if ($LASTEXITCODE) { throw 'No se pudo preparar el modelo.' }
Write-Host 'Entorno listo.'
