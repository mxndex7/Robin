# Gera o MSI em dist\instalador sem substituir a cópia em dist\Robin.
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root '.venv\Scripts\python.exe'
if (!(Test-Path -LiteralPath $python)) {
    throw 'Crie o ambiente do Robin e instale o requirements-dev.txt antes de gerar o MSI.'
}
if (!(Get-Command dotnet -ErrorAction SilentlyContinue)) {
    throw 'Instale o SDK do .NET para compilar o instalador.'
}
if (!(Get-Command git -ErrorAction SilentlyContinue)) {
    throw 'O Git é necessário para selecionar os recursos da interface que entram no MSI.'
}

$config = Get-Content -Raw -LiteralPath (Join-Path $root 'robin\config.py')
$version = [regex]::Match($config, '(?m)^APP_VERSION = "([0-9]+\.[0-9]+\.[0-9]+)"').Groups[1].Value
if (!$version) { throw 'Defina uma versão numérica em robin/config.py.' }

$stage = Join-Path $root ('build\instalador-' + [guid]::NewGuid().ToString('N'))
$output = Join-Path $root 'dist\instalador'
$manifest = Join-Path $stage 'Payload.wxs'
$originalCache = $env:PYINSTALLER_CONFIG_DIR
$originalMode = $env:ROBIN_BUILD_INSTALLER
New-Item -ItemType Directory -Path $stage, $output -Force | Out-Null
try {
    $env:PYINSTALLER_CONFIG_DIR = Join-Path $stage 'cache'
    $env:ROBIN_BUILD_INSTALLER = '1'
    & $python -m PyInstaller --distpath (Join-Path $stage 'dist') --workpath (Join-Path $stage 'work') (Join-Path $PSScriptRoot 'robin.spec')
    if ($LASTEXITCODE -ne 0) { throw 'A compilação do Robin falhou.' }

    & $python (Join-Path $PSScriptRoot 'installer\manifest.py') (Join-Path $stage 'dist\Robin') $manifest '44E0A756-67E9-43E1-8B0E-4DBEBC5DA018' 'Robin'
    if ($LASTEXITCODE -ne 0) { throw 'Não foi possível preparar os arquivos do instalador.' }

    dotnet build (Join-Path $PSScriptRoot 'installer\Robin.wixproj') --configuration Release --nologo `
        "-p:RobinVersion=$version" "-p:PayloadManifest=$manifest" `
        "-p:BaseIntermediateOutputPath=$stage\obj/" "-p:OutputPath=$stage\msi"
    if ($LASTEXITCODE -ne 0) { throw 'A compilação do instalador falhou.' }

    $package = Join-Path $output 'Robin-x64.msi'
    Copy-Item -LiteralPath (Join-Path $stage 'msi\Robin-x64.msi') -Destination $package -Force
    Get-FileHash -LiteralPath $package -Algorithm SHA256
} finally {
    $env:PYINSTALLER_CONFIG_DIR = $originalCache
    $env:ROBIN_BUILD_INSTALLER = $originalMode
}
