# Benchmark `kb_multilingual_e5_small_c180_o36`

Model: `intfloat/multilingual-e5-small` · chunk=180 kata · overlap=36 · 302 chunk
Ambang OOD dari kalibrasi data dev terpisah: **0.850**.

| Tipe | n | Hit@1 | Hit@3 | MRR | Rata-rata skor top-1 |
|---|---|---|---|---|---|
| relevant | 3 | 1.00 | 1.00 | 1.00 | 0.908 |
| synonym | 2 | 0.50 | 1.00 | 0.67 | 0.873 |
| out_of_domain | 3 | – | – | – | 0.854 |

**Hasil set uji dengan ambang dev** — in-domain diterima 5/5, out-of-domain ditolak 2/3.
Precision penolakan OOD=1.000, recall=0.667, F1=0.800.

| ID | Tipe | Kueri | Top-1 | Skor | Ekspektasi | Rank |
|---|---|---|---|---|---|---|
| V01 | relevant | Faktor di luar prediksi yang menyebabkan estimasi pesanan tiba Tokopedia terlambat | MKT001 | 0.9006 | MKT001 | 1 |
| V02 | relevant | Batas waktu pembeli mengirimkan paket pengembalian barang di Shopee | MKT007 | 0.9127 | MKT007 | 1 |
| V03 | relevant | Ketentuan Gratis Ongkos Kirim Dilayani Tokopedia untuk dropshipper dan biaya tambahan packing kayu | MKT008 | 0.9098 | MKT008 | 1 |
| V04 | synonym | Saya sudah mendapat pengembalian uang dari komplain, tapi barangnya masih di rumah saya, bagaimana cara mengembalikannya ke toko? | MKT002 | 0.8611 | MKT002 | 1 |
| V05 | synonym | Apakah pembeli tetap bisa mengajukan komplain tukar atau tarik uang kembali bila kurir sudah menjemput barang dan paket masih di perjalanan? | MKT002 | 0.8855 | MKT005 | 3 |
| V06 | out_of_domain | Bagaimana cara mendaftar dan menghitung tarif iklan berbayar TopAds atau Shopee Ads untuk meningkatkan penjualan toko? | MKT003 | 0.8483 | – | – |
| V07 | out_of_domain | Berapa tarif pajak penghasilan PPh final UMKM bagi pedagang online di marketplace dengan omzet di atas 500 juta rupiah? | REG002 | 0.8408 | – | – |
| V08 | out_of_domain | Berapa hari batas waktu pengajuan pengembalian barang di Lazada Mall dan Blibli untuk kategori elektronik? | MKT006 | 0.8732 | – | – |

Catatan: angka OOD dihitung pada set uji terpisah dari set dev kalibrasi. Ukuran set kecil, jadi hasil ini belum membuktikan generalisasi ke kueri produksi.