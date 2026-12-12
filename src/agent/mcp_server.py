"""Server alat bisnis berbasis FastMCP (Milestone 4).

Jalankan sebagai server stdio:  uv run python src/agent/mcp_server.py
Setiap alat mengembalikan objek terstruktur. Kesalahan argumen TIDAK membuat server crash: alat
mengembalikan {"ok": false, "error_code": ..., "message": ...} agar agen dapat memperbaiki panggilannya.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from fastmcp import FastMCP  # noqa: E402

from agent import business_tools as bt  # noqa: E402


def _safe(fn, **kwargs) -> dict:
    try:
        return {"ok": True, **fn(**kwargs)}
    except bt.ToolInputError as e:
        return {"ok": False, "error_code": e.code, "message": str(e)}
    except Exception:  # noqa: BLE001 - jangan bocorkan traceback ke agen
        return {"ok": False, "error_code": "INTERNAL_ERROR", "message": "Terjadi kesalahan internal pada alat."}


def create_server(db: bt.StoreDB | None = None) -> FastMCP:
    db = db or bt.StoreDB()
    mcp = FastMCP("SmartStore AI Tools")

    @mcp.tool
    def cari_rute_termurah(kota_tujuan: str) -> dict:
        """Cari total biaya termurah (harga produk + biaya distribusi) untuk mengirim produk ke kota tujuan memakai algoritma A* (Milestone 1). kota_tujuan: Jakarta, Bandung, Semarang, Surabaya, Yogyakarta, atau Malang."""
        return _safe(bt.search_cheapest_route, goal_city=kota_tujuan)

    @mcp.tool
    def optimasi_keranjang(produk: list[str], anggaran_ribu: int, tenggat_hari: int, kecualikan: list[str] | None = None) -> dict:
        """Pilih penjual untuk tiap produk dengan total biaya terendah (termasuk ongkir) di bawah anggaran (ribuan Rupiah) dan tenggat pengiriman (hari) memakai CSP (Milestone 2). Produk tersedia: Laptop, Mouse, Keyboard. kecualikan: daftar 'Produk:Penjual' yang tidak boleh dipilih (misalnya stok habis). Stok tidak diperiksa otomatis."""
        return _safe(bt.optimize_cart, items=produk, budget_ribu=anggaran_ribu, deadline_days=tenggat_hari, exclude=kecualikan)

    @mcp.tool
    def cek_stok(produk: str, penjual: str | None = None) -> dict:
        """Cek stok produk (Laptop, Mouse, atau Keyboard) pada basis data. Jika penjual tidak diisi, tampilkan semua penjual."""
        return _safe(db.check_stock, product=produk, seller=penjual)

    @mcp.tool
    def status_pesanan(id_pesanan: str) -> dict:
        """Cek status pesanan berdasarkan ID berformat SS-XXXX, contoh SS-1001."""
        return _safe(db.order_status, order_id=id_pesanan)

    return mcp


mcp = create_server()

if __name__ == "__main__":
    mcp.run()
