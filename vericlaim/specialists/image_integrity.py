import struct
import zlib


PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def validate_png(content: bytes) -> None:
    if not content.startswith(PNG_SIGNATURE):
        raise ValueError("Missing PNG signature.")
    position = len(PNG_SIGNATURE)
    data = memoryview(content)
    saw_image = False
    while position + 12 <= len(content):
        size, kind = struct.unpack_from(">I4s", data, position)
        end = position + 8 + size
        if end + 4 > len(content):
            raise ValueError("Truncated PNG chunk.")
        first = position == len(PNG_SIGNATURE)
        if first != (kind == b"IHDR") or (first and size != 13):
            raise ValueError("Invalid PNG header.")
        if zlib.crc32(data[position + 4:end]) != struct.unpack_from(">I", data, end)[0]:
            raise ValueError("PNG chunk failed its checksum.")
        if kind == b"IDAT":
            saw_image = True
        position = end + 4
        if kind == b"IEND" and size == 0 and saw_image and position == len(content):
            return
        if kind == b"IEND":
            break
    raise ValueError("Invalid PNG end or trailing bytes.")


def validate_jpeg(content: bytes) -> None:
    if not content.startswith(b"\xff\xd8"):
        raise ValueError("Missing JPEG start marker.")
    position = 2
    in_scan = False
    saw_scan = False
    while position < len(content):
        if in_scan:
            position = content.find(b"\xff", position)
            if position < 0:
                break
        if content[position] != 255:
            raise ValueError("Invalid JPEG marker.")
        while position < len(content) and content[position] == 255:
            position += 1
        if position == len(content):
            break
        marker = content[position]
        position += 1
        if in_scan and (marker == 0 or 0xD0 <= marker <= 0xD7):
            continue
        if marker == 0xD9:
            if saw_scan and position == len(content):
                return
            break
        if marker in (0, 0xD8) or 0xD0 <= marker <= 0xD7:
            raise ValueError("Unexpected JPEG marker.")
        in_scan = False
        if marker == 1:
            continue
        if position + 2 > len(content):
            break
        length = struct.unpack_from(">H", content, position)[0]
        if length < 2 or position + length > len(content):
            raise ValueError("Invalid JPEG segment length.")
        position += length
        if marker == 0xDA:
            in_scan = saw_scan = True
    raise ValueError("Invalid JPEG end or trailing bytes.")
