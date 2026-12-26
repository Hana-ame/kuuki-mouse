"""Override PyInstaller's built-in ``hook-av.py`` for kuuki-pad.

The stock hook collects all real PyAV submodules plus ``site-packages/av.libs``
(FFmpeg DLLs, ~29 MiB compressed). kuuki-pad replaces PyAV with the
DataChannel-only stub in ``packaging/slim_av/av``; keep this hook empty so the
analysis only collects the stub modules explicitly listed in kuuki-pad.spec.
"""

hiddenimports = []
datas = []
binaries = []