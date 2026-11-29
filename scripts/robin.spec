# -*- mode: python ; coding: utf-8 -*-
# Robin: única configuração de build (PyInstaller 6, --onedir, sem console). Use o scripts\build.bat.
#
# Layout gerado em dist\Robin\ (na raiz do projeto):
#   Robin.exe
#   _internal\ui\                 interface (RESOURCE_DIR = sys._MEIPASS)
#   _internal\memory.example.md   semente da memória
# Os dados (memory.md, .env) ficam em %APPDATA%\Robin, nunca no dist.

import os
from pathlib import Path
import subprocess

from PyInstaller.utils.hooks import collect_data_files

ROOT = os.path.dirname(SPECPATH)  # o spec fica em scripts\

datas = [(os.path.join(ROOT, "memory.example.md"), ".")]
if os.getenv("ROBIN_BUILD_INSTALLER") == "1":
    # O MSI de distribuição só inclui recursos da interface conhecidos pelo Git.
    tracked = subprocess.run(["git", "ls-files", "--cached", "-z", "--", "ui/"], cwd=ROOT, check=True,
                             stdout=subprocess.PIPE).stdout.decode("utf-8").split("\0")
    for entry in sorted(set(tracked) - {""}):
        source = Path(ROOT) / entry
        if not source.is_file() or any(path.is_symlink() or path.is_junction()
                                       for path in (source, *source.parents) if path.is_relative_to(ROOT)):
            raise ValueError(f"Recurso da interface ausente ou redirecionado: {entry}")
        datas.append((str(source), str(Path(entry).parent)))
else:
    datas.append((os.path.join(ROOT, "ui"), "ui"))
# O hook do pywebview só coleta webview/lib; os scripts injetados na página ficam em webview/js.
datas += collect_data_files("webview", subdir="js")

hiddenimports = [
    # O pywebview escolhe a plataforma em tempo de execução (import dinâmico).
    "webview.platforms.winforms",
    "webview.platforms.edgechromium",
]

a = Analysis(
    [os.path.join(ROOT, "app.py")],
    pathex=[ROOT],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter"],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Robin",
    icon=os.path.join(ROOT, "ui", "assets", "brand", "robin.ico"),
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,  # UPX costuma corromper DLLs .NET/WebView2
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="Robin",
)
