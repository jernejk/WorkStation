# PyInstaller spec for the WorkStation desktop app. Built by desktop/build.ps1, which makes the icon
# (SAW_ICON) and then copies Postgres in beside the executable (as data, PyInstaller would also copy its
# DLLs into _internal a second time).
import os
import re
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules
from PyInstaller.utils.win32.versioninfo import (FixedFileInfo, StringFileInfo, StringStruct, StringTable, VarFileInfo,
                                                 VarStruct, VSVersionInfo)

REPO = Path(SPECPATH).parent
VERSION = re.search(r'APP_VERSION\s*=\s*"([^"]+)"', (REPO / "saw" / "__init__.py").read_text(encoding="utf-8")).group(1)
NUMBERS = tuple((list(map(int, re.findall(r"\d+", VERSION))) + [0, 0, 0, 0])[:4])
# The product name and version Windows shows in the exe's properties (and code signing asks for).
VERSION_INFO = VSVersionInfo(
    ffi=FixedFileInfo(filevers=NUMBERS, prodvers=NUMBERS, mask=0x3F, flags=0, OS=0x40004, fileType=1, subtype=0,
                      date=(0, 0)),
    kids=[StringFileInfo([StringTable("040904B0", [
        StringStruct("CompanyName", "Loryan Strant"),
        StringStruct("FileDescription", "WorkStation"),
        StringStruct("FileVersion", VERSION),
        StringStruct("InternalName", "WorkStation"),
        StringStruct("LegalCopyright", "Copyright (c) 2026 Loryan Strant. MIT License."),
        StringStruct("OriginalFilename", "WorkStation.exe"),
        StringStruct("ProductName", "WorkStation"),
        StringStruct("ProductVersion", VERSION),
    ])]), VarFileInfo([VarStruct("Translation", [0x0409, 1200])])],
)
# WorkStation's own code. It's analysed (so everything it imports is bundled), but shipped as source in _internal, which
# is on sys.path, rather than packed into WorkStation.exe: then an update that only changes WorkStation's code is a few
# hundred KB of .py files, not a new 14 MB exe (desktop/release.py, Update now).
OWN = ("api", "saw", "worker")

hidden = (collect_submodules("api") + collect_submodules("saw") + collect_submodules("worker") + collect_submodules("uvicorn")
          + ["pystray._win32"])
datas = [
    (str(REPO / "frontend" / "dist"), "frontend/dist"),  # api/main.py serves it from <bundle>/frontend/dist
    (str(REPO / "ROADMAP.md"), "."),
    (str(REPO / "CHANGELOG.md"), "."),
    (str(REPO / "extension"), "extension"),  # offered for download in Settings
    (str(REPO / "infra" / "logicapp" / "azuredeploy.json"), "infra/logicapp"),  # deployed by the first-run setup
    (str(REPO / "saw" / "data"), "saw/data"),
    (str(REPO / "config" / "projects.example.yaml"), "config"),
    (str(REPO / "config" / "exclusions.example.yaml"), "config"),
] + collect_data_files("tzdata")
datas += [(str(p), str(p.parent.relative_to(REPO))) for pkg in OWN for p in (REPO / pkg).rglob("*.py")]

a = Analysis(
    [str(REPO / "desktop" / "launcher.py")],
    pathex=[str(REPO)],
    datas=datas,
    hiddenimports=hidden,
    excludes=["tkinter", "pytest"],
)
a.pure = [m for m in a.pure if m[0].split(".")[0] not in OWN]
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="WorkStation", console=False, icon=os.environ["SAW_ICON"],
          version=VERSION_INFO)
coll = COLLECT(exe, a.binaries, a.datas, name="WorkStation")
