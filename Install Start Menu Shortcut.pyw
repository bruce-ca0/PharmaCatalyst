"""Register the existing extracted app for the current Windows user."""
import ctypes
from pathlib import Path
import os
import subprocess
import sys

folder = Path(__file__).resolve().parent
pythonw = Path(sys.executable).with_name('pythonw.exe')
script = """
$ErrorActionPreference = 'Stop'
$programs = [Environment]::GetFolderPath('Programs')
$shell = New-Object -ComObject WScript.Shell
$link = $shell.CreateShortcut((Join-Path $programs 'BioCatalyst.lnk'))
$link.TargetPath = $env:BIOCATALYST_PYTHONW
$link.WorkingDirectory = $env:BIOCATALYST_FOLDER
$link.Arguments = '"' + (Join-Path $env:BIOCATALYST_FOLDER 'BioCatalyst.pyw') + '"'
$link.IconLocation = (Join-Path $env:BIOCATALYST_FOLDER 'BioCatalyst.ico') + ',0'
$link.Save()
"""
try:
    if not pythonw.is_file():
        raise FileNotFoundError(pythonw)
    subprocess.run(['powershell.exe', '-NoProfile', '-NonInteractive', '-Command', script],
                   check=True, capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW,
                   env=dict(os.environ, BIOCATALYST_FOLDER=str(folder), BIOCATALYST_PYTHONW=str(pythonw)))
    message = 'BioCatalyst is ready. Search for BioCatalyst in the Start menu.'
except (OSError, subprocess.CalledProcessError) as error:
    message = f'Could not create the shortcut. You can open BioCatalyst.pyw directly.\n{error}'
ctypes.windll.user32.MessageBoxW(None, message, 'BioCatalyst', 0)
