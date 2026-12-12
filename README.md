# SmartStore AI — Sistem Pencarian Harga Termurah E-Commerce

![Python](https://img.shields.io/badge/python-3.11%2B-blue)
![Package manager](https://img.shields.io/badge/package%20manager-uv-purple)
![Tests](https://img.shields.io/badge/tests-pytest-green)
![License](https://img.shields.io/badge/license-MIT-lightgrey)
![Milestone](https://img.shields.io/badge/milestone-1--3%20implementasi-yellow)

Proyek Akhir mata kuliah **10S3001 - Kecerdasan Buatan**, Program Studi
Sarjana Sistem Informasi, Institut Teknologi Del (Semester Gasal 2026/2027).

Tema besar: *Enterprise AI Assistant / Copilot* — mengintegrasikan
penalaran simbolik, machine learning, dan generative agentic AI untuk
solusi sistem informasi bisnis.

## Domain Bisnis
Purwarupa sistem cerdas untuk platform marketplace multi-penjual, yang
membantu pelanggan menemukan **kombinasi harga termurah** (harga produk +
ongkos kirim) saat membeli satu produk maupun berbelanja banyak produk
sekaligus dalam satu keranjang, dengan mempertimbangkan batasan bisnis
nyata (budget, tenggat pengiriman, gratis ongkir per penjual).

Lihat [`docs/problem_framing.md`](docs/problem_framing.md) (termasuk
formulasi formal ruang keadaan Milestone 1), [`docs/peas.md`](docs/peas.md),
dan [`docs/csp_formulation.md`](docs/csp_formulation.md) (formulasi formal
CSP Milestone 2) untuk detail lengkap. Berkas laporan milestone tidak disimpan di repositori ini.

> Catatan data: data penjual/harga untuk M1-M2 (`data/cart_catalog.json`)
> tetap data simulasi. Milestone 3 menambah korpus dokumen kebijakan
> (`data/corpus/`) untuk knowledge base; korpus ini tidak mengganti katalog
> harga dan tidak mengubah logika algoritma search/CSP.

## Tim & Peran

| Nama | NIM | Peran |
|------|-----|-------|
| Dea Anggreany Hutapea | 12S24053 | AI Architect & Model Lead |
| Rospika Sarah Yosefin Siregar | 12S24008 | Data & Knowledge Engineer |
| Fredrick Laurensius Aritonang | 12S24001 | Integration & Interface Engineer / QA & Ethics Lead |

> Tim beranggotakan 3 orang — Fredrick merangkap peran Integration &
> Interface Engineer sekaligus QA, Evaluation & Ethics Lead.

**Kelompok:** Grup 14  
**Dosen pengampu:** Samuel Indra Gunawan Situmeang  
**Semester:** Gasal 2026/2027  
**Repositori:** [DeaHutapea/smartstore-ai](https://github.com/DeaHutapea/smartstore-ai)

## Struktur Repositori

```
.
├── data/
│   └── cart_catalog.json     # Katalog penjual (data simulasi) format JSON
├── docs/
│   ├── architecture.md       # Arsitektur 5-lapis + status per lapisan
│   ├── data_schema.md        # Skema data katalog
│   ├── etika_privasi.md      # Etika, privasi (UU PDP), bias, keamanan
│   ├── problem_framing.md    # Business problem framing + formulasi formal search
│   ├── peas.md               # Spesifikasi formal PEAS
│   ├── csp_formulation.md    # Pemodelan matematis formal CSP (Milestone 2)
│   ├── corpus_sources.md     # Sumber & status korpus M3
│   └── template_laporan_evaluasi.md # Template lama (tidak dipakai pipeline M3)
├── src/
│   ├── search/
│   │   └── price_search.py   # M1: Baseline UCS & A* — harga total termurah
│   ├── csp/
│   │   └── cart_solver.py    # M2: CSP solver — optimasi keranjang multi-produk
│   └── knowledge/
│       ├── catalog_loader.py # Loader + validasi katalog JSON
│       ├── corpus_loader.py  # M3: manifest + pembersihan teks
│       ├── chunker.py        # M3: chunking berbasis kalimat + overlap
│       ├── embedder.py       # M3: Sentence-Transformers (E5 / MiniLM)
│       ├── vector_store.py   # M3: ChromaDB persisten (cosine, metadata)
│       └── retriever.py      # M3: top-k + ambang penolakan OOD
├── scripts/                  # M3: build_index, calibrate_threshold, run_benchmark,
│                             #     run_all, retrieve (CLI), measure_tokens
├── reports/                  # M3: hasil benchmark, kalibrasi, evaluasi
├── tests/
│   ├── test_price_search.py
│   ├── test_cart_solver.py
│   ├── test_cart_edge_cases.py   # Kasus ekstrem (boundary, keranjang kosong, dll.)
│   ├── test_catalog_loader.py
│   ├── test_knowledge_base.py    # M3: korpus, chunker, retriever
│   └── test_retrieval_tools.py   # M3: filter metadata, metrik, build_rows, CLI
├── LICENSE
├── pyproject.toml
└── .gitignore
```

## Arsitektur Milestone 1–2

```mermaid
flowchart LR
    U["Input pelanggan"] --> M1["M1: UCS / A*"]
    P["Produk, penjual, harga"] --> M1
    R["Graf kota & ongkir"] --> M1
    M1 --> S1["Penjual + rute + biaya minimum"]
    C["Keranjang & katalog Offer"] --> M2["M2: CSP solver"]
    B["Budget & deadline"] --> M2
    M2 --> S2["Alokasi optimal atau infeasible"]
```

Semua nilai biaya pada data contoh disimpan dalam **ribuan Rupiah**. Data
katalog yang tersedia saat ini adalah data simulasi di dalam kode, bukan
dataset marketplace eksternal.

## Status Milestone

### Milestone 1 (revisi) — Baseline Search
- [x] Problem framing & PEAS direvisi ke domain harga termurah
- [x] Baseline search UCS & A* — cari kombinasi penjual+ongkir termurah
      untuk satu produk (multi-source shortest path)
- [x] Unit test (pytest), termasuk verifikasi heuristik terhadap shortest
      path semua pasangan kota

### Milestone 2 — Business Constraint Solver (CSP)
- [x] Pemodelan CSP formal: Variables (produk di keranjang), Domain
      (penjual per produk), Constraints (unary: deadline; binary: selisih
      lama kirim antar produk; global: budget)
- [x] AC-3 (propagasi batasan biner) + node consistency (filter deadline)
- [x] Backtracking Search dengan MRV, LCV (jumlah opsi kompatibel
      terbanyak), forward checking, dan branch-and-bound
- [x] Analisis sensitivitas median 5 pengulangan: waktu dan node yang
      dikunjungi saat ukuran keranjang bertambah
- [x] Unit test termasuk kasus ekstrem (budget sangat kecil, deadline
      sangat ketat → infeasible) serta perbandingan dengan brute-force


## Cara Menjalankan (Astral `uv`)

```bash
# Install dependensi & buat virtual environment
uv sync

# Jalankan demo baseline search (Milestone 1)
uv run python src/search/price_search.py

# Jalankan demo CSP solver (Milestone 2)
uv run python src/csp/cart_solver.py

# Jalankan seluruh test otomatis
uv run pytest -v
```

Sebelum dikumpulkan, ekspor laporan ke PDF sesuai instruksi tugas dan
tambahkan tautan tag GitHub setelah tag milestone benar-benar dibuat.
Repositori sudah berisi lisensi MIT; pastikan pilihan lisensi tersebut
disetujui seluruh anggota.

Kalau belum punya `uv`, install dulu: https://docs.astral.sh/uv/getting-started/installation/

### Troubleshooting `uv sync`

| Masalah | Solusi |
|---|---|
| `uv: command not found` / `'uv' is not recognized` | `uv` belum terpasang atau belum masuk `PATH`. Install, lalu tutup dan buka ulang terminal. |
| Gagal karena versi Python | Proyek butuh Python `>=3.11`. Jalankan `uv python install 3.12` lalu `uv sync`. |
| Gagal mengunduh paket (timeout) | Cek koneksi atau proxy, lalu `uv cache clean` dan `uv sync` lagi. |
| Virtual environment rusak | Hapus `.venv` (PowerShell: `Remove-Item -Recurse -Force .venv`), lalu `uv sync`. |
| `ModuleNotFoundError: pytest` | Jalankan lewat `uv run pytest -v`, bukan `pytest` langsung. |
| `uv.lock` tidak sinkron | Setelah mengubah `pyproject.toml`: `uv lock`, `uv sync`, commit keduanya. |

## Milestone 3 — Knowledge Base & Vector Semantic Search

```bash
uv sync
uv run python scripts/run_all.py                      # ablation, kalibrasi OOD, retrieval, dan evaluasi
uv run pytest -v
```

Modul di `src/knowledge/`: `corpus_loader.py` (manifest + pembersihan), `chunker.py`
(word-aware + overlap), `embedder.py` (Sentence-Transformers), `vector_store.py`
(ChromaDB persisten, cosine, metadata), `retriever.py` (top-k + ambang OOD).
Korpus terdaftar pada `data/corpus/corpus_manifest.csv`; sumber marketplace
perlu disediakan lokal. Kueri benchmark ada di `data/benchmark_queries.json`,
dan set kalibrasi terpisah di `data/ood_calibration_queries.json`. Hasil
benchmark serta evaluasi disimpan di `reports/`.

Coba satu kueri (indeks harus sudah dibangun):

```bash
uv run python scripts/retrieve.py "cara klaim garansi produk rusak" --k 3
uv run python scripts/retrieve.py "kebijakan retur" --platform tokopedia
```

> Catatan: opsi `--platform`/`--category` adalah **filter metadata** pada
> pencarian vektor, bukan hybrid search penuh (tidak ada komponen leksikal/BM25).
> Ambang penolakan default (0.850363) hanya valid untuk E5 dengan chunk 180/36.

Berkas lama `data/benchmark_queries.csv`, `data/ground_truth.csv`, dan
`docs/template_laporan_evaluasi.md` tidak dipakai pipeline M3 (dipertahankan
apa adanya). Sumber di `data/corpus/marketplace/` dibutuhkan untuk
membangun ulang indeks dari clone baru.

## Roadmap Milestone Selanjutnya
- **Milestone 3 (W07):** Knowledge Base & Vector Search (ChromaDB) — implementasi
  ada di `src/knowledge/` dan `scripts/` (lihat bagian di atas)
- **Milestone 4 (W11):** Enterprise AI Agent Pipeline (ReAct + Gemini + FastMCP)
- **Milestone 5 (W13):** Dashboard interaktif Gradio
- **UAS (W15-16):** Showcase, live demo, laporan teknis final
