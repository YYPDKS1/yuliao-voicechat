# -*- mode: python ; coding: utf-8 -*-
# PyInstaller spec for the local VoiceChat backend (FastAPI + uvicorn + sherpa-onnx).
# Output: packaging/backend/voicechat-backend.exe with its _internal/ runtime folder.

from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_dynamic_libs, collect_submodules

ROOT = Path(SPECPATH).resolve().parent
BACKEND = ROOT / "backend"

# uiautomation ships native UIAutomationClient DLLs under uiautomation/bin and relies on
# comtypes' generated modules (comtypes.gen.UIAutomationClient) loaded dynamically.
uia_datas, uia_binaries, uia_hidden = collect_all("uiautomation")
com_hidden = collect_submodules("comtypes")

hiddenimports = (
    collect_submodules("uvicorn")
    + collect_submodules("websockets")
    + collect_submodules("sherpa_onnx")
    + uia_hidden
    + com_hidden
    + [
        "uiautomation",
        "comtypes",
        "comtypes.client",
        "comtypes.stream",
        "comtypes.automation",
        "comtypes.gen",
        "comtypes.gen.UIAutomationClient",
        "fastapi",
        "starlette",
        "pydantic",
        "pydantic_core",
        "httpx",
        "httpcore",
        "anyio",
        "anyio._backends._asyncio",
        "h11",
        "certifi",
        "PIL",
        "PIL.Image",
        "PIL.ImageGrab",
        "PIL.ImageFile",
        "PIL.JpegImagePlugin",
        "PIL.PngImagePlugin",
        "PIL._imaging",
    ]
)

# Native DLLs used by sherpa-onnx (onnxruntime.dll, sherpa-onnx-c-api.dll, ...).
binaries = collect_dynamic_libs("sherpa_onnx") + uia_binaries

a = Analysis(
    [str(BACKEND / "server.py")],
    pathex=[str(BACKEND)],
    binaries=binaries,
    datas=uia_datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "tkinter",
        "matplotlib",
        "pytest",
        "setuptools",
        "pip",
        "wheel",
        "IPython",
        "jupyter",
        "pandas",
        "scipy",
        "torch",
        "onnx",
        "onnxruntime",
    ],
    noarchive=False,
    optimize=0,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="voicechat-backend",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=[str(ROOT / "build" / "icon.ico")],
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="backend",
    contents_directory="_internal",
)