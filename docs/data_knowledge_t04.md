# Dokumentasi Data & Knowledge — Milestone 4 (SmartStore AI)

## 1. Validasi Indeks Vektor Milestone 3
- **Koleksi ChromaDB:** `kb_multilingual_e5_small_c180_o36`
- **Model Embedding:** `intfloat/multilingual-e5-small` (chunk size 180 kata, overlap 36 kata, ambang kalibrasi `0.850363`)
- **Komposisi Korpus:** 12 dokumen terkurasi (`MKT001`–`MKT008` untuk kebijakan Tokopedia & Shopee; `REG001`–`REG004` untuk regulasi perlindungan konsumen, PMSE, dan perlindungan data pribadi) dengan total **302 chunk** terindeks.
- **Hasil Uji Retrieval Lintas Platform (`Retriever` M3):**
  ```text
  Total chunks: 302
  Tokopedia retur -> in_domain: False top_docs: ['MKT008', 'MKT002']
  Shopee retur -> in_domain: True top_docs: ['MKT007', 'MKT007']
  Tokopedia ongkir -> in_domain: True top_docs: ['MKT003', 'MKT003']
  Regulasi PDP -> in_domain: True top_docs: ['REG003', 'REG002']
  OOD Lazada -> in_domain: False top_docs: ['MKT003', 'MKT007']
  ```
- **Temuan Teknis:**
  1. Kueri spesifik untuk kebijakan retur Shopee (`MKT007`), FAQ Gratis Ongkir Tokopedia (`MKT003`), dan UU PDP (`REG003`) berhasil melewati ambang batas (`in_domain: True`) dengan dokumen teratas yang akurat, sementara kueri OOD lintas platform (`OOD Lazada`) tertolak aman (`in_domain: False`).
  2. Kueri yang terlalu singkat (`"syarat retur barang rusak"`, 4 kata) menghasilkan skor kemiripan di bawah ambang `0.850363` (`in_domain: False`), sehingga pada kueri uji tambahan digunakan kalimat pertanyaan yang utuh.

## 2. Rancangan Penambahan Data Seed Simulasi (`src/agent/business_tools.py`)
Seluruh data stok dan pesanan bersifat **data simulasi** untuk keperluan pengujian tugas. Sembilan entri `STOCK_SEED` dan empat entri awal `ORDERS_SEED` (`SS-1001` s.d. `SS-1004`) dipertahankan agar seluruh unit test tetap lulus, dengan penambahan dua skenario pesanan baru untuk diterapkan pada `ORDERS_SEED` setelah kode agen tergabung di `T04`:

| Order ID | Produk | Penjual | Qty | Status | Kota Saat Ini | Tujuan Pengujian |
|---|---|---|---:|---|---|---|
| `SS-1005` | Laptop | MegaStore | 1 | `DIKIRIM` | Bandung | Variasi pesanan aktif lintas penjual |
| `SS-1006` | Mouse | TokoAndi | 3 | `SELESAI` | Malang | Prasyarat skenario multi-langkah cek pesanan + syarat retur (`Q_EXT_04`) |

## 3. Usulan Kueri Kebijakan Tambahan (`data/agent_policy_queries_extra.json`)
1. **`Q_EXT_01` (`MKT007` — Shopee):** Batas waktu pengiriman paket pengembalian barang setelah pengajuan disetujui di Shopee.
2. **`Q_EXT_02` (`MKT003` — Tokopedia):** Pengecualian transaksi *dropshipper* dan biaya *packing* kayu pada promo Gratis Ongkos Kirim Dilayani Tokopedia.
3. **`Q_EXT_03` (`REG003` — Regulasi):** Kewajiban pengendali data pribadi apabila terjadi kegagalan perlindungan data pribadi konsumen.
4. **`Q_EXT_04` (`MKT002`, `MKT004` — Multi-langkah):** Kombinasi pemanggilan alat MCP `status_pesanan` (`SS-1006`) dan alat RAG `cari_kebijakan` untuk syarat retur barang rusak.
5. **`Q_EXT_05` (OOD Dekat-Domain):** Pertanyaan komisi program *Flash Sale* Lazada untuk menguji penolakan aman (`in_domain=false`).

## 4. Kerangka Audit Kualitas Kutipan Transkrip (`reports/agent_traces/`)
> *Catatan Keterbatasan: Mekanisme guardrail pada `ReActAgent` memvalidasi keberadaan `[DOC_ID]` pada daftar hasil `cari_kebijakan`, namun belum memeriksa kecocokan makna antara kalimat jawaban akhir dan isi potongan teks dokumen. Audit semantik manual dilakukan pada tabel berikut setelah transkrip eksekusi `Gemini 2.5 Flash` tersedia di `T04`.*

| Skenario | Alat Dipanggil | Sitasi Muncul | Kecocokan Makna dengan Potongan Teks | Catatan Audit |
|---|---|---|---|---|
| `S1_multilangkah` | `optimasi_keranjang`, `cek_stok`, `cari_kebijakan` | *(Menunggu trace `T04`)* | Pending | Mengecek akurasi syarat retur Tokopedia pasca-replan stok |
| `S2_koreksi_diri` | `cari_rute_termurah` (2x) | Non-RAG (alat bisnis) | N/A | Memverifikasi pemulihan argumen `"Bandung Raya"` $\rightarrow$ `"Bandung"` |
| `S3_ood` | Tanpa alat / `cari_kebijakan` | Penolakan aman | N/A | Memverifikasi `REFUSAL_TEXT` tanpa halusinasi |
| `S4_status_pesanan` | `status_pesanan` (`SS-1001`, `SS-9999`) | Non-RAG (alat bisnis) | N/A | Memverifikasi status ditemukan vs tidak ditemukan |
| `S5_kebijakan` | `cari_kebijakan` | *(Menunggu trace `T04`)* | Pending | Mengecek akurasi durasi dan syarat refund Tokopedia |

## 5. Audit Manual Tingkat Klaim (10 Jawaban Berbasis Dokumen)

| jawaban | kalimat klaim | DOCID | potongan pendukung | didukung? Ya/Sebagian/Tidak |
|---|---|---|---|---|
| `S5` (Refund QRIS) | Pengembalian dana untuk transaksi metode QRIS diproses maksimal H+2 hari kerja. | `MKT004` | Ketentuan tabel estimasi waktu pengembalian dana berdasarkan metode pembayaran pada Pusat Bantuan Tokopedia Care (`MKT004`). | **Ya** |
| `S5` (Refund Kartu) | Pengembalian dana ke kartu kredit maupun debit online memerlukan waktu hingga 14 hari kerja. | `MKT004` | Ketentuan estimasi waktu *refund* kartu kredit/debit online pada dokumen Pengembalian Dana Tokopedia (`MKT004`). | **Ya** |
| `S5` (Pusat Resolusi) | Pembeli mengajukan kendala pesanan dan pengembalian dana melalui fitur Pusat Resolusi Tokopedia. | `MKT002` | Prosedur pengajuan komplain dan mediasi kendala transaksi melalui Pusat Resolusi (`MKT002`). | **Ya** |
| `S1` (Regulasi PMSE) | Pelaku usaha wajib memberikan informasi benar dan memfasilitasi penukaran/pengembalian apabila barang rusak atau tidak sesuai perjanjian. | `REG002` | Ketentuan kewajiban pelaku usaha dalam Perdagangan Melalui Sistem Elektronik pada PP No. 80 Tahun 2019 (`REG002`). | **Ya** |
| `S1` (Sitasi Shopee) | Jawaban menyebut adanya ketentuan pengembalian pada platform Shopee tanpa menyertakan penanda sitasi dokumen. | `-` | Tidak ada penanda `[MKT005]` atau `[MKT007]` pada kalimat yang merujuk Shopee. | **Tidak** |
| `S1` (Retur Tokopedia) | Agen menyatakan kebijakan retur spesifik Tokopedia tidak ditemukan di dalam basis pengetahuan. | `MKT002`, `MKT004` | Korpus memuat dokumen Pusat Resolusi (`MKT002`) dan Pengembalian Dana (`MKT004`), namun gagal terambil akibat frasa kueri pendek dan hilangnya filter platform saat *retry*. | **Tidak** |
| `Q_EXT_01` (Kirim Retur Shopee) | Pembeli wajib mengirimkan paket pengembalian barang dalam batas waktu yang ditentukan setelah pengajuan disetujui Shopee. | `MKT007` | Syarat dan ketentuan batas waktu pengiriman barang pengembalian setelah persetujuan Shopee (`MKT007`). | **Ya** |
| `Q_EXT_02` (Dropshipper Ongkir) | Transaksi *dropshipper* dikecualikan dari promo Gratis Ongkos Kirim Dilayani Tokopedia. | `MKT003`, `MKT008` | Ketentuan pengecualian transaksi *dropshipper* tercantum pada S&K promo ongkir Tokopedia, namun syarat berbeda antara Gratis Ongkir reguler (`MKT003`) dan Dilayani Tokopedia (`MKT008`). | **Sebagian** |
| `Q_EXT_03` (Notifikasi Gagal PDP) | Pengendali data pribadi wajib menyampaikan pemberitahuan tertulis paling lambat 3x24 jam saat terjadi kegagalan pelindungan data pribadi. | `REG003` | Pasal 46 UU No. 27 Tahun 2022 tentang Pelindungan Data Pribadi (`REG003`). | **Ya** |
| `Q07` (Retur Shopee Mall) | Pengajuan pengembalian barang di Shopee Mall berlaku maksimal 15 hari setelah pesanan tiba. | `MKT006` | Kriteria pengembalian barang/dana Shopee Mall maksimal 15 hari setelah pesanan tiba (`MKT006`). | **Ya** |

### Daftar Klaim yang Gagal & Usulan Perbaikan Prompt
1. **Klaim No. 5 (`Tidak` — Penyebutan platform lain tanpa sitasi):** Agen menyebut ketentuan Shopee di tengah jawaban tanpa tag `[DOC_ID]`.
   * *Usulan Perbaikan Prompt:* Tambahkan aturan eksplisit pada *system prompt*: `"Dilarang menyebut kebijakan platform mana pun (termasuk Shopee atau Tokopedia) yang tidak diikuti langsung oleh penanda [DOC_ID] dari hasil alat cari_kebijakan pada sesi berjalan."`
2. **Klaim No. 6 (`Tidak` — Negatif palsu kebijakan Tokopedia pada `S1`):** Agen menyimpulkan kebijakan Tokopedia tidak ada setelah panggilan pertama dengan frasa pendek gagal dan panggilan kedua melepas filter `platform="tokopedia"`.
   * *Usulan Perbaikan Prompt:* Wajibkan agen pada *system prompt* untuk **mempertahankan parameter `platform`** saat melakukan pencarian ulang (*retry*) dan memperluas kueri menjadi kalimat utuh minimal 6–8 kata sebelum menyatakan dokumen tidak ditemukan.
3. **Klaim No. 8 (`Sebagian` — Pencampuran syarat program promo):** Agen menggabungkan aturan promo Gratis Ongkir reguler (`MKT003`) dan Dilayani Tokopedia (`MKT008`) tanpa memisahkan konteks programnya.
   * *Usulan Perbaikan Prompt:* Instruksikan agen untuk mencantumkan judul dokumen (`title`) setiap kali mengutip syarat pengecualian antarprogram.

   ## 6. Penutupan Celah Korpus Tokopedia (`MKT009`) & Ringkasan Evaluasi Agen

- **Ekstraksi OCR (`scripts/ocr_tokopedia_pdfs.py`):** Pemindaian OCR bahasa Indonesia (`Tesseract ind`) dilakukan pada tiga PDF *scan* Tokopedia. Dokumen `tokopedia jaminan berbelanja.pdf` (*Jaminan Belanja di Mall Tokopedia*) memuat prosedur pengembalian dan penukaran barang (*Garansi 7 Hari* serta *Jaminan Pasti Ori*), sehingga dibersihkan menjadi `data/corpus/marketplace/tokopedia_jaminan_belanja_mall.md` dan didaftarkan sebagai **`MKT009`** pada `data/corpus/corpus_manifest.csv`. Dua berkas lain (`tokopedia terms.pdf` dan `tokopedia tiki.pdf`) tetap dikeluarkan karena hanya berisi syarat umum dan informasi kurir TIKI.
- **Dampak Indeks, Ambang, dan Benchmark M3:**
  - **Jumlah potongan indeks (`kb_multilingual_e5_small_c180_o36`):** bertambah dari **302 *chunk*** menjadi **306 *chunk*** (+4 *chunk* dari `MKT009`).
  - **Kalibrasi ambang (`scripts/calibrate_threshold.py`):** tetap stabil pada **$\tau = 0{,}850363$** (*balanced accuracy dev* `1,000`, `7/7` *in-domain* diterima, `7/7` OOD ditolak).
  - **Metrik Benchmark M3 (`scripts/run_benchmark.py`):** tidak mengalami penurunan — sinonim ($n=8$) mencatat **Hit@1 = 1,00**, **Hit@3 = 1,00**, **MRR = 1,00**; kueri ambigu ($n=3$) mencatat **Hit@1 = 0,67**, **Hit@3 = 1,00**, **MRR = 0,78**; serta penolakan OOD ($n=5$) tetap **Precision = 1,000**, **Recall = 1,000**, **F1 = 1,000**.
- **Evaluasi Harness 20 Skenario (`scripts/eval_agent.py --mock`):** Pada 20 skenario berlabel (`data/agent_eval.json`), agen meraih **Tool-Selection Accuracy 100,0% (20/20)**, **Citation Validity 95,0% (19/20)**, **Numeric Faithfulness 95,0% (19/20)**, dan **Refusal F1-Score 0,933** dengan rata-rata **2,90 langkah** per skenario (rincian lengkap pada `reports/agent_eval_summary.md`).