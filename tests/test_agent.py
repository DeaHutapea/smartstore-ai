"""Tes Milestone 4 dengan LLM tiruan (skrip deterministik). Tidak memanggil Gemini nyata."""
import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from agent import business_tools as bt  # noqa: E402
from agent.agent_core import (  # noqa: E402
    REFUSAL_TEXT, SYSTEM_PROMPT, LLMTurn, RagTool, ReActAgent, ToolCall, ToolRouter,
)

# ---------------------------------------------------------------- alat bisnis


def test_route_valid_and_case_insensitive():
    r = bt.search_cheapest_route("bandung")
    assert r["found"] and r["goal_city"] == "Bandung" and r["total_cost_ribu"] > 0


@pytest.mark.parametrize("city", ["Bandung Raya", "", None, 5])
def test_route_invalid_city(city):
    with pytest.raises(bt.ToolInputError):
        bt.search_cheapest_route(city)


def test_cart_optimal_and_exclude():
    base = bt.optimize_cart(["Laptop", "Mouse"], 5000, 5)
    assert base["status"] == "optimal"
    laptop = lambda r: next(x for x in r["penjual_terpilih"] if x["produk"] == "Laptop")["penjual"]  # noqa: E731
    other = bt.optimize_cart(["Laptop", "Mouse"], 5000, 5, exclude=["Laptop:" + laptop(base)])
    assert laptop(other) != laptop(base)
    assert other["total_ribu"] >= base["total_ribu"]
    assert base["subtotal_ribu"] + base["ongkir_ribu"] == base["total_ribu"]


@pytest.mark.parametrize("kwargs", [
    dict(items=[], budget_ribu=100, deadline_days=3),
    dict(items=["TV"], budget_ribu=100, deadline_days=3),
    dict(items=["Mouse", "mouse"], budget_ribu=100, deadline_days=3),
    dict(items=["Mouse"], budget_ribu="100", deadline_days=3),
    dict(items=["Mouse"], budget_ribu=True, deadline_days=3),
    dict(items=["Mouse"], budget_ribu=-5, deadline_days=3),
    dict(items=["Mouse"], budget_ribu=100, deadline_days=999),
    dict(items=["Mouse"], budget_ribu=100, deadline_days=3, exclude=["Mouse"]),
    dict(items=["Mouse"], budget_ribu=100, deadline_days=3, exclude=["Mouse:Tidakada"]),
])
def test_cart_invalid_arguments(kwargs):
    with pytest.raises(bt.ToolInputError):
        bt.optimize_cart(**kwargs)


def test_cart_infeasible_raises_structured_error_with_reason():
    with pytest.raises(bt.ToolInfeasibleError) as e:
        bt.optimize_cart(["Laptop"], 1, 1)
    assert e.value.code == "INFEASIBLE" and str(e.value)


def test_stock_and_orders():
    db = bt.StoreDB()
    laptop = {i["seller"]: i["stock"] for i in db.check_stock("laptop")["items"]}
    assert laptop["GadgetPro"] == 0 and laptop["TokoAndi"] > 0
    assert len(db.check_stock("Laptop", "TokoAndi")["items"]) == 1
    assert db.order_status("ss-1001")["status"] == "DIKIRIM"
    with pytest.raises(bt.ToolNotFoundError) as nf:
        db.order_status("SS-9999")
    assert nf.value.code == "NOT_FOUND"
    for bad in ["1001", "SS-1", "SS-1001; DROP TABLE orders", None]:
        with pytest.raises(bt.ToolInputError):
            db.order_status(bad)
    assert db.order_status("SS-1002")["found"]  # tabel masih utuh


# ---------------------------------------------------------------- server MCP


def test_mcp_tools_listed_and_errors_are_structured():
    pytest.importorskip("fastmcp")
    from fastmcp import Client
    from agent.mcp_server import create_server

    async def go():
        async with Client(create_server()) as c:
            names = {t.name for t in await c.list_tools()}
            ok = await c.call_tool("cek_stok", {"produk": "Laptop"}, raise_on_error=False)
            bad = await c.call_tool("status_pesanan", {"id_pesanan": "xx"}, raise_on_error=False)
            wrong_type = await c.call_tool("optimasi_keranjang", {"produk": ["Mouse"], "anggaran_ribu": "banyak", "tenggat_hari": 3}, raise_on_error=False)
            return names, ok, bad, wrong_type

    names, ok, bad, wrong_type = asyncio.run(go())
    assert names == {"cari_rute_termurah", "optimasi_keranjang", "cek_stok", "status_pesanan"}
    assert ok.structured_content["ok"] is True
    # "xx" melanggar pattern pada skema, jadi ditolak di tingkat protokol (is_error) sebelum fungsi alat berjalan.
    assert bad.is_error or (bad.structured_content["ok"] is False and bad.structured_content["error_code"] == "INVALID_ARGUMENT")
    assert wrong_type.is_error or wrong_type.structured_content.get("ok") is False  # ditolak skema atau validasi


# ---------------------------------------------------------------- agen ReAct


class FakeLLM:
    def __init__(self, script):
        self.script, self.calls = list(script), 0
        self.histories = []

    async def generate(self, history, tool_specs):
        self.calls += 1
        self.histories.append((history, tool_specs))
        item = self.script.pop(0) if self.script else self.script_last
        self.script_last = item
        return item(history) if callable(item) else item


def T(text="", *calls):
    default_reasons = {
        "cari_kebijakan": "Saya mencari bukti kebijakan yang relevan.",
        "cari_rute_termurah": "Saya membandingkan rute menuju kota tujuan.",
        "optimasi_keranjang": "Saya menghitung pilihan penjual sesuai anggaran dan tenggat.",
        "cek_stok": "Saya memastikan stok produk tersedia.",
        "status_pesanan": "Saya memeriksa status pesanan yang diminta.",
    }
    return LLMTurn(
        text=text,
        tool_calls=[
            ToolCall(n, {**a, "alasan": a.get("alasan", default_reasons.get(n, "Saya memeriksa alat yang diminta."))})
            for n, a in calls
        ],
    )


class FakeRetriever:
    def __init__(self, in_domain=True):
        self.in_domain = in_domain
        self.last = None

    def retrieve(self, query, k=5, where=None, dedupe_docs=False):
        self.last = (query, k, where)
        hit = SimpleNamespace(
            text="Retur barang rusak diajukan maksimal 3 hari setelah barang diterima.", similarity=0.91,
            metadata={"doc_id": "REG001", "title": "Kebijakan Retur Tokopedia", "section": "Retur",
                      "source_url": "https://example.test/retur", "platform": "tokopedia"})
        return SimpleNamespace(query=query, hits=[hit] if self.in_domain else [], top_score=0.9, in_domain=self.in_domain)


class LocalBackend:
    """Backend alat bisnis tanpa MCP agar tes agen tidak bergantung pada fastmcp."""
    def __init__(self):
        self.db = bt.StoreDB()
        self.last_args = None

    async def list_specs(self):
        return [{"name": n, "description": n, "parameters": {"type": "object", "properties": {}}}
                for n in ("cari_rute_termurah", "optimasi_keranjang", "cek_stok", "status_pesanan")]

    async def call(self, name, args):
        self.last_args = dict(args)
        try:
            if name == "cek_stok":
                return {"ok": True, **self.db.check_stock(args["produk"], args.get("penjual"))}
            if name == "status_pesanan":
                return {"ok": True, **self.db.order_status(args["id_pesanan"])}
            if name == "cari_rute_termurah":
                return {"ok": True, **bt.search_cheapest_route(args["kota_tujuan"])}
            if name == "optimasi_keranjang":
                return {"ok": True, **self.db.optimize_cart(args["produk"], args["anggaran_ribu"], args["tenggat_hari"],
                                                           args.get("kecualikan"), args.get("jumlah"))}
        except bt.ToolError as e:
            return {"ok": False, "error_code": e.code, "message": str(e)}


def make_agent(script, in_domain=True, **kw):
    llm = FakeLLM(script)
    retr = FakeRetriever(in_domain)
    return ReActAgent(llm, ToolRouter(LocalBackend(), RagTool(retr)), **kw), llm, retr


def run(agent, q="tanya"):
    return asyncio.run(agent.run(q))


def test_multi_step_cart_stock_replan_and_policy_citation():
    script = [
        T("Cari keranjang termurah", ("optimasi_keranjang", {"produk": ["Laptop", "Mouse"], "anggaran_ribu": 5000, "tenggat_hari": 5})),
        T("Cek stok laptop", ("cek_stok", {"produk": "Laptop", "penjual": "GadgetPro"})),
        T("Stok 0, ulangi tanpa GadgetPro", ("optimasi_keranjang", {"produk": ["Laptop", "Mouse"], "anggaran_ribu": 5000, "tenggat_hari": 5, "kecualikan": ["Laptop:GadgetPro"]})),
        T("Cek kebijakan retur", ("cari_kebijakan", {"pertanyaan": "retur barang rusak", "platform": "tokopedia"})),
        T('Laptop dari TokoAndi. Retur barang rusak maksimal 3 hari [REG001] "Retur barang rusak diajukan maksimal 3 hari setelah barang diterima."'),
    ]
    agent, llm, retr = make_agent(script)
    r = run(agent)
    assert r.stopped_by == "final" and not r.refused and r.warnings == []
    assert [s["name"] for s in r.steps] == ["optimasi_keranjang", "cek_stok", "optimasi_keranjang", "cari_kebijakan"]
    assert retr.last[2] == {"platform": "tokopedia"}
    assert "Sumber:" in r.answer and "https://example.test/retur" in r.answer
    assert r.sources[0]["doc_id"] == "REG001"
    transcript = r.format_transcript("q")
    assert "**Langkah 1 - Thought:** Saya menghitung pilihan penjual sesuai anggaran dan tenggat." in transcript
    assert "### Ringkasan\nIterasi LLM: 5; panggilan tool: 4." in transcript
    assert "### Final Answer" in transcript
    assert "alasan" not in transcript


def test_tool_schemas_require_reason_and_backend_never_receives_it():
    agent, _, _ = make_agent([T("", ("cek_stok", {"produk": "Laptop"})), T("Stok diperiksa.")])
    result = run(agent)
    specs = agent.router.backend
    assert specs.last_args is not None and "alasan" not in specs.last_args
    all_specs = asyncio.run(agent.router.specs())
    assert all("alasan" in spec["parameters"]["required"] for spec in all_specs)
    from google.genai import types

    declarations = [
        types.FunctionDeclaration(
            name=spec["name"],
            description=spec["description"],
            parameters_json_schema=spec["parameters"],
        )
        for spec in all_specs
    ]
    assert len(declarations) == len(all_specs)
    assert "Jangan mengulang `cari_kebijakan`" in SYSTEM_PROMPT
    assert result.tool_calls == 1 and result.iterations == 2


def test_missing_tool_reason_is_rejected_without_calling_backend():
    agent, _, _ = make_agent([
        LLMTurn(tool_calls=[ToolCall("cek_stok", {"produk": "Laptop"})]),
        T("Saya tidak dapat memeriksa tanpa alasan."),
    ])
    result = run(agent)
    assert result.steps[0]["ok"] is False
    assert result.steps[0]["observation_summary"].find("alasan wajib") >= 0
    assert agent.router.backend.last_args is None


def test_multi_sentence_tool_reason_is_rejected():
    agent, _, _ = make_agent([
        LLMTurn(tool_calls=[ToolCall("cek_stok", {
            "produk": "Laptop", "alasan": "Saya memeriksa stok. Lalu saya lanjutkan.",
        })]),
        T("Saya tidak dapat memeriksa tanpa alasan yang valid."),
    ])
    result = run(agent)
    assert result.steps[0]["ok"] is False
    assert agent.router.backend.last_args is None


def test_unobserved_rupiah_is_revised_then_replaced_with_tool_fallback():
    agent, llm, _ = make_agent([
        T("", ("optimasi_keranjang", {
            "produk": ["Laptop", "Mouse"], "anggaran_ribu": 5000, "tenggat_hari": 5,
        })),
        T("Total biaya Rp4.680.000."),
        T("Total biaya Rp4.680.000."),
    ])
    result = run(agent)
    assert "Rp4.680.000" not in result.answer
    assert "Rp4.670.000" in result.answer
    assert result.warnings and result.tool_calls == 1 and result.iterations == 3
    assert any(
        message["role"] == "user" and "Rp4.680.000" in message["text"]
        for history, _ in llm.histories
        for message in history
    )


def test_invalid_quote_is_revised_then_claim_is_removed():
    bad = T('Kebijakan retur [REG001] "kutipan yang tidak ada di dokumen".')
    agent, llm, _ = make_agent([
        T("", ("cari_kebijakan", {"pertanyaan": "retur"})),
        bad,
        bad,
    ])
    result = run(agent)
    assert "Kebijakan retur" not in result.answer
    assert result.warnings and llm.calls == 3


def test_policy_claim_without_citation_triggers_revision():
    agent, llm, _ = make_agent([
        T("", ("cari_kebijakan", {"pertanyaan": "retur"})),
        T("Tokopedia menerima retur barang rusak."),
        T('Dokumen menyebut retur barang rusak [REG001] "Retur barang rusak diajukan maksimal 3 hari".'),
    ])
    result = run(agent)
    assert result.sources and llm.calls == 3
    assert any(
        "kutipan <=15 kata" in message["text"]
        for history, _ in llm.histories
        for message in history
        if message["role"] == "user"
    )


def test_identical_policy_query_is_not_retrieved_twice():
    class CountingRetriever(FakeRetriever):
        def __init__(self):
            super().__init__()
            self.calls = 0

        def retrieve(self, query, k=5, where=None, dedupe_docs=False):
            self.calls += 1
            return super().retrieve(query, k, where, dedupe_docs)

    retriever = CountingRetriever()
    llm = FakeLLM([
        T("", ("cari_kebijakan", {"pertanyaan": "retur barang rusak"})),
        T("", ("cari_kebijakan", {"pertanyaan": "retur barang rusak", "k": 8})),
        T('Retur barang rusak [REG001] "RETUR   BARANG rusak diajukan maksimal 3 hari".'),
    ])
    agent = ReActAgent(llm, ToolRouter(LocalBackend(), RagTool(retriever)))
    result = run(agent)
    assert retriever.calls == 1
    assert result.stopped_by == "final" and result.tool_calls == 2
    assert result.steps[1]["observation_summary"].find("REPEATED_CALL") >= 0


def test_quote_over_fifteen_words_is_removed_after_revision():
    long_text = (
        "Syarat retur barang rusak dapat diajukan kepada Tokopedia dalam tujuh hari setelah "
        "penerimaan barang dengan bukti foto yang jelas."
    )

    class LongQuoteRetriever:
        def retrieve(self, query, k=5, where=None, dedupe_docs=False):
            hit = SimpleNamespace(
                text=long_text, similarity=0.9,
                metadata={
                    "doc_id": "REG001", "title": "Kebijakan Retur", "section": "Retur",
                    "source_url": "https://example.test/retur", "platform": "tokopedia",
                },
            )
            return SimpleNamespace(query=query, hits=[hit], top_score=0.9, in_domain=True)

    quote = "Syarat retur barang rusak dapat diajukan kepada Tokopedia dalam tujuh hari setelah penerimaan barang dengan bukti foto yang jelas"
    bad = T(f'Kebijakan retur [REG001] "{quote}".')
    agent, _, _ = make_agent([T("", ("cari_kebijakan", {"pertanyaan": "retur"})), bad, bad], LongQuoteRetriever())
    result = run(agent)
    assert "Kebijakan retur" not in result.answer
    assert any("1-15 kata" in warning for warning in result.warnings)


def test_platform_filter_retries_once_and_emits_cross_platform_disclosure():
    class OtherPlatformRetriever:
        def retrieve(self, query, k=5, where=None, dedupe_docs=False):
            passage = SimpleNamespace(
                text="Pembeli dapat mengajukan retur barang rusak melalui pusat resolusi.",
                similarity=0.9,
                metadata={
                    "doc_id": "MKT007", "title": "Pusat Resolusi", "section": "Retur",
                    "source_url": "https://example.test/resolusi", "platform": "shopee",
                },
            )
            return SimpleNamespace(
                query=query, hits=[] if where else [passage], top_score=0.9,
                in_domain=not bool(where),
            )

    retriever = OtherPlatformRetriever()
    llm = FakeLLM([
        T("", ("cari_kebijakan", {"pertanyaan": "retur barang rusak", "platform": "tokopedia"})),
        T("Tokopedia menerima retur barang rusak."),
        T("Tokopedia menerima retur barang rusak."),
    ])
    agent = ReActAgent(llm, ToolRouter(LocalBackend(), RagTool(retriever)))
    result = run(agent)
    assert "tidak ada di korpus untuk tokopedia; pembanding: shopee" in result.answer.casefold()
    assert '[MKT007] "Pembeli dapat mengajukan retur barang rusak melalui pusat resolusi."' in result.answer
    assert result.tool_calls == 2


def test_self_correction_after_invalid_argument():
    script = [
        T("", ("cari_rute_termurah", {"kota_tujuan": "Bandung Raya"})),
        T("Perbaiki nama kota", ("cari_rute_termurah", {"kota_tujuan": "Bandung"})),
        T("Total biaya termurah ke Bandung sudah dihitung (data simulasi)."),
    ]
    r = run(make_agent(script)[0])
    assert [s["ok"] for s in r.steps] == [False, True]
    assert r.stopped_by == "final" and not r.refused


def test_ood_question_is_refused_even_if_model_answers_directly():
    agent, _, _ = make_agent([T("Presidennya adalah ...")])
    r = run(agent)
    assert r.refused and r.stopped_by == "refusal" and REFUSAL_TEXT in r.answer


def test_ood_after_rag_not_in_domain_is_refused():
    script = [T("", ("cari_kebijakan", {"pertanyaan": "presiden amerika"})), T("Joe Biden.")]
    r = run(make_agent(script, in_domain=False)[0])
    assert r.refused


def test_invalid_citation_triggers_revision_then_passes():
    script = [
        T("", ("cari_kebijakan", {"pertanyaan": "retur"})),
        T('Retur 7 hari [XXX999] "Retur barang rusak diajukan".'),
        T('Retur barang rusak maksimal 3 hari [REG001] "Retur barang rusak diajukan maksimal 3 hari".'),
    ]
    agent, llm, _ = make_agent(script)
    r = run(agent)
    assert r.warnings == [] and "XXX999" not in r.answer and llm.calls == 3
    assert any(s["type"] == "Guardrail" for s in r.steps)


def test_persistently_invalid_citation_causes_refusal():
    bad = T('Retur 7 hari [XXX999] "Retur barang rusak diajukan".')
    script = [T("", ("cari_kebijakan", {"pertanyaan": "retur"})), bad, bad]
    r = run(make_agent(script)[0])
    assert r.refused and "XXX999" not in r.answer and any("XXX999" in w for w in r.warnings)


def test_missing_citation_gets_one_revision():
    script = [
        T("", ("cari_kebijakan", {"pertanyaan": "retur"})),
        T("Retur 3 hari."),
        T('Retur 3 hari [REG001] "Retur barang rusak diajukan maksimal 3 hari".'),
    ]
    r = run(make_agent(script)[0])
    assert r.sources and r.warnings == []


def test_each_policy_sentence_requires_a_retrieved_citation():
    script = [
        T("", ("cari_kebijakan", {"pertanyaan": "retur"})),
        T('Retur dapat diajukan [REG001] "Retur barang rusak diajukan". Refund selalu penuh.'),
        T('Retur barang rusak dapat diajukan [REG001] "Retur barang rusak diajukan maksimal 3 hari".'),
    ]
    r = run(make_agent(script)[0])
    assert r.stopped_by == "final" and not r.refused
    assert "Refund selalu penuh" not in r.answer
    assert r.sources[0]["doc_id"] == "REG001"


def test_loop_is_stopped_by_max_steps():
    call = T("", ("cek_stok", {"produk": "Mouse"}))
    agent, llm, _ = make_agent([call] * 20, max_steps=4, max_repeat=99)
    r = run(agent)
    assert r.stopped_by == "max_steps" and llm.calls == 4


def test_identical_repeated_calls_are_blocked():
    call = T("", ("cek_stok", {"produk": "Mouse"}))
    agent, llm, _ = make_agent([call] * 20, max_steps=10)
    r = run(agent)
    assert r.stopped_by == "repeated_calls"
    assert any("REPEATED_CALL" in s["observation_summary"] for s in r.steps)
    assert llm.calls < 10


def test_unknown_tool_and_bad_args_do_not_crash():
    script = [T("", ("alat_gaib", {})), T("", ("cari_kebijakan", {"pertanyaan": "x", "k": 99})),
              T("", ("cari_kebijakan", {"pertanyaan": "x", "aneh": 1})), T("", ("cek_stok", {"produk": "Mouse"})),
              T("Stok Mouse tersedia (data simulasi).")]
    r = run(make_agent(script)[0])
    assert [s["ok"] for s in r.steps] == [False, False, False, True]
    assert r.stopped_by == "final"


def test_order_status_not_found_is_valid_evidence():
    script = [T("", ("status_pesanan", {"id_pesanan": "SS-9999"})), T("Pesanan SS-9999 tidak ditemukan.")]
    r = run(make_agent(script)[0])
    assert not r.refused


def test_real_mcp_backend_end_to_end_with_fake_llm():
    pytest.importorskip("fastmcp")
    from agent.agent_core import McpToolBackend
    from agent.mcp_server import create_server

    async def go():
        async with McpToolBackend(create_server()) as backend:
            llm = FakeLLM([
                T("", ("cek_stok", {"produk": "Laptop"})),
                T("", ("status_pesanan", {"id_pesanan": "xx"})),
                T("", ("status_pesanan", {"id_pesanan": "SS-1001"})),
                T("Pesanan SS-1001 berstatus DIKIRIM (data simulasi)."),
            ])
            return await ReActAgent(llm, ToolRouter(backend, None)).run("q")

    r = asyncio.run(go())
    assert [s["ok"] for s in r.steps] == [True, False, True] and r.stopped_by == "final"
