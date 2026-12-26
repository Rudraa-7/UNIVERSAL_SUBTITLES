# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for Screen Subtitles. Build with: pyinstaller --noconfirm subtitle_generator.spec"""

import glob
import importlib.util
import os

from PyInstaller.utils.hooks import collect_all, collect_submodules

datas = []
binaries = []
hiddenimports = []

for package in (
    "moonshine_voice",
    "faster_whisper",
    "ctranslate2",
    "onnxruntime",
    "soundcard",
    "av",
    "tokenizers",
    "huggingface_hub",
):
    try:
        pkg_datas, pkg_binaries, pkg_hidden = collect_all(package)
        datas += pkg_datas
        binaries += pkg_binaries
        hiddenimports += pkg_hidden
    except Exception as exc:  # optional dependency: keep building
        print(f"warning: could not collect {package}: {exc}")

hiddenimports += collect_submodules("app")


VARIANT = os.environ.get("BUILD_VARIANT", "cpu").strip().lower()
if VARIANT not in ("cpu", "gpu"):
    raise SystemExit(f"BUILD_VARIANT must be 'cpu' or 'gpu', not '{VARIANT}'")
APP_NAME = f"ScreenSubtitles-{VARIANT.upper()}"


def _nvidia_binaries():
    """All cuBLAS and cuDNN DLLs. A GPU build stops if they are missing."""
    spec = importlib.util.find_spec("nvidia")
    if spec is None:
        raise SystemExit("GPU build: run pip install -r requirements-gpu.txt first")
    base = list(spec.submodule_search_locations)[0]
    result = []
    for pkg in ("cublas", "cudnn"):
        dlls = glob.glob(os.path.join(base, pkg, "bin", "*.dll"))
        if not dlls:
            raise SystemExit(f"GPU build: no {pkg} DLLs found")
        result += [(src, os.path.join("nvidia", pkg, "bin")) for src in dlls]
    return result


if VARIANT == "gpu":
    binaries += _nvidia_binaries()

a = Analysis(
    ["main.py"],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    runtime_hooks=[],
    excludes=[
        "torch",
        "torchvision",
        "torchaudio",
        "openai_whisper",
        "whisper",
        "tkinter",
        "matplotlib",
        "pandas",
        "scipy",
        "IPython",
        "pytest",
        "llvmlite",
        "numba",
        "pyarrow",
        "datasets",
        "hf_xet",
        "PIL",
        "cryptography",
        "notebook",
        "jupyter",
        # The DLLs needed by the GPU build are added explicitly above.
        "nvidia.cublas",
        "nvidia.cudnn",
        "nvidia.cuda_nvrtc",
    ],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="ScreenSubtitles",
    debug=False,
    strip=False,
    upx=False,
    console=False,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name=APP_NAME,
)
