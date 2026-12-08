# PyInstaller build recipe. Run from the repository root:
#
#     python -m PyInstaller --noconfirm --clean packaging/ArcturusBot.spec
#
# One-folder build (dist/ArcturusBot/ArcturusBot[.exe] + _internal/). Models are NOT bundled:
# the app downloads them next to itself on first start (arcturus/onboarding.py).
# No UPX: it saves little on these DLLs and can break ONNX Runtime / trigger antivirus.

import os

from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs, collect_submodules

ROOT = os.path.abspath(os.path.join(SPECPATH, os.pardir))  # noqa: F821 (SPECPATH is set by PyInstaller)

# discord.py loads its bundled Opus DLL from discord/bin/ on Windows.
datas = collect_data_files("discord", includes=["bin/*.dll", "bin/COPYING"])

# sherpa-onnx keeps its extension module and ONNX Runtime in sherpa_onnx/lib/ (a folder
# without __init__.py), which automatic analysis can miss.
binaries = collect_dynamic_libs("sherpa_onnx")  # ONNX Runtime + sherpa-onnx DLLs
hiddenimports = ["sherpa_onnx.lib._sherpa_onnx"]  # the extension module itself

# keyring picks its backend at runtime (Windows Credential Manager, macOS Keychain, ...).
hiddenimports += collect_submodules("keyring.backends")

a = Analysis(  # noqa: F821
    [os.path.join(ROOT, "bot.py")],
    pathex=[ROOT],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    excludes=["tkinter", "_tkinter", "IPython", "matplotlib", "PIL", "pytest"],
    noarchive=False,
)
pyz = PYZ(a.pure)  # noqa: F821

exe = EXE(  # noqa: F821
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="ArcturusBot",
    console=True,  # the bot asks for the token and the English choice in the console
    upx=False,
)

coll = COLLECT(  # noqa: F821
    exe,
    a.binaries,
    a.datas,
    upx=False,
    name="ArcturusBot",
)
