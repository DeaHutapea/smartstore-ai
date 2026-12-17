"""Server alat bisnis berbasis FastMCP (Milestone 4).

Jalankan sebagai server stdio:  uv run python -m src.agent.mcp_server   (dari akar repositori)
                          atau:  uv run python src/agent/mcp_server.py

Kontrak (berlaku untuk keempat alat):
  * Input dibatasi di tingkat protokol oleh JSON Schema (enum untuk produk/penjual/kota, minimum/maximum
    untuk angka, pattern untuk ID pesanan, batas panjang daftar). Klien MCP mana pun dapat memvalidasi
    sebelum memanggil; panggilan yang melanggar skema ditolak server sebelum fungsi alat berjalan.
  * Validasi runtime di business_tools.py tetap berlaku sebagai lapis kedua.
  * Output terstruktur (outputSchema dari model Pydantic). Semua alat mengembalikan {ok, error_code, message, ...}.
    error_code: INVALID_ARGUMENT | NOT_FOUND | INFEASIBLE | INTERNAL_ERROR. Traceback tidak pernah dikirim ke klien.
  * Alat bersifat baca-saja (readOnlyHint) dan tidak mengubah basis data.

CATATAN: berkas ini sengaja TIDAK memakai `from __future__ import annotations`; FastMCP membangun skema dari
anotasi nyata, sehingga tipe Literal/Annotated harus dievaluasi saat definisi.
"""

import atexit
import logging
import sys
from pathlib import Path
from typing import Annotated, Literal

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from fastmcp import FastMCP  # noqa: E402
from pydantic import BaseModel, BeforeValidator, ConfigDict, Field  # noqa: E402

from agent import business_tools as bt  # noqa: E402
from knowledge.catalog_loader import load_cart_catalog  # noqa: E402
from search.price_search import CITY_COORDS  # noqa: E402

log = logging.getLogger("smartstore.mcp")

# ---------------------------------------------------------------------------
# Tipe input (sumber kebenaran: katalog dan graf kota, jadi skema ikut berubah bila data berubah)
# ---------------------------------------------------------------------------

_CATALOG = load_cart_catalog()
_PRODUCTS = tuple(_CATALOG)
_SELLERS = tuple(sorted({o.seller for offers in _CATALOG.values() for o in offers}))
_CITIES = tuple(CITY_COORDS)

Produk = Literal[_PRODUCTS]  # type: ignore[valid-type]
Penjual = Literal[_SELLERS]  # type: ignore[valid-type]
Kota = Literal[_CITIES]  # type: ignore[valid-type]

def _no_bool(value):
    """Pydantic (mode lax) mengubah true menjadi 1; di sini bool ditolak untuk semua parameter bilangan bulat."""
    if isinstance(value, bool):
        raise ValueError("harus bilangan bulat, bukan boolean")
    return value


IdPesanan = Annotated[str, Field(
    pattern=r"^SS-[0-9]{4}$", min_length=7, max_length=7,
    description="ID pesanan berformat SS- diikuti empat digit ASCII, contoh SS-1001.",
    examples=["SS-1001"])]
AnggaranRibu = Annotated[int, Field(
    ge=1, le=bt.MAX_BUDGET_RIBU,
    description="Anggaran maksimum dalam ribuan Rupiah (Rp5.000.000 = 5000)."), BeforeValidator(_no_bool)]
TenggatHari = Annotated[int, Field(
    ge=1, le=bt.MAX_DEADLINE_DAYS,
    description="Batas waktu pengiriman dalam hari (1-30)."), BeforeValidator(_no_bool)]
Kecualikan = Annotated[str, Field(
    pattern=r"^(?:" + "|".join(_PRODUCTS) + r"):(?:" + "|".join(_SELLERS) + r")$",
    description="Pasangan 'Produk:Penjual' yang tidak boleh dipilih, contoh 'Laptop:GadgetPro'.")]
ErrorCode = Literal["INVALID_ARGUMENT", "NOT_FOUND", "INFEASIBLE", "INTERNAL_ERROR"]


# ---------------------------------------------------------------------------
# Model output (menjadi outputSchema)
# ---------------------------------------------------------------------------

class _Response(BaseModel):
    model_config = ConfigDict(extra="forbid")  # drift antara alat dan skema terdeteksi, bukan hilang diam-diam

    ok: bool = Field(description="true bila alat berhasil; false bila ada galat (lihat error_code dan message).")
    error_code: ErrorCode | None = Field(None, description="Terisi hanya bila ok=false.")
    message: str | None = Field(None, description="Penjelasan galat yang dapat dipakai untuk memperbaiki panggilan.")
    note: str | None = Field(None, description="Catatan, mis. bahwa data bersifat simulasi.")


class RouteResponse(_Response):
    goal_city: str | None = None
    found: bool | None = None
    path: list[str] | None = Field(None, description="Urutan simpul A* dari awal sampai kota tujuan.")
    total_cost_ribu: float | None = Field(None, description="Total biaya termurah, ribuan Rupiah.")
    nodes_expanded: int | None = None
    unit: str | None = None


class SelectedSeller(BaseModel):
    model_config = ConfigDict(extra="forbid")

    produk: str
    penjual: str
    jumlah: int
    harga_ribu: int = Field(description="Harga untuk seluruh jumlah (harga satuan x jumlah), ribuan Rupiah.")
    kota: str
    hari_kirim: int
    stok: int | None = Field(None, description="Stok penjual saat dioptimasi.")


class CartResponse(_Response):
    status: str | None = None
    penjual_terpilih: list[SelectedSeller] | None = None
    subtotal_ribu: int | None = Field(None, description="Jumlah harga barang tanpa ongkir.")
    ongkir_ribu: int | None = Field(None, description="Total ongkir setelah aturan gratis ongkir per penjual.")
    total_ribu: int | None = Field(None, description="subtotal_ribu + ongkir_ribu.")
    nodes_visited: int | None = None
    unit: str | None = None


class StockItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    seller: str
    stock: int
    available: bool


class StockResponse(_Response):
    product: str | None = None
    items: list[StockItem] | None = None


class OrderResponse(_Response):
    order_id: str | None = None
    found: bool | None = None
    product: str | None = None
    seller: str | None = None
    qty: int | None = None
    status: str | None = None
    current_city: str | None = None


def _run(model, fn, **kwargs):
    """Jalankan fungsi bisnis dan ubah SEMUA hasil/galat menjadi model respons. Tidak pernah melempar."""
    try:
        return model(ok=True, **fn(**kwargs))
    except bt.ToolError as e:
        return model(ok=False, error_code=e.code, message=str(e))
    except Exception:  # noqa: BLE001 - detail hanya ke log server (stderr), tidak ke klien
        log.exception("Kesalahan tak terduga pada alat")
        return model(ok=False, error_code="INTERNAL_ERROR", message="Terjadi kesalahan internal pada alat.")


_READ_ONLY = {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False}


def create_server(db: bt.StoreDB | None = None) -> FastMCP:
    owns_db = db is None
    db = db or bt.StoreDB()
    if owns_db:
        atexit.register(db.close)  # tutup koneksi SQLite saat proses server berakhir
    mcp = FastMCP("SmartStore AI Tools")

    @mcp.tool(annotations={"title": "Rute dan biaya termurah (A*)", **_READ_ONLY})
    def cari_rute_termurah(
        kota_tujuan: Annotated[Kota, Field(description="Kota tujuan pengiriman.")],
    ) -> RouteResponse:
        """Hitung total biaya termurah (harga produk + biaya distribusi) untuk mengirim produk ke satu kota
        tujuan memakai algoritma A* (Milestone 1). Gunakan untuk pertanyaan biaya pengiriman ke suatu kota,
        bukan untuk memilih penjual per produk. Data biaya adalah simulasi. Angka dalam ribuan Rupiah."""
        return _run(RouteResponse, bt.search_cheapest_route, goal_city=kota_tujuan)

    @mcp.tool(annotations={"title": "Optimasi keranjang belanja (CSP)", **_READ_ONLY})
    def optimasi_keranjang(
        produk: Annotated[list[Produk], Field(min_length=1, max_length=bt.MAX_ITEMS,
                                              description="Produk yang dibeli, tanpa duplikat.")],
        anggaran_ribu: AnggaranRibu,
        tenggat_hari: TenggatHari,
        kecualikan: Annotated[list[Kecualikan], Field(max_length=bt.MAX_EXCLUDE)] | None = None,
        jumlah: Annotated[list[Annotated[int, Field(ge=1, le=bt.MAX_QTY), BeforeValidator(_no_bool)]], Field(
            max_length=bt.MAX_ITEMS,
            description="Opsional: jumlah unit per produk, urutan sama dengan `produk`. Bawaan 1 unit tiap produk.")] | None = None,
    ) -> CartResponse:
        """Pilih SATU penjual untuk tiap produk dengan total biaya (harga + ongkir) terendah yang tidak melewati
        anggaran dan tenggat pengiriman, memakai CSP (Milestone 2). Stok DIPERIKSA otomatis dari basis data:
        penjual yang stoknya kurang dari jumlah yang dibutuhkan tidak akan dipilih, jadi cek_stok tidak perlu
        dipanggil lagi untuk penjual terpilih. Mengembalikan subtotal_ribu, ongkir_ribu, total_ribu, dan
        penjual_terpilih (beserta stok). Bila tidak ada solusi: error_code INFEASIBLE dengan alasannya.
        `kecualikan` opsional untuk menolak pasangan 'Produk:Penjual' tertentu. Angka dalam ribuan Rupiah."""
        return _run(CartResponse, db.optimize_cart, items=produk, budget_ribu=anggaran_ribu,
                    deadline_days=tenggat_hari, exclude=kecualikan, quantities=jumlah)

    @mcp.tool(annotations={"title": "Cek stok produk", **_READ_ONLY})
    def cek_stok(
        produk: Annotated[Produk, Field(description="Produk yang dicek.")],
        penjual: Annotated[Penjual, Field(description="Opsional: batasi pada satu penjual.")] | None = None,
    ) -> StockResponse:
        """Tampilkan stok produk per penjual dari basis data. Tanpa `penjual`, semua penjual produk itu
        ditampilkan. Penjual yang tidak menjual produk itu menghasilkan INVALID_ARGUMENT berisi daftar penjual
        yang valid. Data stok adalah simulasi."""
        return _run(StockResponse, db.check_stock, product=produk, seller=penjual)

    @mcp.tool(annotations={"title": "Status pesanan", **_READ_ONLY})
    def status_pesanan(id_pesanan: IdPesanan) -> OrderResponse:
        """Cek status pesanan (DIPROSES, DIKIRIM, SELESAI, DIBATALKAN) beserta kota posisi terakhir.
        ID yang formatnya benar tetapi tidak ada mengembalikan error_code NOT_FOUND. Data adalah simulasi."""
        return _run(OrderResponse, db.order_status, order_id=id_pesanan)

    return mcp


mcp = create_server()

if __name__ == "__main__":
    logging.basicConfig(stream=sys.stderr, level=logging.INFO)  # stdout dipakai protokol stdio
    mcp.run()
