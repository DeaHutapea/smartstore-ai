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