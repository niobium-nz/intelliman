"""Create one synthetic 96x64 PNG locally. No inputs other than the output directory."""
from pathlib import Path
import struct
import sys
from uuid import uuid4
import zlib


def chunk(kind, data):
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))


def main(directory):
    root = Path(directory)
    if not root.is_absolute() or not root.is_dir():
        raise SystemExit("Expected an existing private absolute directory.")
    width, height = 96, 64
    pixels = b"".join(b"\0" + b"".join(bytes((25, 140, 175) if (x // 12 + y // 8) % 2 else (220, 201, 75))
                     for x in range(width)) for y in range(height))
    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    data = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header)
    data += chunk(b"tEXt", b"Test\0" + uuid4().hex.encode("ascii"))
    data += chunk(b"IDAT", zlib.compress(pixels)) + chunk(b"IEND", b"")
    with (root / "dummy-test-image.png").open("xb") as out:
        out.write(data)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("Expected one private output directory.")
    main(sys.argv[1])
