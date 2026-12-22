#!/usr/bin/env python3
"""Manifest for bambangkhusenalmarie.wordpress.com/unduh PDFs. Titles/authors come from each PDF's own title page."""
import json, re
from pathlib import Path
import pypdf
OUT=Path(__file__).parent/'output/bambangkhusen'
BKA='Bambang Khusen Al Marie'
# file-name suffix -> (title, author, original-work credit)  [credit goes in description only]
T={
'kajian-serat-sastra-gendhing-1':('Kajian Serat Sastra Gendhing',BKA,'Karya Sultan Agung Anyakra Kusuma (Mataram); terjemah dan kajian'),
'buku-ajaran-mn-iv-tentang-rumah-tangga':('Kupas Tuntas Ajaran Sri Mangkunagara IV tentang Rumah Tangga: Kajian Serat Warayagnya dan Darmawasita',BKA,'Karya KGPAA Mangkunagara IV; kajian'),
'buku-panitisastra-full':('Serat Panitisastra: Kearifan Kuno Warisan Leluhur',BKA,'Diterjemahkan dari bahasa Kawi atas perintah SISKS Pakubuwana IV; terjemah dan kajian'),
'buku-serat-wicara-keras-full':('Serat Wicara Keras',BKA,'Karya R. Ng. Yasadipura II; kajian'),
'buku-ranggawarsita-sang-peramal':('Ranggawarsita Sang Peramal Kemerdekaan',BKA,'Kajian Serat Kaltidha, Sabdatama, Sabdajati dan Jaka Lodhang karya R. Ng. Ranggawarsita'),
'buku-reh-kaprawiran-full':('Reh Kaprawiran: Ajaran Mangkunagara IV tentang Keksatriaan bagi Aparat Militer & Sipil',BKA,'Kajian Serat Tripama, Wirawiyata dan Nayakawara karya Sri Mangkunagara IV'),
'buku-cipta-waskitha-full':('Serat Cipta Waskitha',BKA,'Karya SISKS Pakubuwana IV; terjemah dan kajian (2018)'),
'buku-salokatama-full-1':('Serat Salokatama',BKA,'Karya KGPAA Mangkunagara IV; terjemah dan kajian (2017)'),
'buku-kajian-wedharaga-full':('Serat Wedharaga',BKA,'Karya R. Ng. Ranggawarsita III; terjemah dan kajian (2017)'),
'buku-wulang-wanita-full':('Wulang Luhur kepada Para Wanita: Serat Darmaduhita, Serat Darmarini, Serat Wulang Wanita',BKA,'Terjemah dan komentar (2018)'),
'buku-100-paribasan-jawa':('100 Paribasan Jawa: Simpul-Simpul Kearifan Lokal Budaya Jawa',BKA,'Disajikan dalam bahasa Indonesia (2018)'),
'buku-suluk-residriya-full':('Suluk Residriya',BKA,'Pengarang tidak diketahui; terbitan Soemodidjaja Mahadewa, Yogyakarta 1957 (huruf Jawa); terjemah dan kajian (2018)'),
'buku-babad-giyanti-jilid-2':('Babad Giyanti Jilid 2',BKA,'Karya R. Ng. Yasadipura I; terjemah dan komentar'),
'buku-babad-giyanti-jilid-1':('Babad Giyanti Jilid 1',BKA,'Karya R. Ng. Yasadipura I; terjemah dan komentar'),
'buku-kridhamaya-full':('Serat Kridhamaya',BKA,'Karya R. Ng. Ranggawarsita; terjemah dan kajian (2019)'),
'buku-kajian-serat-nitiprana-full':('Kajian Serat Nitiprana',BKA,'Karya R. Ng. Yasadipura (Surakarta); terjemah dan kajian'),
'39.-asal-usul-wayang-a5':('Cerita Asal Mula Wayang Kulit: Pethikan Saking Serat Centhini',BKA,'Serat Centhini pupuh 132 pada 23 s.d. pupuh 134 pada 34; terjemah dan kajian'),
'34.-pepali-ki-ageng-sela-1':('Pepali Ki Ageng Sela: Pethikan Saking Serat Centhini',BKA,'Serat Centhini pupuh 29 pada 3 s.d. pada 29; terjemah dan kajian'),
'27.-kawruh-kalang-a5':('Kawruh Kalang: Ilmu Teknik Membuat Bangunan di Zaman Dahulu',BKA,'Kutipan Serat Centhini pupuh 223 bait 1 s.d. pupuh 230 bait 40; terjemah dan kajian'),
'40.-jangka-jayabaya-a5':('Jangka Jayabaya: Cuplikan dari Serat Centhini',BKA,'Serat Centhini pupuh 256 bait 1 s.d. pupuh 258 bait 14; terjemah dan kajian'),
'centhini-kawruh-candrasangkala':('Kawruh Candrasangkala: Watak Berbagai Kata dan Penjelasannya',BKA,'Cuplikan Serat Centhini pupuh 50 bait 35 s.d. pupuh 54 bait 34; terjemah dan kajian'),
'centhini-kawruh-salaki-rabi':('Kawruh Salaki Rabi: Pengetahuan Seluk-Beluk Berumah Tangga',BKA,'Pethikan Serat Centhini pupuh 187 bait 1 s.d. pupuh 193 bait 23; terjemah dan kajian'),
'centhini-buku-kawruh-tosan-aji':('Kawruh Tosan Aji: Petikan Serat Centhini',BKA,'Cuplikan Serat Centhini pupuh 108 bait 11-112 bait 13 dan pupuh 235 bait 1-236 bait 42; terjemah dan kajian'),
'38.-kisah-kisah-centhini':('Kisah-Kisah Centhini',BKA,'Sembilan kisah cuplikan dari Serat Centhini'),
'kyai-ageng-pandhanarang':('Kyai Ageng Pandhanarang',BKA,'Terjemahan Kyai Agêng Pandhanarang karya Soewignja (Balai Pustaka, Batavia 1938)'),
'32.-ringkasan-serat-menak':('Ringkasan Kisah Menak',BKA,'Dikutip dari Serat Menak karya Resowidjojo (Balai Pustaka, 1941)'),
'menak-sarehas':('Menak Sarehas (terjemahan B. K. Al Marie, 2025)',BKA,'Terjemahan Serat Menak Sarehas'),
'menak-lare-jilid-1':('Menak Lare Jilid 1',BKA,'Terjemahan Serat Menak Lare'),
'menak-lare-jilid-2':('Menak Lare Jilid 2',BKA,'Terjemahan Serat Menak Lare'),
'beranda-kehidupan-full':('Beranda Kehidupan: Tanggapan atas Pelbagai Masalah Kehidupan Sehari-hari',BKA,'Kompilasi status Facebook, jilid 1'),
'beranda-kehidupan-jilid-2':('Beranda Kehidupan 2: Tanggapan atas Pelbagai Masalah Kehidupan Sehari-hari',BKA,'Kompilasi status Facebook, jilid 2'),
'03.-beranda-kehidupan-3':('Beranda Kehidupan 3: Tanggapan atas Pelbagai Masalah Kehidupan Sehari-hari',BKA,'Kompilasi status Facebook, jilid 3'),
'04.-beranda-kehidupan-4-1':('Beranda Kehidupan 4: Tanggapan atas Pelbagai Masalah Kehidupan Sehari-hari',BKA,'Kompilasi status Facebook, jilid 4'),
'05.-beranda-kehidupan-5':('Beranda Kehidupan 5: Tanggapan atas Pelbagai Masalah Kehidupan Sehari-hari',BKA,'Kompilasi status Facebook, jilid 5'),
'06.-beranda-kehidupan-6-1':('Beranda Kehidupan 6: Tanggapan atas Pelbagai Masalah Kehidupan Sehari-hari',BKA,'Kompilasi status Facebook, jilid 6'),
'07.-beranda-kehidupan-7':('Beranda Kehidupan 7: Tanggapan atas Pelbagai Masalah Kehidupan Sehari-hari',BKA,'Kompilasi status Facebook, jilid 7'),
'08.-beranda-kehidupan-8':('Beranda Kehidupan 8: Tanggapan atas Pelbagai Masalah Kehidupan Sehari-hari',BKA,'Kompilasi status Facebook, jilid 8'),
'teras-paguneman-full':('Teras Paguneman: Tanggapan tumrap Maneka Warna Masalah Panguripan Sadina-dina',BKA,'Beranda Kehidupan versi bahasa Jawa (buku ke-9)'),
'10.-kisah-kehidupan':('Kisah-Kisah Kehidupan: Berbagai Kisah yang Terinspirasi dari Kehidupan Sehari-hari',BKA,'Beranda Kehidupan versi kisah (buku ke-10)'),
'11.-beranda-kehidupan-11':('Beranda Kehidupan 11: Tanggapan atas Pelbagai Masalah Kehidupan Sehari-hari',BKA,'Kompilasi status Facebook, jilid 11'),
'33.-serat-gugon-tuhon':('Kajian Gugon Tuhon',BKA,'Dikutip sebagian dari Serat Gugon Tuhon karya R. Prawirawinarsa (Ngayugyakarta, Papirus Betawi 1911)'),
'22.-sastrajendra-a5':('Kajian Serat Sastrajendra Hayuningrat',BKA,'Terjemah dan kajian'),
'babad-mangir-gancaran-terjemah-a5':('Babad Mangir',BKA,'Digubah dari naskah macapat ke prosa Indonesia'),
'babad-sruni-terjemah-a5':('Babad Sruni',BKA,'Menurut catatan trah dan dibukukan oleh Raden Soemodidjojo, Ngayogyakarta 1953; penyadur B. K. Al Marie'),
'buku-serat-nitisruti-full':('Kajian Serat Nitisruti',BKA,'Karya Pangeran Karanggayam (Pajang); alih aksara Ahmad Syarifudin; terjemah dan kajian'),
'babad-dipanagara-manado-jilid-1':('Babad Dipanagara Versi Manado Jilid 1',BKA,'Terjemahan Babad Dipanagara versi Manado'),
'babad-dipanagara-manado-jilid-2':('Babad Dipanagara Versi Manado Jilid 2',BKA,'Terjemahan Babad Dipanagara versi Manado'),
'sesuluh':('Sesuluh',BKA,'Terjemahan buku Sesuluh karya Raden Ngabei Martasuwignya (AB Siti Syamsiyah, 1968)'),
'tus-pajang-bergambar':('Tus Pajang: Peringatan Perjalanan Hidup Raden Ngabei Yasadipura I',BKA,'Karya R. Sasrasumarta, R. Sastrawaluya dan R. Ng. Yasapuraya atas nama Komite Darah Yasadipuran I (1939); diterjemahkan oleh B. K. Al Marie'),
'babad-pakubuwana-vi':('Babad Pakubuwana VI',BKA,'Judul asli: tanpa judul, penulis tidak diketahui; terjemahan'),
'serat-paramayoga-terjemah':('Serat Paramayoga',BKA,'Karangan R. Ng. Ranggawarsita; dialihaksara oleh Kamajaya; diterjemahkan oleh B. K. Al Marie'),
'ugering-palakrama-bratakesawa':('Ugering Palakrama: Pedoman Membangun Rumah Tangga',BKA,'Terjemahan karya Raden Bratakesawa'),
'purwacarita-bali-natarata':('Serat Purwacarita Bali',BKA,'Karya Raden Sasrawijaya (Raden Panji Natarata), Batavia Landsdrukkerij 1875; terjemahan'),
'rangga-panambangan':('Kulapratama: Rangga Panambangan',BKA,'Terjemahan Serat Kulapratama (1912) karya Raden Martaharjono, Surakarta'),
'bengawan-solo-1':('Bengawan Solo dan Cerita di Sekitarnya',BKA,'Terjemahan Cariyos Banawi Sala karya Raden Adipati Arya Reksa Kusuma, Bupati Bojanagara'),
'babad-wanamarta':('Babad Wanamarta',"Pradhah Nalamartya",'Mahabarata; seri lakon wayang kulit purwa'),
'bale-gala-gala':('Balai Sigala-Gala',"Pradhah Nalamartya",'Mahabarata; seri lakon wayang kulit purwa'),
'kangsa-adu-jago':('Kangsa Adu Jago',"Pradhah Nalamartya",'Seri lakon wayang kulit purwa'),
'kresna-duta':('Kresna Duta',"Pradhah Nalamartya",'Mahabarata; seri lakon wayang kulit purwa'),
'sayembara-pancalaradya':('Sayembara Pancalaradya',"Pradhah Nalamartya",'Seri lakon wayang kulit purwa'),
'sesaji-rajasuya':('Sesaji Rajasuya',"Pradhah Nalamartya",'Seri lakon wayang kulit purwa'),
'wiratha-parwa':('Wiratha Parwa',"Ki Pradhah Nalamartya",'Kisah wayang'),
'mengenal-tokoh-wayang-kulit-purwa-jilid-1-1':('Mengenal Tokoh Wayang Kulit Purwa Jilid 1',"Ki Pradhah Nalamartya",'Kumpulan artikel dari blog wayangkisah.wordpress.com'),
'buku-khutbah-basa-jawi-i':('Khutbah Jum\'at Basa Jawa: Amalan Padinan Kulawarga Muslim',"Ki Undagyasa",'30 khutbah Jumat berbahasa Jawa; dari blog Kajian Agama Islam'),
'f0f05-buku-25-piwulang-agami':('25 Wulang Agami Amerdi Ajining Dhiri Jilid 1',"Undagyasa",'Reroncen Ngaji Islam Abasa Jawa ka-2 (2018); khutbahjawaonline.wordpress.com'),
'4ebbb-25-piwulang-agami-jilid-2':('25 Piwulang Agami: Ngleluri Piwulang Luhur Jilid 2',"Ki Undagyasa",'Reroncen Pengaosan Basa Jawi ka-3 (2018)'),
'buku-25-piwulang-jilid-3':('25 Piwulang Agami: Akhlak Sadinten-dinten Jilid 3',"Ki Undagyasa",'Reroncen Pengaosan Basa Jawi ka-4 (2020)'),
}
JAV={'teras-paguneman-full','buku-khutbah-basa-jawi-i','f0f05-buku-25-piwulang-agami','4ebbb-25-piwulang-agami-jilid-2','buku-25-piwulang-jilid-3'}
rows=[json.loads(l) for l in open(OUT/'download_manifest.jsonl') if json.loads(l)['status']=='ok']
imp={o['file']:o for o in json.load(open(OUT/'imprints.json'))}
rights=json.load(open(OUT/'rights_scan.json'))
man=[]
for r in rows:
    fn=Path(r['path']).name; stem=re.sub(r'^\d{4}-\d{2}_','',fn)[:-4]
    title,author,credit=T[stem]
    o=imp.get(fn,{}); bk=bool(o.get('imprint'))
    man.append({'file':fn,'path':r['path'],'source_url':r['url'],'sha256':r['sha256'],'bytes':r['bytes'],'title':title,'author':author,'original_work':credit,
        'publisher':'BK Books' if bk else '', 'language':'jav' if stem in JAV else 'ind','date_phrase':o.get('date_phrase'),
        'rights_text':rights.get(fn) or [],'page_link_label':r.get('anchor'),'last_modified':r.get('last_modified')})
assert len(man)==67 and len({m['title'].casefold() for m in man})==67
(OUT/'manifest.jsonl').write_text('\n'.join(json.dumps(m,ensure_ascii=False) for m in man)+'\n')
print('manifest',len(man))
