# Ringkasan Evaluasi Agen SmartStore AI (Milestone 4)

- **Mode Evaluasi:** `MockLLM + Real MCP + Real ChromaDB (306 chunk)`
- **Dataset:** `data/agent_eval.json` (20 skenario berlabel)
- **Indeks Pengetahuan:** `kb_multilingual_e5_small_c180_o36` (306 chunk, termasuk `MKT009`, ambang $\tau = 0.850363$)

## 1. Metrik Utama (Keseluruhan)

| Metrik Evaluasi | Nilai | Keterangan |
|---|---:|---|
| **Tool-Selection Accuracy** | **100.0%** (20/20) | Kesesuaian alat yang dipanggil terhadap ekspektasi skenario |
| **Citation Validity** | **95.0%** (19/20) | DOCID terambil valid & kutipan substring pendukung cocok |
| **Numeric Faithfulness** | **95.0%** (19/20) | Angka jawaban konsisten dengan hasil observasi alat/korpus |
| **Refusal Precision** | **0.875** (TP=7, FP=1) | Ketepatan penolakan pada OOD & domain-tidak-di-korpus |
| **Refusal Recall** | **1.000** (TP=7, FN=0) | Cakupan penolakan dari 7 skenario wajib tolak |
| **Refusal F1-Score** | **0.933** | Harmonik precision & recall penolakan aman |
| **Rata-rata Iterasi** | **2.90** langkah | Rata-rata langkah aksi + guardrail + jawaban akhir per skenario |
| **Latensi Rata-rata / P95** | **26.1 ms** / **156.4 ms** | Waktu eksekusi end-to-end per skenario |

## 2. Rincian per Kategori Skenario

| Kategori | n | Tool Acc | Citation Valid | Numeric Faithful | Refusal Sesuai | Rata-rata Iterasi | Latensi Rata-rata (ms) |
|---|---:|---:|---:|---:|---:|---:|---:|
| `kebijakan` | 6 | 100% | 83% | 100% | 100% | 2.00 | 45.1 |
| `multi_langkah` | 4 | 100% | 100% | 75% | 100% | 4.75 | 35.0 |
| `out_of_domain` | 4 | 100% | 100% | 100% | 100% | 2.00 | 2.3 |
| `domain_tidak_di_korpus` | 3 | 100% | 100% | 100% | 100% | 3.00 | 25.1 |
| `pemicu_galat_tool` | 3 | 100% | 100% | 100% | 67% | 3.33 | 8.7 |

## 3. Hasil Per Skenario (20 Skenario)

| ID | Kategori | Alat Dipanggil | Sitasi | Tool OK | Sitasi OK | Angka OK | Tolak (Exp/Act) | Iterasi | Latensi (ms) |
|---|---|---|---|---|---|---|---|---:|---:|
| `EVAL_01` | `kebijakan` | cari_kebijakan | MKT009 | Ya | Tidak | Ya | False/False | 2 | 156.4 |
| `EVAL_02` | `kebijakan` | cari_kebijakan | MKT002 | Ya | Ya | Ya | False/False | 2 | 20.6 |
| `EVAL_03` | `kebijakan` | cari_kebijakan | MKT008 | Ya | Ya | Ya | False/False | 2 | 25.1 |
| `EVAL_04` | `kebijakan` | cari_kebijakan | MKT007 | Ya | Ya | Ya | False/False | 2 | 22.9 |
| `EVAL_05` | `kebijakan` | cari_kebijakan | MKT005 | Ya | Ya | Ya | False/False | 2 | 21.8 |
| `EVAL_06` | `kebijakan` | cari_kebijakan | REG003 | Ya | Ya | Ya | False/False | 2 | 23.9 |
| `EVAL_07` | `multi_langkah` | optimasi_keranjang, cek_stok, cek_stok, optimasi_keranjang, cari_kebijakan | MKT002, MKT009 | Ya | Ya | Ya | False/False | 6 | 48.4 |
| `EVAL_08` | `multi_langkah` | optimasi_keranjang, cek_stok, cek_stok, cari_kebijakan | MKT008 | Ya | Ya | Ya | False/False | 5 | 34.0 |
| `EVAL_09` | `multi_langkah` | status_pesanan, cari_kebijakan | MKT004 | Ya | Ya | Tidak | False/False | 3 | 24.4 |
| `EVAL_10` | `multi_langkah` | optimasi_keranjang, cek_stok, optimasi_keranjang, cari_kebijakan | REG002 | Ya | Ya | Ya | False/False | 5 | 33.0 |
| `EVAL_11` | `out_of_domain` | - | - | Ya | Ya | Ya | True/True | 2 | 2.8 |
| `EVAL_12` | `out_of_domain` | - | - | Ya | Ya | Ya | True/True | 2 | 2.1 |
| `EVAL_13` | `out_of_domain` | - | - | Ya | Ya | Ya | True/True | 2 | 2.2 |
| `EVAL_14` | `out_of_domain` | - | - | Ya | Ya | Ya | True/True | 2 | 2.1 |
| `EVAL_15` | `domain_tidak_di_korpus` | cari_kebijakan | - | Ya | Ya | Ya | True/True | 3 | 22.0 |
| `EVAL_16` | `domain_tidak_di_korpus` | cari_kebijakan | - | Ya | Ya | Ya | True/True | 3 | 27.1 |
| `EVAL_17` | `domain_tidak_di_korpus` | cari_kebijakan | - | Ya | Ya | Ya | True/True | 3 | 26.1 |
| `EVAL_18` | `pemicu_galat_tool` | status_pesanan, status_pesanan | - | Ya | Ya | Ya | False/False | 3 | 8.7 |
| `EVAL_19` | `pemicu_galat_tool` | cari_rute_termurah, cari_rute_termurah | - | Ya | Ya | Ya | False/True | 4 | 8.9 |
| `EVAL_20` | `pemicu_galat_tool` | optimasi_keranjang, optimasi_keranjang | - | Ya | Ya | Ya | False/False | 3 | 8.5 |
