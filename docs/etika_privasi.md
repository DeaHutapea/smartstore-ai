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
