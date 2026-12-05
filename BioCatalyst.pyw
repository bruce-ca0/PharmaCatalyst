"""Windowed Windows entry point."""
import ctypes
from pathlib import Path
import sys
import traceback

try:
    import app

    if sys.platform == 'win32':
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID('BioCatalyst.Desktop')
        ctypes.windll.user32.SetProcessDPIAware()
    root = app.tk.Tk()
    if sys.platform == 'win32':
        root.iconbitmap(str(Path(__file__).with_name('BioCatalyst.ico')))
    app.App(root, app.Store(app.data_dir()))
    root.mainloop()
except Exception:
    detail = traceback.format_exc()
    if sys.platform == 'win32':
        ctypes.windll.user32.MessageBoxW(None, detail, 'BioCatalyst could not start', 16)
    else:
        raise
