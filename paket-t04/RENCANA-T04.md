# Rencana T04 / Milestone 4 - SmartStore AI (Grup 14)

Status: PROTOTIPE di folder terpisah, BELUM diterapkan ke repo. Menunggu persetujuan ketua.

## 1. Yang dibuat, dijalankan, dan belum terverifikasi
| Item | Status |
|---|---|
| `src/agent/business_tools.py` (validasi argumen, A* M1, CSP M2, SQLite stok/pesanan simulasi) | Dibuat, diuji (pytest) |
| `src/agent/mcp_server.py` (FastMCP, 4 alat, galat terstruktur) | Dibuat, diuji via klien in-memory |
| `src/agent/agent_core.py` (ReAct, guardrail, sitasi, GeminiLLM) | Dibuat; loop diuji dengan LLM tiruan |
| `scripts/run_agent.py` (S1-S5, transkrip ke `reports/agent_traces/`) | Dibuat; BELUM dijalankan |
| Panggilan Gemini 2.5 Flash nyata | BELUM terverifikasi (sandbox saya tanpa API key/jaringan). `GeminiLLM` ditulis dari pemeriksaan skema SDK `google-genai` 3.9.0, perlu uji nyata |
| Retrieval E5 nyata di agen | BELUM terverifikasi (perlu indeks lokal M3) |
Hasil tes: 33 tes lama + 30 tes baru = 63 lulus. Patch bisa diterapkan bersih ke baseline T03 (`patch -p1`). Patch ini TIDAK bergantung pada patch M3 01-03, tetapi sebaiknya diterapkan setelah T03 final digabung.

## 2. Arsitektur
Pertanyaan -> ReActAgent (Gemini, function calling manual) -> ToolRouter:
- Alat MCP (FastMCP): `cari_rute_termurah` (A*), `optimasi_keranjang` (CSP, parameter `kecualikan`), `cek_stok`, `status_pesanan` (SQLite).
- Alat lokal RAG: `cari_kebijakan` -> Retriever M3 (ChromaDB, E5, filter metadata platform).
Observasi masuk lagi ke riwayat sampai model memberi jawaban akhir.

## 3. Pengaman (menjawab rubrik)
- ReAct 30%: batas langkah (6), deteksi panggilan identik berulang, thought/action/observation tercatat.
- MCP 40%: argumen divalidasi (tipe, rentang, enum nama, format `SS-XXXX`, daftar `kecualikan`); galat dikembalikan `{ok:false,error_code,message}` tanpa traceback; agen memperbaiki panggilan (koreksi diri).
- Grounded 30%: sitasi `[DOC_ID]` harus berasal dari hasil RAG; sitasi salah -> 1x revisi -> dihapus + peringatan; "Sumber:" otomatis (judul + URL); tanpa bukti korpus/alat -> penolakan tetap, walau model menjawab langsung.
Catatan jujur: sitasi diverifikasi ada/tidaknya id, BUKAN kebenaran kalimat terhadap isi potongan. Itu batasan yang perlu ditulis di laporan.

## 4. Skenario uji (dijalankan tim dengan Gemini nyata)
S1 multi-langkah (keranjang + stok + replan bila stok 0 + kebijakan retur), S2 argumen salah "Bandung Raya", S3 OOD "presiden AS", S4 status SS-1001 dan SS-9999, S5 refund Tokopedia dengan sitasi.
Data stok/pesanan/harga katalog = simulasi; wajib ditulis begitu di laporan.

## 5. Pembagian tugas (usulan, ketua yang menetapkan)
- Dea (AI Architect): terapkan patch di cabang sendiri, `uv add fastmcp google-genai`, uji `GeminiLLM` nyata, perbaiki bila skema/thought-signature bermasalah, jalankan S1-S5.
- Rospika (Data & Knowledge): pastikan indeks M3 benar, periksa kualitas kutipan per skenario (apakah isi potongan mendukung kalimat), usul kueri kebijakan tambahan; data seed stok/pesanan.
- Fredrick (Integrasi/QA/Etika): tes tambahan (injeksi pada argumen, batas), uji ketahanan MCP, bagian etika (data simulasi, halusinasi, kunci API tidak di-commit), kompilasi laporan PDF `Grup14-Tugas04.pdf`.
Aturan: tiap anggota commit dengan akun GitHub sendiri; PR ke cabang T04 baru oleh ketua; jangan sentuh `main`.

## 6. Langkah menerapkan (setelah disetujui)
1. Pastikan T03 final sudah tergabung. 2. Buat cabang `T04` dari T03 (oleh ketua). 3. `git apply --check patches/04-t04-agent.patch` lalu `git apply`. 4. `uv add fastmcp google-genai`. 5. `uv run pytest` (harapan 63 lulus). 6. `export GEMINI_API_KEY=...` (jangan commit). 7. `uv run python scripts/run_agent.py --scenarios`.
Tenggat pengumpulan tidak tertulis di modul; cek di ecourse.del.ac.id.
