"""把 ``qrcode.QRCode`` 的模块矩阵直接写成标准 PNG（只用标准库）。

为什么不用 ``qr.make_image().save(...)``：默认的 PIL 工厂会把 Pillow 及其
``_imaging`` 扩展拖进 ``kuuki-pad.exe``；但 pad 只需要生成配对二维码这一张
灰度图，20 行 zlib/struct 就够。这样打包产物可以彻底排除 Pillow。
"""
from __future__ import annotations

import struct
import zlib
from pathlib import Path

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def _chunk(tag: bytes, data: bytes) -> bytes:
    crc = zlib.crc32(tag + data) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)


def qr_png_bytes(qr) -> bytes:
    """Render a ``qrcode.QRCode`` (after ``make()``) as an 8-bit grayscale PNG."""
    matrix = qr.get_matrix()
    if not matrix or not matrix[0]:
        raise ValueError("二维码矩阵为空，请先调用 qr.make()")
    width_modules = len(matrix[0])
    if any(len(row) != width_modules for row in matrix):
        raise ValueError("二维码矩阵行列不一致")
    scale = int(getattr(qr, "box_size", 8) or 8)
    if scale < 1:
        raise ValueError("二维码 box_size 必须 >= 1")

    width = width_modules * scale
    height = len(matrix) * scale
    scanlines = []
    for row in matrix:
        pixels = bytearray([0])  # PNG filter type 0 (None)
        for cell in row:
            pixels.extend((b"\x00" if cell else b"\xff") * scale)
        line = bytes(pixels)
        scanlines.extend([line] * scale)
    raw = b"".join(scanlines)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0)
    return (
        PNG_SIGNATURE
        + _chunk(b"IHDR", ihdr)
        + _chunk(b"IDAT", zlib.compress(raw, 9))
        + _chunk(b"IEND", b"")
    )


def write_qr_png(qr, path: str | Path) -> Path:
    out = Path(path)
    out.write_bytes(qr_png_bytes(qr))
    return out