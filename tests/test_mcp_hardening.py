"""Tes Milestone 4 untuk lapis MCP: stok di CSP, kode galat, SQLite aman, fuzz per alat, skema protokol,
dan transport stdio nyata. Tes yang butuh fastmcp dilewati bila paket belum terpasang."""
import asyncio
import json
import sqlite3
import sys
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from agent import business_tools as bt  # noqa: E402
from agent.agent_core import McpToolBackend, RagTool, ReActAgent, ToolRouter  # noqa: E402
from test_agent import FakeLLM, FakeRetriever, LocalBackend, T, make_agent, run  # noqa: E402

ALLOWED_CODES = {"INVALID_ARGUMENT", "NOT_FOUND", "INFEASIBLE", "INTERNAL_ERROR"}

# ---------------------------------------------------------------- A. stok di dalam CSP


def test_zero_stock_seller_is_excluded_from_csp_domain():
    db = bt.StoreDB()
    with_stock = db.optimize_cart(["Laptop", "Mouse"], 5000, 5)
    without_stock = bt.optimize_cart(["Laptop", "Mouse"], 5000, 5)  # stok tidak diperiksa
    seller = lambda r, p: next(x for x in r["penjual_terpilih"] if x["produk"] == p)["penjual"]  # noqa: E731
    assert seller(without_stock, "Laptop") == "GadgetPro"      # termurah, tetapi stok 0
    assert seller(with_stock, "Laptop") != "GadgetPro"
    assert seller(with_stock, "Mouse") != "MegaStore"           # Mouse MegaStore stok 0
    assert with_stock["total_ribu"] >= without_stock["total_ribu"]


@pytest.mark.parametrize("items,quantities", [
    (["Laptop"], None), (["Laptop", "Mouse"], [1, 5]), (["Laptop", "Mouse", "Keyboard"], [2, 10, 3]),
    (["Mouse"], [25]), (["Keyboard"], [7]),
])
def test_every_selected_seller_has_enough_stock_and_costs_add_up(items, quantities):
    db = bt.StoreDB()
    stock = db.stock_map()
    try:
        r = db.optimize_cart(items, 100_000, 30, quantities=quantities)
    except bt.ToolInfeasibleError:
        return
    qty = dict(zip(items, quantities or [1] * len(items)))
    for x in r["penjual_terpilih"]:
        assert stock[(x["produk"], x["penjual"])] >= qty[x["produk"]]
        assert x["stok"] == stock[(x["produk"], x["penjual"])] and x["jumlah"] == qty[x["produk"]]
    assert r["subtotal_ribu"] == sum(x["harga_ribu"] for x in r["penjual_terpilih"])
    assert r["subtotal_ribu"] + r["ongkir_ribu"] == r["total_ribu"] <= 100_000
    assert r["ongkir_ribu"] >= 0


def test_quantity_filters_sellers_and_scales_price():
    db = bt.StoreDB()
    r = db.optimize_cart(["Laptop"], 100_000, 30, quantities=[3])  # hanya TokoAndi (stok 4) yang cukup
    only = r["penjual_terpilih"][0]
    assert only["penjual"] == "TokoAndi" and only["jumlah"] == 3
    unit = next(o.price for o in db.catalog["Laptop"] if o.seller == "TokoAndi")
    assert only["harga_ribu"] == unit * 3


def test_quantity_above_all_stock_is_infeasible():
    with pytest.raises(bt.ToolInfeasibleError) as e:
        bt.StoreDB().optimize_cart(["Laptop"], 100_000, 30, quantities=[5])
    assert "Laptop" in str(e.value)


@pytest.mark.parametrize("quantities", [[], [1, 2], [0], [101], [-1], ["2"], [True], [1.5], "1", {"Laptop": 1}])
def test_invalid_quantities_rejected(quantities):
    with pytest.raises(bt.ToolInputError):
        bt.StoreDB().optimize_cart(["Laptop"], 5000, 5, quantities=quantities)


def test_optimizer_reads_live_stock_from_sqlite():
    db = bt.StoreDB()
    before = db.optimize_cart(["Laptop"], 5000, 5)["penjual_terpilih"][0]["penjual"]
    db.conn.execute("UPDATE stock SET qty=0 WHERE product='Laptop' AND seller=?", (before,))
    after = db.optimize_cart(["Laptop"], 5000, 5)["penjual_terpilih"][0]["penjual"]
    assert after != before


def test_exclude_parameter_still_compatible_with_stock_check():
    r = bt.StoreDB().optimize_cart(["Laptop"], 5000, 5, exclude=["Laptop:TokoAndi"])
    assert r["penjual_terpilih"][0]["penjual"] == "MegaStore"


# ---------------------------------------------------------------- B. kode galat konsisten


def test_error_codes_are_distinct_and_consistent():
    assert bt.ToolInputError.code == "INVALID_ARGUMENT"
    assert bt.ToolNotFoundError.code == "NOT_FOUND"
    assert bt.ToolInfeasibleError.code == "INFEASIBLE"
    assert bt.ToolError.code == "INTERNAL_ERROR"
    assert all(issubclass(c, bt.ToolError) for c in (bt.ToolInputError, bt.ToolNotFoundError, bt.ToolInfeasibleError))


@pytest.mark.parametrize("call,code", [
    (lambda db: db.order_status("SS-9999"), "NOT_FOUND"),
    (lambda db: db.order_status("xx"), "INVALID_ARGUMENT"),
    (lambda db: db.check_stock("TV"), "INVALID_ARGUMENT"),
    (lambda db: db.check_stock("Laptop", "BudiElektronik"), "INVALID_ARGUMENT"),
    (lambda db: db.optimize_cart(["Laptop"], 1, 1), "INFEASIBLE"),
    (lambda db: db.optimize_cart(["Laptop"], 5000, 5, ["Laptop:TokoAndi", "Laptop:GadgetPro", "Laptop:MegaStore"]), "INFEASIBLE"),
    (lambda db: db.optimize_cart(["Laptop"], 0, 5), "INVALID_ARGUMENT"),
    (lambda db: bt.search_cheapest_route("Mars"), "INVALID_ARGUMENT"),
])
def test_each_failure_maps_to_one_error_code(call, code):
    with pytest.raises(bt.ToolError) as e:
        call(bt.StoreDB())
    assert e.value.code == code


# ---------------------------------------------------------------- C. SQLite aman


def test_storedb_context_manager_closes_connection():
    with bt.StoreDB() as db:
        assert db.check_stock("Laptop")["items"]
    with pytest.raises(bt.ToolError) as e:
        db.check_stock("Laptop")
    assert e.value.code == "INTERNAL_ERROR"
    db.close()  # idempoten


def test_sqlite_errors_do_not_leak_internal_details():
    db = bt.StoreDB()
    db.conn.execute("DROP TABLE orders")
    with pytest.raises(bt.ToolError) as e:
        db.order_status("SS-1001")
    assert e.value.code == "INTERNAL_ERROR"
    assert not isinstance(e.value, sqlite3.Error)
    assert "no such table" not in str(e.value).lower() and "sqlite" not in str(e.value).lower()


def test_concurrent_reads_are_safe():
    db = bt.StoreDB()
    errors: list[Exception] = []

    def worker():
        try:
            for _ in range(40):
                assert db.check_stock("Mouse")["items"]
                assert db.order_status("SS-1001")["found"]
                db.optimize_cart(["Laptop", "Mouse"], 5000, 5)
        except Exception as e:  # noqa: BLE001
            errors.append(e)

    threads = [threading.Thread(target=worker) for _ in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert errors == []


# ---------------------------------------------------------------- D. fuzz tiap alat (tanpa fastmcp)

FUZZ = [
    None, 0, -1, -(10**20), 10**20, 1.5, float("nan"), float("inf"), True, False,
    "", " ", "A" * 100_000, "'; DROP TABLE orders;--", "\x00", "‮\u0000", "ＳＳ-１００１",
    "Ünïcödé 日本語", "Laptop\n", [], [None], [[]], ["Laptop", "Laptop"], {}, {"x": 1}, ("Laptop",), object(),
]
VALID = {
    "cari_rute_termurah": dict(kota_tujuan="Bandung"),
    "optimasi_keranjang": dict(produk=["Laptop", "Mouse"], anggaran_ribu=5000, tenggat_hari=5, kecualikan=["Laptop:GadgetPro"], jumlah=[1, 2]),
    "cek_stok": dict(produk="Laptop", penjual="TokoAndi"),
    "status_pesanan": dict(id_pesanan="SS-1001"),
}


def _dispatch(db, tool, kw):
    if tool == "cari_rute_termurah":
        return bt.search_cheapest_route(kw["kota_tujuan"])
    if tool == "optimasi_keranjang":
        return db.optimize_cart(kw["produk"], kw["anggaran_ribu"], kw["tenggat_hari"], kw["kecualikan"], kw["jumlah"])
    if tool == "cek_stok":
        return db.check_stock(kw["produk"], kw["penjual"])
    return db.order_status(kw["id_pesanan"])


@pytest.mark.parametrize("tool", sorted(VALID))
def test_fuzz_business_layer_never_crashes_or_leaks(tool):
    db = bt.StoreDB()
    assert _dispatch(db, tool, VALID[tool])  # kontrol: argumen valid berhasil
    bad = []
    for param in VALID[tool]:
        for value in FUZZ:
            kw = {**VALID[tool], param: value}
            try:
                _dispatch(db, tool, kw)
            except bt.ToolError as e:
                text = str(e)
                if e.code not in ALLOWED_CODES or len(text) > 600 or "Traceback" in text or "sqlite" in text.lower():
                    bad.append((param, type(value).__name__, e.code, len(text)))
            except Exception as e:  # noqa: BLE001
                bad.append((param, type(value).__name__, type(e).__name__))
    assert bad == []
    assert db.conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0] == len(bt.ORDERS_SEED)  # tidak ada DROP/DELETE


def test_fuzz_rag_tool_always_returns_structured_dict():
    rag = RagTool(FakeRetriever())
    for param in ("pertanyaan", "platform", "k"):
        for value in FUZZ:
            r = rag(**{"pertanyaan": "retur", "platform": "tokopedia", "k": 4, param: value})
            assert isinstance(r, dict) and isinstance(r["ok"], bool)


def test_router_extra_and_missing_keys_return_structured_error():
    router = ToolRouter(LocalBackend(), RagTool(FakeRetriever()))
    run_ = lambda n, a: asyncio.run(router.call(n, a))  # noqa: E731
    asyncio.run(router.specs())
    assert run_("cari_kebijakan", {"pertanyaan": "x", "aneh": 1})["ok"] is False
    assert run_("cari_kebijakan", {})["ok"] is False
    assert run_("cari_kebijakan", None)["error_code"] == "INVALID_ARGUMENT"
    assert run_("cari_kebijakan", ["a"])["error_code"] == "INVALID_ARGUMENT"
    assert run_("cek_stok", {"salah": 1})["ok"] is False


# ---------------------------------------------------------------- E. McpToolBackend (klien tiruan)


class FakeClient:
    def __init__(self, result=None, exc=None, delay=0.0, tools=None):
        self.result, self.exc, self.delay, self.tools = result, exc, delay, tools or []

    async def call_tool(self, name, args, raise_on_error=False):
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.exc:
            raise self.exc
        return self.result

    async def list_tools(self):
        return self.tools


def _res(structured=None, is_error=False, text="", data=None):
    return SimpleNamespace(structured_content=structured, is_error=is_error, data=data,
                           content=[SimpleNamespace(text=text)] if text else [])


def test_backend_timeout_returns_structured_error():
    be = McpToolBackend(client=FakeClient(_res({"ok": True}), delay=1.0), timeout=0.05)
    r = asyncio.run(be.call("cek_stok", {}))
    assert r["ok"] is False and r["error_code"] == "TIMEOUT"


def test_backend_transport_failure_does_not_leak_details():
    be = McpToolBackend(client=FakeClient(exc=ConnectionResetError("/secret/path pipe")))
    r = asyncio.run(be.call("cek_stok", {}))
    assert r["error_code"] == "TRANSPORT_ERROR" and "secret" not in r["message"]


def test_backend_maps_schema_rejection_and_unknown_tool():
    v = McpToolBackend(client=FakeClient(_res(is_error=True, text="Input validation error: 'Mars' is not one of")))
    assert asyncio.run(v.call("x", {}))["error_code"] == "INVALID_ARGUMENT"
    u = McpToolBackend(client=FakeClient(_res(is_error=True, text="Unknown tool: alat_gaib")))
    assert asyncio.run(u.call("x", {}))["error_code"] == "UNKNOWN_TOOL"


def test_backend_strips_null_fields_from_structured_output():
    be = McpToolBackend(client=FakeClient(_res({"ok": True, "status": "optimal", "message": None, "note": None})))
    assert asyncio.run(be.call("x", {})) == {"ok": True, "status": "optimal"}


def test_backend_list_specs_prefers_input_schema_and_falls_back():
    new = SimpleNamespace(name="a", description="d", input_schema={"type": "object", "properties": {"p": {}}})
    old = SimpleNamespace(name="b", description=None, inputSchema={"type": "object"})
    specs = asyncio.run(McpToolBackend(client=FakeClient(tools=[new, old])).list_specs())
    assert specs[0]["parameters"]["properties"] == {"p": {}}
    assert specs[1]["parameters"] == {"type": "object"} and specs[1]["description"] == ""


# ---------------------------------------------------------------- F. galat bermakna di tingkat agen


def test_not_found_and_infeasible_are_valid_evidence_not_refusals():
    script = [T("", ("status_pesanan", {"id_pesanan": "SS-9999"})), T("Pesanan SS-9999 tidak ditemukan (data simulasi).")]
    r = run(make_agent(script)[0])
    assert not r.refused and [s["ok"] for s in r.steps] == [False]
    script = [T("", ("optimasi_keranjang", {"produk": ["Laptop"], "anggaran_ribu": 1, "tenggat_hari": 1})),
              T("Tidak ada kombinasi yang memenuhi anggaran dan tenggat tersebut.")]
    r = run(make_agent(script)[0])
    assert not r.refused and "INFEASIBLE" in r.steps[0]["observation_summary"]


def test_timeout_alone_is_not_evidence_so_answer_is_refused():
    class Down:
        async def list_specs(self):
            return [{"name": "cek_stok", "description": "", "parameters": {"type": "object"}}]

        async def call(self, name, args):
            return {"ok": False, "error_code": "TIMEOUT", "message": "tidak merespons"}

    agent = ReActAgent(FakeLLM([T("", ("cek_stok", {"produk": "Mouse"})), T("Stok Mouse banyak.")]),
                       ToolRouter(Down(), None))
    assert run(agent).refused


# ---------------------------------------------------------------- G. skema protokol dan fuzz MCP nyata


def _walk(node, key):
    """Kumpulkan semua nilai `key` di seluruh pohon JSON Schema (tahan terhadap anyOf/$defs)."""
    found = []
    if isinstance(node, dict):
        for k, v in node.items():
            if k == key:
                found.append(v)
            found += _walk(v, key)
    elif isinstance(node, list):
        for v in node:
            found += _walk(v, key)
    return found


def _tool_schema(t):
    return getattr(t, "input_schema", None) or getattr(t, "inputSchema", None) or {}


def _out_schema(t):
    return getattr(t, "output_schema", None) or getattr(t, "outputSchema", None)


def _list_tools():
    pytest.importorskip("fastmcp")
    from fastmcp import Client
    from agent.mcp_server import create_server

    async def go():
        async with Client(create_server()) as c:
            return await c.list_tools()

    return {t.name: t for t in asyncio.run(go())}


def test_protocol_schema_is_strict_and_described():
    tools = _list_tools()
    assert set(tools) == set(VALID)
    kota = _walk(_tool_schema(tools["cari_rute_termurah"])["properties"]["kota_tujuan"], "enum")
    assert kota and set(kota[0]) == set(bt.CITY_COORDS)
    produk = _tool_schema(tools["optimasi_keranjang"])["properties"]["produk"]
    assert set(_walk(produk, "enum")[0]) == {"Laptop", "Mouse", "Keyboard"} and _walk(produk, "minItems") == [1]
    props = _tool_schema(tools["optimasi_keranjang"])["properties"]
    assert _walk(props["anggaran_ribu"], "minimum") == [1] and _walk(props["anggaran_ribu"], "maximum") == [bt.MAX_BUDGET_RIBU]
    assert _walk(props["tenggat_hari"], "maximum") == [bt.MAX_DEADLINE_DAYS]
    assert _walk(_tool_schema(tools["status_pesanan"])["properties"]["id_pesanan"], "pattern") == [r"^SS-[0-9]{4}$"]
    for t in tools.values():
        assert t.description and len(t.description) > 40, t.name
        assert _out_schema(t), f"{t.name} tanpa outputSchema"


def _ann(ann, camel, snake):
    """Baca anotasi dari dict (camelCase) atau objek ToolAnnotations (snake_case)."""
    if isinstance(ann, dict):
        return ann.get(camel, ann.get(snake))
    return getattr(ann, snake) if hasattr(ann, snake) else getattr(ann, camel, None)


def test_all_tools_are_annotated_read_only():
    for name, t in _list_tools().items():
        assert _ann(t.annotations, "readOnlyHint", "read_only_hint") is True, name
        assert _ann(t.annotations, "destructiveHint", "destructive_hint") is False, name


def _json_safe(v):
    try:
        json.dumps(v, allow_nan=False)
        return True
    except (TypeError, ValueError):
        return False


def test_fuzz_over_real_mcp_protocol_never_crashes_or_leaks():
    pytest.importorskip("fastmcp")
    from fastmcp import Client
    from agent.mcp_server import create_server

    values = [v for v in FUZZ if _json_safe(v)]

    async def go():
        bad, calls = [], 0
        async with Client(create_server()) as c:
            for tool, valid in VALID.items():
                cases = [(f"{p}={type(v).__name__}", {**valid, p: v}) for p in valid for v in values]
                cases += [("kunci ekstra", {**valid, "ekstra": 1}), ("kosong", {})]
                cases += [(f"tanpa {p}", {k: v for k, v in valid.items() if k != p}) for p in valid]
                for label, args in cases:
                    calls += 1
                    res = await c.call_tool(tool, args, raise_on_error=False)
                    text = " ".join(getattr(x, "text", "") for x in res.content)
                    sc = res.structured_content or {}
                    leaked = "Traceback" in text or 'File "' in text or "sqlite" in text.lower()
                    well_formed = res.is_error or isinstance(sc.get("ok"), bool)
                    code_ok = sc.get("ok") is not False or sc.get("error_code") in ALLOWED_CODES
                    if leaked or not well_formed or not code_ok:
                        bad.append((tool, label))
            alive = await c.call_tool("cek_stok", {"produk": "Mouse"}, raise_on_error=False)
            orders = await c.call_tool("status_pesanan", {"id_pesanan": "SS-1002"}, raise_on_error=False)
        return bad, calls, alive.structured_content, orders.structured_content

    bad, calls, alive, orders = asyncio.run(go())
    assert calls > 200
    assert bad == []
    assert alive["ok"] is True and orders["ok"] is True  # server hidup dan tabel utuh


# ---------------------------------------------------------------- H. transport stdio nyata (subprocess)


def test_stdio_subprocess_transport_end_to_end():
    pytest.importorskip("fastmcp")

    async def go():
        async with McpToolBackend() as backend:  # bawaan: subprocess `python -m src.agent.mcp_server`
            specs = await backend.list_specs()
            stock = await backend.call("cek_stok", {"produk": "Laptop"})
            missing = await backend.call("status_pesanan", {"id_pesanan": "SS-9999"})
            cart = await backend.call("optimasi_keranjang", {"produk": ["Laptop", "Mouse"], "anggaran_ribu": 5000, "tenggat_hari": 5})
            infeasible = await backend.call("optimasi_keranjang", {"produk": ["Laptop"], "anggaran_ribu": 1, "tenggat_hari": 1})
            bad_city = await backend.call("cari_rute_termurah", {"kota_tujuan": "Bandung Raya"})
            agent = ReActAgent(FakeLLM([T("", ("status_pesanan", {"id_pesanan": "SS-1001"})),
                                         T("Pesanan SS-1001 berstatus DIKIRIM (data simulasi).")]),
                               ToolRouter(backend, None))
            result = await agent.run("status SS-1001?")
            return specs, stock, missing, cart, infeasible, bad_city, result

    specs, stock, missing, cart, infeasible, bad_city, result = asyncio.run(asyncio.wait_for(go(), timeout=120))
    assert {s["name"] for s in specs} == set(VALID)
    assert all(s["parameters"].get("properties") for s in specs)
    assert stock["ok"] is True and {i["seller"] for i in stock["items"]} == {"TokoAndi", "GadgetPro", "MegaStore"}
    assert missing["ok"] is False and missing["error_code"] == "NOT_FOUND"
    assert cart["ok"] is True and cart["subtotal_ribu"] + cart["ongkir_ribu"] == cart["total_ribu"]
    assert all(x["penjual"] != "GadgetPro" for x in cart["penjual_terpilih"] if x["produk"] == "Laptop")  # stok 0
    assert infeasible["ok"] is False and infeasible["error_code"] == "INFEASIBLE"
    assert bad_city["ok"] is False and bad_city["error_code"] == "INVALID_ARGUMENT"
    assert result.stopped_by == "final" and not result.refused and [s["ok"] for s in result.steps] == [True]
