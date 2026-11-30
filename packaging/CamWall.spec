# Windows onedir distribution: GUI has no console, decoder retains binary pipes.
from pathlib import Path
import sys
from PyInstaller.utils.hooks import collect_submodules, copy_metadata

root = Path(SPECPATH).parent
hidden = collect_submodules("av") + ["keyring.backends.chainer"] + (["keyring.backends.Windows"] if sys.platform == "win32" else ["keyring.backends.SecretService"])
metadata = copy_metadata("keyring")
gui = Analysis(
    [str(root / "packaging" / "gui_entry.py")], pathex=[str(root)],
    binaries=[], datas=metadata, hiddenimports=hidden,
)
decoder = Analysis(
    [str(root / "packaging" / "decoder_entry.py")], pathex=[str(root)],
    binaries=[], datas=[], hiddenimports=collect_submodules("av"),
)
gui_pyz = PYZ(gui.pure)
decoder_pyz = PYZ(decoder.pure)
gui_exe = EXE(gui_pyz, gui.scripts, [], exclude_binaries=True,
              name="CamWall", console=False, upx=False)
decoder_exe = EXE(decoder_pyz, decoder.scripts, [], exclude_binaries=True,
                  name="CamWallDecoder", console=True, upx=False)
coll = COLLECT(gui_exe, decoder_exe, gui.binaries, decoder.binaries,
               gui.datas, decoder.datas, strip=False, upx=False, name="CamWall")
