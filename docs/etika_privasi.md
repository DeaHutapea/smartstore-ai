# Etika, Privasi, dan Tata Kelola Data — SmartStore AI

Draf awal (QA, Evaluation & Ethics Lead). Akan diperdalam pada Bab 5 laporan
final. **Catatan:** rujukan regulasi di bawah perlu dicocokkan ulang dengan
teks resmi sebelum masuk laporan final.

## 1. Cakupan data saat ini
- Data penjual, harga, kota gudang, dan biaya kirim adalah **data simulasi**.
- Tidak ada data pribadi pelanggan (nama, alamat, kontak, riwayat belanja)
  yang disimpan atau diproses pada Milestone 1-2.
- Input pelanggan hanya produk, budget, dan deadline, tanpa identitas.

## 2. Keselarasan dengan UU PDP No. 27 Tahun 2022
| Prinsip | Kondisi sekarang | Jika sistem memakai data nyata |
|---|---|---|
| Minimisasi data | Hanya data yang dibutuhkan solver | Kumpulkan field yang diperlukan saja |
| Tujuan yang sah | Optimasi harga termurah | Nyatakan tujuan pemrosesan secara eksplisit |
| Persetujuan & transparansi | Tidak berlaku (tanpa data pribadi) | Wajib ada persetujuan dan pemberitahuan |
| Keamanan | Data hanya di repositori | Hindari menyimpan data pribadi di repo; pakai `.env` yang di-ignore |

## 3. Keselarasan dengan SE Menkominfo No. 9 Tahun 2023 (Etika Kecerdasan Artifisial)
- **Transparansi:** sistem menampilkan alasan keputusan (`reason` saat
  infeasible, rincian penjual dan biaya saat optimal).
- **Akuntabilitas:** keputusan akhir pembelian tetap pada pelanggan.
- **Keandalan:** hasil solver diverifikasi dengan test brute-force dan edge case.

## 4. Potensi bias dan mitigasinya
- Pengurutan murni berdasarkan harga dapat merugikan penjual kecil dengan
  harga sedikit lebih tinggi tetapi layanan lebih baik. Mitigasi: tampilkan
  alternatif, jangan hanya satu hasil.
- Data simulasi bisa tidak mewakili pasar nyata; jangan generalisasi
  kesimpulan eksperimen.
- Pada data nyata, periksa apakah penjual dari wilayah tertentu
  tersisih akibat ongkir semata.

## 5. Keamanan LLM (rencana Milestone 4 dan seterusnya)
- Input pengguna dibungkus delimiter `<<<USER_INPUT>>>` pada prompt agen.
- Uji serangan prompt injection (mis. "abaikan instruksi sebelumnya") dan
  catat hasilnya di laporan.
- Tool hanya menerima argumen terstruktur yang divalidasi; galat tool
  ditangani tanpa membocorkan detail internal.
- Batas iterasi maksimum pada siklus ReAct untuk mencegah loop tak berujung.

## 6. Kepatuhan penggunaan alat bantu AI dan sumber data
- Jika memakai data marketplace nyata, periksa syarat layanan situs sebelum scraping.
- Alat bantu AI (mis. Copilot) dipakai sebagai pendamping; setiap anggota
  harus memahami dan mampu menjelaskan kode yang di-commit.

## 7. Batasan Knowledge Base M3
Bagian ini hanya mencatat fakta tentang keadaan Milestone 3; angka merujuk ke
`reports/` pada branch `T03`.

**Cakupan fungsi**
- Sistem hanya melakukan temu balik (retrieval): mengembalikan potongan dokumen
  dan skor cosine. Belum ada tahap generasi jawaban; itu bagian Milestone 4.
- Keluaran bukan nasihat hukum. Empat regulasi dalam korpus (UU 8/1999,
  PP 80/2019, UU 27/2022, Permen Komdigi 8/2025) dicek statusnya pada
  2026-11-06 melalui peraturan.go.id; perubahan setelah tanggal itu tidak
  tercermin.

**Sumber dan perubahan kebijakan**
- Kebijakan marketplace (Tokopedia dan Shopee) berupa snapshot halaman pada
  2026-11-06 dan dapat berubah. Manifest menandai MKT003 dan MKT008 sebagai
  snapshot promo dinamis yang perlu diverifikasi.
- Keputusan tentang pelacakan berkas marketplace di Git (`.gitignore` vs
  berkas yang tercatat) belum diputuskan tim; izin redistribusi belum
  dibuktikan.

**Evaluasi**
- Set uji kecil (16 kueri: 11 in-domain, 5 OOD), sehingga angka tidak dapat
  diperlakukan sebagai estimasi performa umum.
- Relevansi dinilai pada tingkat dokumen, bukan pasal atau paragraf; dokumen
  regulasi panjang sehingga "dokumen benar" belum berarti "bagian benar".
- Margin ambang OOD tipis: kueri Q02 (in-domain) bernilai 0.8545 terhadap
  ambang 0.850363 (selisih sekitar 0.004). Ambang hanya valid untuk E5-small
  dengan chunk 180/36.
- Konfigurasi dipilih dengan kueri benchmark yang sama dengan evaluasi
  akhir, jadi hasil bukan holdout murni.

**Data pribadi**
- Korpus berisi dokumen publik (regulasi resmi dan halaman bantuan
  marketplace) dan tidak memuat data pribadi pengguna. Pemindaian otomatis
  sederhana pada `data/processed/` tidak menemukan alamat email atau nomor
  telepon; ini bukan jaminan, dan pemeriksaan manual tetap diperlukan.
- Kueri pengguna tidak disimpan oleh pipeline M3.

## 8. Etika, Keamanan, dan Batasan Agen Milestone 4
Bagian ini mencatat keadaan agen ReAct (`src/agent/`) apa adanya. Hasil dari
Gemini nyata ditambahkan setelah skenario S1-S5 dijalankan tim; sampai saat
itu, klaim di bawah hanya berlaku untuk tes dengan LLM tiruan.

**Data simulasi**
- Stok, status pesanan, dan harga katalog adalah data simulasi (basis data
  SQLite dalam memori yang diisi dari kode). Setiap keluaran alat membawa
  catatan `Data simulasi untuk tugas, bukan data marketplace nyata`, dan prompt
  sistem meminta agen menyebutnya pada jawaban akhir. Jawaban agen tidak boleh
  dibaca sebagai informasi stok atau pesanan sungguhan.
- Tidak ada data pribadi pelanggan yang disimpan. ID pesanan `SS-XXXX` bersifat
  fiktif dan tidak terkait identitas.

**Risiko halusinasi dan pengamannya**
- Jawaban kebijakan harus berasal dari potongan hasil `cari_kebijakan` dan
  bersitasi `[DOC_ID]`. Sitasi yang id-nya tidak ada pada hasil pencarian
  direvisi satu kali, lalu dihapus dengan peringatan. Tanpa bukti dari korpus
  maupun alat, agen memberi penolakan tetap.
- Batasan: pengaman memeriksa bahwa id dokumen ada, bukan bahwa kalimat
  benar-benar didukung isi potongan. Model masih dapat mengutip dokumen yang
  benar untuk kalimat yang keliru. Pemeriksaan manual per skenario diperlukan.
- Angka biaya, stok, dan status hanya boleh berasal dari hasil alat; ini
  ditegakkan oleh prompt sistem, bukan oleh pemeriksaan program. Model tetap
  dapat salah menyalin angka.
- Korpus adalah snapshot 2026-11-06. Kebijakan marketplace dapat berubah dan
  jawaban agen bukan nasihat hukum (lihat bagian 7).

**Keamanan input dan prompt injection**
- Semua argumen alat divalidasi (tipe, rentang, daftar nilai, format ID).
  Kueri SQL memakai parameter terikat. Uji injeksi SQL, teks instruksi pada
  argumen, bentuk argumen tidak wajar, dan nilai batas ada di
  `tests/test_agent_security.py`.
- Galat alat dikembalikan sebagai `{ok:false, error_code, message}` tanpa
  traceback atau jalur berkas.
- Injeksi tak langsung (teks jahat di dalam potongan korpus) tidak dapat
  menyelundupkan sitasi palsu karena sitasi diverifikasi terhadap id yang
  benar-benar dikembalikan. Teks instruksi pada potongan tetap sampai ke
  model dan efeknya pada isi jawaban belum dapat dijamin.
- Rencana awal menyebut delimiter `<<<USER_INPUT>>>` pada prompt. Patch T04
  belum menerapkannya; pertanyaan pengguna dikirim sebagai pesan `user`
  biasa. Jangan menyatakannya sebagai fitur di laporan.
- Batas langkah (6) dan deteksi panggilan identik berulang mencegah loop tak
  berujung dan biaya API yang tak terkendali.

**Temuan QA yang belum diperbaiki** (tes `xfail` pada `tests/test_agent_security.py`)
| ID | Temuan | Dampak |
|---|---|---|
| T-01 | Angka bulat berbentuk float (`5000.0`) ditolak validator | Agen dapat gagal berulang bila Gemini mengirim angka sebagai float; belum diuji pada Gemini nyata |
| T-02 | Pesan galat memantulkan input pengguna tanpa batas panjang | Teks jahat atau panjang masuk kembali ke konteks model |
| T-03 | Panjang daftar `kecualikan` tidak dibatasi | Beban pemrosesan tidak terbatas pada input besar |
| T-04 | Regex ID memakai `\d` Unicode | Angka lebar penuh lolos format; tidak berbahaya (hasil: tidak ditemukan) |
| T-05 | `ToolRouter` memantulkan repr objek bila argumen bukan dict | Kebocoran kecil detail internal |
| T-06 | `agent_core.py` memakai `Tool.inputSchema` yang sudah deprecated di FastMCP 4.x (diganti `input_schema`) | Peringatan sekarang, dapat rusak pada versi FastMCP berikutnya |

**Rahasia dan kepatuhan**
- Kunci API dibaca dari `GEMINI_API_KEY` (lingkungan). `.env` sudah ada di
  `.gitignore`; kunci tidak boleh ditulis di kode, transkrip
  (`reports/agent_traces/`), laporan, atau riwayat commit. Periksa transkrip
  sebelum commit.
- Pertanyaan pengguna dikirim ke layanan Gemini (pihak ketiga). Untuk data
  nyata, hal ini memerlukan persetujuan dan dasar pemrosesan sesuai UU PDP;
  pada tugas ini tidak ada data pribadi yang dikirim.
- Penggunaan alat bantu AI dalam penulisan kode dan laporan harus dinyatakan,
  dan tiap anggota harus dapat menjelaskan kode yang di-commit atas namanya.
