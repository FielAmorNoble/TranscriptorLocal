<#
Genera la distribucion de Windows x64 en una carpeta nueva: dist\<version>\TranscriptorLocal
Se puede ejecutar desde cualquier directorio. Requiere haber ejecutado antes preparar_entorno.ps1.
Usa .venv-build, separado de .venv, y no borra compilaciones anteriores.
  -Version  Nombre de la carpeta de salida (por defecto, fecha y hora)
#>
param([string]$Version = (Get-Date -Format 'yyyyMMdd-HHmmss'))
$ErrorActionPreference = 'Stop'
$raiz = Split-Path -Parent $PSScriptRoot
$salida = Join-Path $raiz "dist\$Version"
$trabajo = Join-Path $raiz "build\$Version"
$motor = Join-Path $raiz '.venv\Scripts\python.exe'
$compilador = Join-Path $raiz '.venv-build\Scripts\python.exe'
# La compilacion usa siempre el modelo verificado del proyecto.
$env:TRANSCRIPTOR_MODEL_DIR = ''
$env:PYTHONDONTWRITEBYTECODE = '1'
# PyInstaller busca DLL en PATH: sin esto puede recoger las de otros programas instalados.
$env:PATH = "$env:SystemRoot\System32;$env:SystemRoot;$env:SystemRoot\System32\WindowsPowerShell\v1.0"

if ($Version -notmatch '^[\w.-]+$') { throw 'La version solo admite letras, numeros, puntos y guiones.' }
if (Test-Path -LiteralPath $salida) { throw "$salida ya existe. Indica otra -Version." }
if (-not (Test-Path -LiteralPath $motor)) { throw 'Falta .venv. Ejecuta primero scripts\preparar_entorno.ps1.' }

if (-not (Test-Path -LiteralPath $compilador)) {
    & $motor -m venv (Join-Path $raiz '.venv-build')
    if ($LASTEXITCODE) { throw 'No se pudo crear .venv-build.' }
}
& $compilador -m pip install --quiet --disable-pip-version-check --only-binary=:all: -r (Join-Path $raiz 'requirements-gpu.txt') -r (Join-Path $raiz 'requirements-build.txt')
if ($LASTEXITCODE) { throw 'No se pudieron instalar las herramientas de compilacion.' }

$verificador = Join-Path $PSScriptRoot 'verificar_paquete.py'
& $compilador $verificador entorno
if ($LASTEXITCODE) { throw 'El entorno de compilacion no es valido.' }

& $compilador -m PyInstaller --noconfirm --log-level WARN --distpath $salida --workpath $trabajo (Join-Path $raiz 'empaquetado\TranscriptorLocal.spec')
if ($LASTEXITCODE) { throw 'PyInstaller no pudo generar la distribucion.' }

& $compilador $verificador origenes $trabajo
if ($LASTEXITCODE) { throw 'La distribucion contiene archivos de un origen inesperado.' }

$paquete = Join-Path $salida 'TranscriptorLocal'
& $compilador $verificador completar $paquete
if ($LASTEXITCODE) { throw 'No se pudieron anadir la guia y las licencias.' }
& $compilador $verificador paquete $paquete
if ($LASTEXITCODE) { throw 'La inspeccion de la distribucion encontro problemas.' }
& $compilador (Join-Path $PSScriptRoot 'avisos.py') comprobar $paquete
if ($LASTEXITCODE) { throw 'Los avisos de terceros no corresponden al contenido de la distribucion.' }
Write-Host "Distribucion lista: $paquete"
