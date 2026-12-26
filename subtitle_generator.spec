# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for Screen Subtitles. Build with: pyinstaller --noconfirm subtitle_generator.spec"""

from PyInstaller.utils.hooks import collect_all, collect_submodules

datas = []
binaries = []
hiddenimports = []

for package in (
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


def _nvidia_binaries():
    """CUDA DLLs that CTranslate2 loads at runtime for GPU transcription.

    Only these three files are needed for faster-whisper on the GPU. If the
    packages are not installed, the build still works and the app uses CPU.
    """
    import importlib.util
    import os

    wanted = {
        "cublas": ["cublas64_12.dll", "cublasLt64_12.dll"],
        "cudnn": ["cudnn64_9.dll"],
    }
    result = []
    try:
        spec = importlib.util.find_spec("nvidia")
        base = list(spec.submodule_search_locations)[0]
    except Exception:
        return result
    for pkg, names in wanted.items():
        for name in names:
            src = os.path.join(base, pkg, "bin", name)
            if os.path.isfile(src):
                result.append((src, os.path.join("nvidia", pkg, "bin")))
            else:
                print(f"warning: CUDA library not found: {src}")
    return result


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
        # nvidia-cublas-cu12 / nvidia-cudnn-cu12 are huge; only the three
        # DLLs above are bundled, on purpose.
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
    name="ScreenSubtitles",
)
