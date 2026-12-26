"""Override hooks-contrib ``hook-pynput.py`` for kuuki-pad (Windows only).

The stock hook collects all platform backends (Xorg/Darwin/uinput/dummy). The
pad is Windows-only and its bootstrap explicitly imports the win32 backends, so
keep only those and let static analysis collect the shared base modules.
"""

hiddenimports = [
    "pynput.keyboard._win32",
    "pynput.mouse._win32",
    "pynput._util.win32",
    "pynput._util.win32_vks",
]