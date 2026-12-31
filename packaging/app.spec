# Builds one program file that needs nothing installed:  pyinstaller packaging/app.spec
import os
import re

from PyInstaller.utils.win32.versioninfo import (FixedFileInfo, StringFileInfo, StringStruct, StringTable, VarFileInfo,
                                                 VarStruct, VSVersionInfo)

ROOT = os.path.dirname(SPECPATH)
VERSION = re.search(r'__version__ = "([\d.]+)"', open(os.path.join(ROOT, "ftms", "__init__.py")).read()).group(1)
numbers = tuple(map(int, VERSION.split("."))) + (0,)
info = VSVersionInfo(
    ffi=FixedFileInfo(filevers=numbers, prodvers=numbers),
    kids=[StringFileInfo([StringTable("040904B0", [
        StringStruct("CompanyName", "Rudra Patel"), StringStruct("FileDescription", "File Transfer Monitor"),
        StringStruct("FileVersion", VERSION), StringStruct("ProductName", "Secure File Transfer Monitoring System"),
        StringStruct("ProductVersion", VERSION), StringStruct("OriginalFilename", "FileTransferMonitor.exe")])]),
        VarFileInfo([VarStruct("Translation", [1033, 1200])])])

a = Analysis([os.path.join(ROOT, "desktop.py")], pathex=[ROOT],
             datas=[(os.path.join(ROOT, "ftms", "web"), "ftms/web")], excludes=["pytest"])
exe = EXE(PYZ(a.pure), a.scripts, a.binaries, a.datas, name="FileTransferMonitor", console=False, upx=False,
          icon=os.path.join(ROOT, "packaging", "app.ico"), version=info)
