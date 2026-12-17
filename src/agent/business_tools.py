"""Alat bisnis murni (tanpa MCP) yang membungkus modul Milestone 1-2 dan basis data SQLite simulasi.

Semua validasi argumen ada di sini, sehingga dapat diuji tanpa server MCP. Data stok dan pesanan
adalah DATA SIMULASI untuk keperluan tugas (bukan data marketplace nyata).

Kode galat (atribut `code` pada setiap ToolError), dipakai konsisten oleh semua alat:
  INVALID_ARGUMENT : argumen salah tipe/rentang/format/nilai.
  NOT_FOUND        : argumen valid, tetapi datanya tidak ada (mis. pesanan SS-9999).
  INFEASIBLE       : argumen valid, tetapi tidak ada solusi (anggaran/tenggat/stok tidak cukup).
  INTERNAL_ERROR   : kegagalan tak terduga; pesan selalu generik, tanpa traceback.
"""

from __future__ import annotations

import math
import re
import sqlite3
import threading
from dataclasses import replace

from csp.cart_solver import Offer, solve_cart
from knowledge.catalog_loader import load_cart_catalog
from search.price_search import CITY_COORDS, a_star_search

MAX_ITEMS = 10
MAX_BUDGET_RIBU = 1_000_000
MAX_DEADLINE_DAYS = 30
MAX_QTY = 100
MAX_EXCLUDE = 30            # <= produk x penjual pada katalog; mencegah daftar raksasa
MAX_TEXT_LEN = 100          # panjang maksimum argumen teks
CLIP_LEN = 40               # panjang nilai yang boleh dipantulkan kembali ke pesan galat
ORDER_ID_RE = re.compile(r"SS-[0-9]{4}")  # fullmatch; hanya digit ASCII (bukan \d Unicode)
SQLITE_TIMEOUT_S = 5.0

# Data simulasi (ditandai jelas di keluaran alat).
STOCK_SEED: dict[tuple[str, str], int] = {
    ("Laptop", "TokoAndi"): 4, ("Laptop", "GadgetPro"): 0, ("Laptop", "MegaStore"): 2,
    ("Mouse", "TokoAndi"): 25, ("Mouse", "BudiElektronik"): 12, ("Mouse", "MegaStore"): 0,
    ("Keyboard", "GadgetPro"): 7, ("Keyboard", "BudiElektronik"): 9, ("Keyboard", "MegaStore"): 3,
}
ORDERS_SEED = [
    ("SS-1001", "Laptop", "TokoAndi", 1, "DIKIRIM", "Semarang"),
    ("SS-1002", "Mouse", "BudiElektronik", 2, "DIPROSES", "Yogyakarta"),
    ("SS-1003", "Keyboard", "MegaStore", 1, "SELESAI", "Surabaya"),
    ("SS-1004", "Laptop", "MegaStore", 1, "DIBATALKAN", "Surabaya"),
    ("SS-1005", "Laptop", "MegaStore", 1, "DIKIRIM", "Bandung"),
    ("SS-1006", "Mouse", "TokoAndi", 3, "SELESAI", "Malang"),
]
SIM_NOTE = "Data simulasi untuk tugas, bukan data marketplace nyata."


# ---------------------------------------------------------------------------
# Galat terstruktur
# ---------------------------------------------------------------------------

class ToolError(Exception):
    """Dasar semua galat alat yang BOLEH dikirim ke agen. Pesannya ditulis agar agen dapat memperbaiki panggilan."""

    code = "INTERNAL_ERROR"


class ToolInputError(ToolError, ValueError):
    code = "INVALID_ARGUMENT"


class ToolNotFoundError(ToolError):
    code = "NOT_FOUND"


class ToolInfeasibleError(ToolError):
    code = "INFEASIBLE"


def _clip(value) -> str:
    """Bentuk aman untuk dipantulkan ke pesan galat: teks dipotong, tipe lain hanya disebut namanya."""
    if isinstance(value, str):
        text = value if len(value) <= CLIP_LEN else value[:CLIP_LEN] + "..."
        return repr(text)
    return f"<{type(value).__name__}>"


def _match(value, options: list[str], label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ToolInputError(f"{label} wajib berupa teks tidak kosong. Pilihan: {', '.join(sorted(options))}")
    if len(value) > MAX_TEXT_LEN:
        raise ToolInputError(f"{label} terlalu panjang (maksimal {MAX_TEXT_LEN} karakter)")
    for opt in options:
        if opt.lower() == value.strip().lower():
            return opt
    raise ToolInputError(f"{label} {_clip(value)} tidak dikenal. Pilihan yang valid: {', '.join(sorted(options))}")


def _bounded_int(value, label: str, minimum: int, maximum: int) -> int:
    """Bilangan bulat dalam rentang. Float bulat (5000.0, lazim dari LLM) diterima; bool dan pecahan ditolak."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ToolInputError(f"{label} harus bilangan bulat, bukan {type(value).__name__}")
    if isinstance(value, float):
        if not math.isfinite(value) or not value.is_integer():
            raise ToolInputError(f"{label} harus bilangan bulat tanpa pecahan")
        value = int(value)
    if not minimum <= value <= maximum:
        raise ToolInputError(f"{label} harus antara {minimum} dan {maximum}")
    return value


# ---------------------------------------------------------------------------
# Basis data SQLite simulasi (aman: context manager, timeout, kunci, parameter terikat)
# ---------------------------------------------------------------------------

class StoreDB:
    def __init__(self, path: str = ":memory:", catalog: dict[str, list[Offer]] | None = None,
                 timeout: float = SQLITE_TIMEOUT_S):
        self._lock = threading.RLock()
        self.conn: sqlite3.Connection | None = sqlite3.connect(path, timeout=timeout, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.catalog = catalog if catalog is not None else load_cart_catalog()
        self._init_schema()

    # -- siklus hidup -------------------------------------------------------
    def close(self) -> None:
        with self._lock:
            if self.conn is not None:
                self.conn.close()
                self.conn = None

    def __enter__(self) -> "StoreDB":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def _query(self, sql: str, params: tuple = ()) -> list[sqlite3.Row]:
        with self._lock:
            if self.conn is None:
                raise ToolError("Basis data tidak tersedia.")
            try:
                return self.conn.execute(sql, params).fetchall()
            except sqlite3.Error as e:  # jangan bocorkan detail SQL ke agen
                raise ToolError("Basis data tidak dapat diakses saat ini.") from e

    def _init_schema(self) -> None:
        with self._lock:
            c = self.conn
            try:
                c.execute("CREATE TABLE IF NOT EXISTS stock (product TEXT, seller TEXT, qty INTEGER, PRIMARY KEY (product, seller))")
                c.execute(
                    "CREATE TABLE IF NOT EXISTS orders (order_id TEXT PRIMARY KEY, product TEXT, seller TEXT, "
                    "qty INTEGER, status TEXT, current_city TEXT)"
                )
                if c.execute("SELECT COUNT(*) FROM stock").fetchone()[0] == 0:
                    for product, offers in self.catalog.items():
                        for o in offers:
                            c.execute("INSERT INTO stock VALUES (?,?,?)", (product, o.seller, STOCK_SEED.get((product, o.seller), 0)))
                if c.execute("SELECT COUNT(*) FROM orders").fetchone()[0] == 0:
                    c.executemany("INSERT INTO orders VALUES (?,?,?,?,?,?)", ORDERS_SEED)
                c.commit()
            except sqlite3.Error:
                c.close()
                self.conn = None
                raise

    # -- alat ---------------------------------------------------------------
    def stock_map(self) -> dict[tuple[str, str], int]:
        return {(r["product"], r["seller"]): r["qty"] for r in self._query("SELECT product, seller, qty FROM stock")}

    def check_stock(self, product: str, seller: str | None = None) -> dict:
        product = _match(product, list(self.catalog), "product")
        sellers = sorted({o.seller for o in self.catalog[product]})
        if seller is not None:
            seller = _match(seller, sellers, "seller")
        rows = self._query("SELECT seller, qty FROM stock WHERE product=? ORDER BY seller", (product,))
        items = [{"seller": r["seller"], "stock": r["qty"], "available": r["qty"] > 0} for r in rows if seller in (None, r["seller"])]
        return {"product": product, "items": items, "note": SIM_NOTE}

    def order_status(self, order_id: str) -> dict:
        if not isinstance(order_id, str) or len(order_id) > MAX_TEXT_LEN:
            raise ToolInputError("order_id harus berupa teks berformat SS-XXXX (empat digit), contoh: SS-1001")
        # isascii: .upper() pada Unicode dapat menghasilkan "SS" dari karakter lain (mis. "ß").
        oid = order_id.strip().upper() if order_id.isascii() else ""
        if not ORDER_ID_RE.fullmatch(oid):
            raise ToolInputError("order_id harus berformat SS-XXXX (empat digit ASCII), contoh: SS-1001")
        rows = self._query("SELECT * FROM orders WHERE order_id=?", (oid,))
        if not rows:
            raise ToolNotFoundError(f"Pesanan {oid} tidak ditemukan.")
        row = rows[0]
        return {"order_id": oid, "found": True, "product": row["product"], "seller": row["seller"], "qty": row["qty"],
                "status": row["status"], "current_city": row["current_city"], "note": SIM_NOTE}

    def optimize_cart(self, items, budget_ribu, deadline_days, exclude=None, quantities=None) -> dict:
        """Optimasi keranjang dengan stok dibaca dari SQLite (penjual berstok kurang dikeluarkan dari domain CSP)."""
        return optimize_cart(items, budget_ribu, deadline_days, exclude, catalog=self.catalog,
                             stock=self.stock_map(), quantities=quantities)


# ---------------------------------------------------------------------------
# Pembungkus Milestone 1 (A*) dan Milestone 2 (CSP)
# ---------------------------------------------------------------------------

def search_cheapest_route(goal_city: str) -> dict:
    """A* (Milestone 1): total biaya termurah membeli produk simulasi dan mengirimkannya ke kota tujuan."""
    city = _match(goal_city, list(CITY_COORDS), "goal_city")
    path, cost, expanded = a_star_search(city)
    if path is None:
        raise ToolNotFoundError(f"Tidak ada rute ke {city} pada graf distribusi.")
    return {"goal_city": city, "found": True, "path": path, "total_cost_ribu": cost,
            "nodes_expanded": expanded, "unit": "ribuan Rupiah", "note": SIM_NOTE}


def _parse_exclude(exclude, catalog: dict[str, list[Offer]]) -> set[tuple[str, str]]:
    if exclude is None:
        return set()
    if not isinstance(exclude, (list, tuple)):
        raise ToolInputError("exclude harus berupa daftar teks berformat 'Produk:Penjual', contoh ['Laptop:GadgetPro']")
    if len(exclude) > MAX_EXCLUDE:
        raise ToolInputError(f"exclude maksimal {MAX_EXCLUDE} entri")
    excluded: set[tuple[str, str]] = set()
    for e in exclude:
        if not isinstance(e, str) or ":" not in e or len(e) > MAX_TEXT_LEN:
            raise ToolInputError("exclude harus berisi teks berformat 'Produk:Penjual', contoh 'Laptop:GadgetPro'")
        p, s = (x.strip() for x in e.split(":", 1))
        p = _match(p, list(catalog), "produk pada exclude")
        s = _match(s, sorted({o.seller for o in catalog[p]}), f"penjual untuk {p} pada exclude")
        excluded.add((p, s))
    return excluded


def optimize_cart(items, budget_ribu, deadline_days, exclude=None,
                  catalog: dict[str, list[Offer]] | None = None,
                  stock: dict[tuple[str, str], int] | None = None,
                  quantities=None) -> dict:
    """CSP (Milestone 2): pilih satu penjual per produk dengan total biaya terendah.

    Domain tiap produk lebih dulu disaring: penjual yang dikecualikan dan penjual yang stoknya lebih kecil
    dari jumlah yang dibutuhkan dikeluarkan (batasan keras stok). `stock=None` berarti stok tidak diperiksa
    (dipakai tes solver murni). `quantities` sejajar dengan `items` (bawaan 1 unit per produk); harga
    tiap penawaran dikalikan jumlah sebelum masuk solver.
    Galat: ToolInputError (argumen), ToolInfeasibleError (tidak ada solusi).
    """
    catalog = catalog if catalog is not None else load_cart_catalog()
    if not isinstance(items, (list, tuple)) or not items:
        raise ToolInputError(f"items harus berupa daftar nama produk (tidak kosong). Produk tersedia: {', '.join(catalog)}")
    if len(items) > MAX_ITEMS:
        raise ToolInputError(f"items maksimal {MAX_ITEMS} produk")
    products = [_match(p, list(catalog), "produk") for p in items]
    if len(set(products)) != len(products):
        raise ToolInputError("items tidak boleh berisi produk yang sama dua kali")
    budget = _bounded_int(budget_ribu, "budget_ribu", 1, MAX_BUDGET_RIBU)
    deadline = _bounded_int(deadline_days, "deadline_days", 1, MAX_DEADLINE_DAYS)

    if quantities is None:
        qty = {p: 1 for p in products}
    else:
        if not isinstance(quantities, (list, tuple)) or len(quantities) != len(products):
            raise ToolInputError("jumlah harus berupa daftar bilangan bulat dengan panjang sama dengan daftar produk")
        qty = {p: _bounded_int(q, f"jumlah untuk {p}", 1, MAX_QTY) for p, q in zip(products, quantities)}

    excluded = _parse_exclude(exclude, catalog)

    sub: dict[str, list[Offer]] = {}
    for p in products:
        offers = []
        for o in catalog[p]:
            if (p, o.seller) in excluded:
                continue
            if stock is not None and stock.get((p, o.seller), 0) < qty[p]:
                continue
            offers.append(o if qty[p] == 1 else replace(o, price=o.price * qty[p]))
        sub[p] = offers
    empty = [p for p, offers in sub.items() if not offers]
    if empty:
        raise ToolInfeasibleError(
            "Tidak ada penjual yang dapat dipilih (dikecualikan atau stok kurang dari jumlah yang dibutuhkan) untuk: "
            + ", ".join(empty))

    result = solve_cart(sub, budget, deadline)
    if result["status"] != "optimal":
        raise ToolInfeasibleError(result["reason"])

    assignment: dict[str, Offer] = result["assignment"]
    subtotal = sum(o.price for o in assignment.values())
    total = result["total_cost"]
    selected = [{
        "produk": p, "penjual": o.seller, "jumlah": qty[p], "harga_ribu": o.price, "kota": o.city,
        "hari_kirim": o.delivery_days,
        "stok": None if stock is None else stock.get((p, o.seller), 0),
    } for p, o in assignment.items()]
    return {
        "status": "optimal",
        "penjual_terpilih": selected,
        "subtotal_ribu": subtotal,
        "ongkir_ribu": total - subtotal,
        "total_ribu": total,
        "nodes_visited": result["nodes_visited"],
        "unit": "ribuan Rupiah",
        "note": SIM_NOTE + (" Stok sudah diperiksa terhadap basis data." if stock is not None else " Stok tidak diperiksa."),
    }
