#!/usr/bin/env python3
"""Prototype direct image-stream recompression for OCR-safe PDF derivatives."""
from __future__ import annotations
import io, json, sys
from pathlib import Path
import pikepdf
from PIL import Image


def recompress_pdf(src: Path, dst: Path, quality: int = 90):
    changed = 0
    skipped = []
    with pikepdf.open(src) as pdf:
        seen = set()
        for page in pdf.pages:
            xobjs = page.Resources.get('/XObject', {})
            for name, obj in list(xobjs.items()):
                try:
                    if obj.get('/Subtype') != pikepdf.Name('/Image'):
                        continue
                    key = (obj.objgen if hasattr(obj, 'objgen') else id(obj))
                    if key in seen:
                        continue
                    seen.add(key)
                    filt = str(obj.get('/Filter', ''))
                    # Do not touch 1-bit masks/stencils or already-efficient
                    # JPX/JBIG2 streams; their resolution must remain intact.
                    if obj.get('/ImageMask') is True or '/SMask' in obj or 'JPXDecode' in filt or 'JBIG2Decode' in filt or 'CCITTFaxDecode' in filt:
                        skipped.append({'name': str(name), 'filter': filt, 'reason': 'mask-or-efficient'})
                        continue
                    try:
                        pil = pikepdf.PdfImage(obj).as_pil_image(apply_decode_array=True, apply_mask=False)
                    except Exception as exc:
                        skipped.append({'name': str(name), 'filter': filt, 'reason': f'pil:{type(exc).__name__}'})
                        continue
                    if pil.mode in ('1', 'L', 'P'):
                        pil = pil.convert('L')
                        cs = pikepdf.Name('/DeviceGray')
                    else:
                        pil = pil.convert('RGB')
                        cs = pikepdf.Name('/DeviceRGB')
                    buf = io.BytesIO()
                    pil.save(buf, format='JPEG', quality=quality, optimize=True, progressive=False, subsampling=0)
                    obj.write(buf.getvalue(), filter=pikepdf.Name('/DCTDecode'))
                    obj['/Width'] = pil.width
                    obj['/Height'] = pil.height
                    obj['/ColorSpace'] = cs
                    obj['/BitsPerComponent'] = 8
                    for k in ('/DecodeParms', '/ImageMask', '/Interpolate'):
                        if k in obj and k != '/Interpolate':
                            del obj[k]
                    changed += 1
                except Exception as exc:
                    skipped.append({'name': str(name), 'filter': filt, 'reason': f'err:{type(exc).__name__}:{exc}'})
        pdf.save(dst)
    return {'changed': changed, 'skipped': skipped, 'src_bytes': src.stat().st_size, 'dst_bytes': dst.stat().st_size}

if __name__ == '__main__':
    src=Path(sys.argv[1]); dst=Path(sys.argv[2]); q=int(sys.argv[3]) if len(sys.argv)>3 else 90
    print(json.dumps(recompress_pdf(src,dst,q),ensure_ascii=False))
