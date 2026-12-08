# PyInstaller build recipe:  python -m PyInstaller --noconfirm --clean ArcturusBot.spec
#
# One-folder build (dist/ArcturusBot/ArcturusBot.exe + _internal/). Models are NOT bundled:
# the app downloads them next to the .exe on first start (see firstrun.py).
# No UPX: it saves little on these DLLs and can break ONNX Runtime / trigger antivirus.

from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs, collect_submodules

# discord.py loads its bundled Opus DLL from discord/bin/ on Windows.
datas = collect_data_files("discord", includes=["bin/*.dll", "bin/COPYING"])

# sherpa-onnx keeps its extension module and ONNX Runtime in sherpa_onnx/lib/ (a folder
# without __init__.py), which automatic analysis can miss.
binaries = collect_dynamic_libs("sherpa_onnx")          # ONNX Runtime + sherpa-onnx DLLs
hiddenimports = ["sherpa_onnx.lib._sherpa_onnx"]         # the extension module itself

# keyring picks its backend at runtime (Windows Credential Manager, macOS Keychain, ...).
hiddenimports += collect_submodules("keyring.backends")

a = Analysis(
    ["bot.py"],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    excludes=["tkinter", "_tkinter", "IPython", "matplotlib", "PIL", "pytest"],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="ArcturusBot",
    console=True,  # the bot asks for the token and the English choice in the console
    upx=False,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    upx=False,
    name="ArcturusBot",
)
