#!/usr/bin/env python3
"""Strip stray XMP before embedding document metadata.

Calibre-Web reads the FIRST XMP packet it finds. Two places hide stray packets:
  1. /Metadata entries on images/forms (InDesign writes one per image) -> delete the key
  2. XMP APP1 segments inside DCTDecode (JPEG) image streams           -> remove the segment losslessly
Both override the document's own dc:creator/dc:title, so strip them, then write exactly one packet.
"""
from __future__ import annotations
import struct, sys
from pathlib import Path
import pikepdf

XMP_NS = b'http://ns.adobe.com/xap/1.0/'


def _strip_jpeg_xmp(data: bytes) -> tuple[bytes, int]:
    """Remove APP1 XMP segments from a JPEG, leaving every other byte untouched."""
    if data[:2] != b'\xff\xd8':
        return data, 0
    out = bytearray(data[:2]); i = 2; removed = 0
    while i + 4 <= len(data):
        if data[i] != 0xFF:
            break
        marker = data[i + 1]
        if marker in (0xDA, 0xD9):                 # SOS / EOI: remainder is entropy-coded data
            break
        if marker == 0xFF:                         # fill byte
            out.append(0xFF); i += 1; continue
        if 0xD0 <= marker <= 0xD7 or marker == 0x01:
            out += data[i:i + 2]; i += 2; continue
        seglen = struct.unpack('>H', data[i + 2:i + 4])[0]
        seg = data[i:i + 2 + seglen]
        if marker == 0xE1 and seg[4:4 + len(XMP_NS)] == XMP_NS:
            removed += 1
        else:
            out += seg
        i += 2 + seglen
    out += data[i:]
    return bytes(out), removed


def strip_all_xmp(src: Path, dst: Path) -> int:
    removed = 0
    with pikepdf.open(src) as pdf:
        for obj in pdf.objects:
            try:
                # pikepdf.Stream is not a Dictionary subclass; test both.
                if isinstance(obj, (pikepdf.Dictionary, pikepdf.Stream)) and '/Metadata' in obj:
                    del obj['/Metadata']
                    removed += 1
                if isinstance(obj, pikepdf.Stream) and obj.get('/Subtype') == '/Image':
                    flt = obj.get('/Filter')
                    flts = [str(f) for f in flt] if isinstance(flt, pikepdf.Array) else ([str(flt)] if flt is not None else [])
                    if flts and flts[-1] == '/DCTDecode':
                        raw = obj.read_raw_bytes()
                        # No prefix cut-off: CMYK JPEGs carry ICC profiles (APP2) of hundreds of KB
                        # ahead of the XMP APP1 segment, so scan the whole stream.
                        if b'xpacket' in raw or XMP_NS in raw:
                            new, n = _strip_jpeg_xmp(raw)
                            if n:
                                obj.write(new, filter=obj.get('/Filter'), decode_parms=obj.get('/DecodeParms'))
                                removed += n
            except Exception:
                continue
        pdf.save(dst)
    return removed


if __name__ == '__main__':
    print(strip_all_xmp(Path(sys.argv[1]), Path(sys.argv[2])))
