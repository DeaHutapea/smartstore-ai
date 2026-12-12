"""Alat bisnis murni (tanpa MCP) yang membungkus modul Milestone 1-2 dan basis data SQLite simulasi.

Semua validasi argumen ada di sini, sehingga dapat diuji tanpa server MCP. Data stok dan pesanan
adalah DATA SIMULASI untuk keperluan tugas (bukan data marketplace nyata).
"""

from __future__ import annotations

import re
import sqlite3
from dataclasses import asdict

from csp.cart_solver import Offer, solve_cart
from knowledge.catalog_loader import load_cart_catalog
from search.price_search import CITY_COORDS, a_star_search

MAX_ITEMS = 10
MAX_BUDGET_RIBU = 1_000_000
MAX_DEADLINE_DAYS = 30
ORDER_ID_RE = re.compile(r"^SS-\d{4}$")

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


class ToolInputError(ValueError):
    """Argumen alat tidak valid. Pesannya ditulis agar agen dapat memperbaiki panggilan."""

    code = "INVALID_ARGUMENT"


def _match(value: str, options: list[str], label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ToolInputError(f"{label} wajib berupa teks tidak kosong. Pilihan: {', '.join(sorted(options))}")
    for opt in options:
        if opt.lower() == value.strip().lower():
            return opt
    raise ToolInputError(f"{label} '{value}' tidak dikenal. Pilihan yang valid: {', '.join(sorted(options))}")


def _positive_int(value, label: str, maximum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ToolInputError(f"{label} harus bilangan bulat, bukan {type(value).__name__}")
    if not 1 <= value <= maximum:
        raise ToolInputError(f"{label} harus antara 1 dan {maximum}, diterima {value}")
    return value


# ---------------------------------------------------------------------------
# Basis data SQLite simulasi
# ---------------------------------------------------------------------------

class StoreDB:
    def __init__(self, path: str = ":memory:", catalog: dict[str, list[Offer]] | None = None):
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.catalog = catalog if catalog is not None else load_cart_catalog()
        self._init_schema()

    def _init_schema(self) -> None:
        c = self.conn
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

    def check_stock(self, product: str, seller: str | None = None) -> dict:
        products = list(self.catalog)
        product = _match(product, products, "product")
        sellers = sorted({o.seller for o in self.catalog[product]})
        if seller is not None:
            seller = _match(seller, sellers, "seller")
        rows = self.conn.execute("SELECT seller, qty FROM stock WHERE product=? ORDER BY seller", (product,)).fetchall()
        items = [{"seller": r["seller"], "stock": r["qty"], "available": r["qty"] > 0} for r in rows if seller in (None, r["seller"])]
        return {"product": product, "items": items, "note": SIM_NOTE}

    def order_status(self, order_id: str) -> dict:
        if not isinstance(order_id, str) or not ORDER_ID_RE.match(order_id.strip().upper()):
            raise ToolInputError("order_id harus berformat SS-XXXX (empat digit), contoh: SS-1001")
        oid = order_id.strip().upper()
        row = self.conn.execute("SELECT * FROM orders WHERE order_id=?", (oid,)).fetchone()
        if row is None:
            return {"order_id": oid, "found": False, "note": SIM_NOTE}
        return {"order_id": oid, "found": True, "product": row["product"], "seller": row["seller"], "qty": row["qty"],
                "status": row["status"], "current_city": row["current_city"], "note": SIM_NOTE}


# ---------------------------------------------------------------------------
# Pembungkus Milestone 1 (A*) dan Milestone 2 (CSP)
# ---------------------------------------------------------------------------

def search_cheapest_route(goal_city: str) -> dict:
    """A* (Milestone 1): total biaya termurah membeli produk simulasi dan mengirimkannya ke kota tujuan."""
    city = _match(goal_city, list(CITY_COORDS), "goal_city")
    path, cost, expanded = a_star_search(city)
    if path is None:
        return {"goal_city": city, "found": False}
    return {"goal_city": city, "found": True, "path": path, "total_cost_ribu": cost,
            "nodes_expanded": expanded, "unit": "ribuan Rupiah", "note": SIM_NOTE}


def optimize_cart(items: list[str], budget_ribu: int, deadline_days: int,
                  exclude: list[str] | None = None, catalog: dict[str, list[Offer]] | None = None) -> dict:
    """CSP (Milestone 2): pilih penjual per produk dengan total biaya terendah di bawah anggaran dan tenggat."""
    catalog = catalog if catalog is not None else load_cart_catalog()
    if not isinstance(items, list) or not items:
        raise ToolInputError(f"items harus berupa daftar nama produk (tidak kosong). Produk tersedia: {', '.join(catalog)}")
    if len(items) > MAX_ITEMS:
        raise ToolInputError(f"items maksimal {MAX_ITEMS} produk")
    products = [_match(p, list(catalog), "produk") for p in items]
    if len(set(products)) != len(products):
        raise ToolInputError("items tidak boleh berisi produk yang sama dua kali")
    budget = _positive_int(budget_ribu, "budget_ribu", MAX_BUDGET_RIBU)
    deadline = _positive_int(deadline_days, "deadline_days", MAX_DEADLINE_DAYS)

    excluded: set[tuple[str, str]] = set()
    for e in exclude or []:
        if not isinstance(e, str) or ":" not in e:
            raise ToolInputError("exclude harus berisi teks berformat 'Produk:Penjual', contoh 'Laptop:GadgetPro'")
        p, s = (x.strip() for x in e.split(":", 1))
        p = _match(p, list(catalog), "produk pada exclude")
        s = _match(s, sorted({o.seller for o in catalog[p]}), f"penjual untuk {p} pada exclude")
        excluded.add((p, s))
    sub = {p: [o for o in catalog[p] if (p, o.seller) not in excluded] for p in products}
    if any(not offers for offers in sub.values()):
        return {"status": "infeasible", "reason": "Semua penjual untuk suatu produk dikecualikan"}

    result = solve_cart(sub, budget, deadline)
    if result["status"] != "optimal":
        return {"status": "infeasible", "reason": result["reason"]}
    return {
        "status": "optimal",
        "assignment": {p: asdict(o) for p, o in result["assignment"].items()},
        "total_cost_ribu": result["total_cost"],
        "nodes_visited": result["nodes_visited"],
        "unit": "ribuan Rupiah",
        "note": SIM_NOTE + " Biaya sudah termasuk ongkir menurut aturan Milestone 2; stok belum diperiksa.",
    }
