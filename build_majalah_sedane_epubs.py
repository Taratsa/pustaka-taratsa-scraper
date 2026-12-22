#!/usr/bin/env python3
"""Build one EPUB per article using the same high-quality builder as existing batches."""
from __future__ import annotations
import os,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
import build_19651966_epubs as B
ROOT=Path(__file__).resolve().parent;OUT=ROOT/'output/majalah_sedane'
B.OUT=str(OUT);B.POSTS=str(OUT/'posts.jsonl');B.MEDIA=str(OUT/'media.json');B.IMGMAP=str(OUT/'images.json');B.CACHE=str(OUT/'image_cache');B.EPUBS=str(OUT/'epubs');B.MANIFEST=str(OUT/'books_manifest.json');B.SKIP=str(OUT/'skipped.json')
B.BASE='https://majalahsedane.org';B.AUTHOR='Tim Redaksi Sedane';B.PUBLISHER='Lembaga Informasi Perburuhan Sedane (LIPS)'
B.RIGHTS=('Tulisan Majalah Sedane dipersilakan dikutip, diperbanyak, atau diterjemahkan sebagian atau seluruhnya '
          'untuk kepentingan pendidikan dan pemajuan gerakan sosial dengan mencantumkan sumber. '
          'Ketentuan penggunaan ini bukan lisensi komersial.')
B.LANG='ind'
if __name__=='__main__':
 stage=sys.argv[1] if len(sys.argv)>1 else 'all'
 if stage in ('images','all'):B.stage_images()
 if stage in ('build','all'):B.stage_build(force=True)
 if stage in ('audit','all'):sys.exit(B.audit())
