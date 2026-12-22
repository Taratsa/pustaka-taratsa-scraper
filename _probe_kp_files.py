import json, re, time, random
import requests
B = 'https://perpustakaan.komnasperempuan.go.id'
UA = 'PustakaTaratsa-Archiver/1.0 (https://pustaka.taratsa.id; non-commercial digital library; respects robots.txt)'
S = requests.Session(); S.headers['User-Agent'] = UA
ids = sorted(json.load(open('output/komnas_perempuan_lib/ids.json'))['ids'], key=int)
# stratified: every ~19th id across the whole range => ~300 records
sample = ids[::19]
print('sample size', len(sample), 'range', sample[0], sample[-1], flush=True)
hits = []
empties = 0
for n, i in enumerate(sample, 1):
    try:
        h = S.get(f'{B}/index.php?p=show_detail&id={i}', timeout=60).text
    except Exception as e:
        print('ERR', i, type(e).__name__); continue
    whole = re.findall(r'fstream[^"\' ]*', h)
    media = re.search(r'itemprop="associatedMedia">(.*?)</div>', h, re.S)
    mtxt = media.group(1).strip() if media else None
    if whole or mtxt:
        hits.append((i, whole[:2], (mtxt or '')[:120]))
    if n % 50 == 0:
        print('checked', n, 'hits', len(hits), flush=True)
    time.sleep(0.5)
print('DONE checked', len(sample), 'with any file link / non-empty media block:', len(hits))
for h in hits[:10]:
    print(h)
