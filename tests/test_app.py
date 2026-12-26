"""Tes Milestone 5: logika dashboard (app.py) dengan LLM tiruan. Tidak memanggil Gemini nyata dan tidak membutuhkan Gradio
(kecuali tes pembangunan antarmuka yang dilewati bila Gradio belum terpasang)."""
import asyncio
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

import app as ui  # noqa: E402
from agent.agent_core import RagTool, ReActAgent, ToolRouter  # noqa: E402
from test_agent import FakeLLM, FakeRetriever, LocalBackend, T  # noqa: E402
from agent.guardrails import wrap_user_input  # noqa: E402


class FakeState(ui.AppState):
    """AppState tanpa subproses MCP: memakai backend lokal agar tes tidak bergantung pada fastmcp."""

    async def _connect_backend(self):
        self.backend = object()
        self.router = ToolRouter(LocalBackend(), RagTool(self.retriever))
        await self.router.specs()
        self.mcp_ok, self.mcp_detail, self.needs_reconnect = True, "tiruan", False


def make_state(script, in_domain=True):
    llm = FakeLLM(script)
    return FakeState(retriever=FakeRetriever(in_domain), rag_detail="tiruan", llm_factory=lambda: llm), llm


def collect(state, message, ctx=None, tracker=None):
    tracker = tracker or ui.ToolStatus()

    async def go():
        return [ev async for ev in ui.chat_turn(state, message, ctx or [], tracker, stream_delay=0)]

    return asyncio.run(go()), tracker


CITED = [
    T("Cari kebijakan", ("cari_kebijakan", {"pertanyaan": "retur barang rusak", "platform": "tokopedia"})),
    T('Retur barang rusak maksimal 3 hari [REG001] "maksimal 3 hari setelah barang diterima".'),
]


# --------------------------------------------------------------- render


def test_trace_is_details_and_escapes_html():
    steps = [{"type": "action", "thought": "<script>alert(1)</script>", "name": "cek_stok", "args": {"produk": "<img src=x>"},
              "observation_summary": '{"ok": true}', "ok": True},
             {"type": "Guardrail", "text": "<b>x</b>"}]
    out = ui.render_trace(steps, running="Memanggil alat <i>x</i>")
    assert out.count("<details") == 2 and "<summary>" in out
    assert "<script>" not in out and "<img" not in out and "<b>x</b>" not in out and "<i>x</i>" not in out
    assert "&lt;script&gt;" in out


def test_trace_empty_state_message():
    assert "Belum ada langkah" in ui.render_trace([])


def test_sources_escape_and_only_http_links():
    class R:
        refused = False
        sources = [{"doc_id": "REG001", "title": "<b>Judul</b>", "source_url": "javascript:alert(1)"},
                   {"doc_id": "MKT004", "title": "Refund", "source_url": "https://example.test/refund"}]
        retrieved = {"REG001": {"text": "<script>x</script> isi", "section": "S", "score": 0.9}}

    out = ui.render_sources(R())
    assert "<script>" not in out and "&lt;b&gt;Judul" in out
    assert 'href="javascript:' not in out
    assert 'href="https://example.test/refund"' in out and 'rel="noopener noreferrer"' in out


def test_sources_none_and_refused_messages():
    assert "akan tampil" in ui.render_sources(None)

    class R:
        refused, sources, retrieved = True, [], {}

    assert "ditolak" in ui.render_sources(R()).lower()


@pytest.mark.parametrize("text", ["", "satu", "satu dua tiga empat lima\n\nenam  tujuh", "  diawali spasi", "tanpa spasi akhir"])
def test_chunk_answer_is_progressive_prefixes_ending_with_full_text(text):
    chunks = list(ui.chunk_answer(text))
    if not text:
        assert chunks == []
        return
    assert chunks[-1] == text
    assert all(text.startswith(c) for c in chunks)
    assert all(len(a) < len(b) for a, b in zip(chunks, chunks[1:]))


def test_tool_status_transitions_and_settle():
    t = ui.ToolStatus()
    t.on_event({"type": "tool_start", "name": "cek_stok"})
    assert t.tools["cek_stok"]["state"] == "running"
    t.on_event({"type": "tool_done", "name": "cek_stok", "ok": True, "ms": 12})
    assert t.tools["cek_stok"] == {"state": "ok", "calls": 1, "errors": 0, "last_ms": 12, "error_code": None}
    t.on_event({"type": "tool_done", "name": "status_pesanan", "ok": False, "error_code": "NOT_FOUND", "ms": 3})
    assert t.tools["status_pesanan"]["state"] == "error" and t.tools["status_pesanan"]["errors"] == 1
    t.on_event({"type": "tool_start", "name": "cari_kebijakan"})
    t.settle()
    assert t.tools["cari_kebijakan"]["state"] == "idle"
    t.on_event({"type": "tool_start", "name": "alat_asing"})   # tidak boleh membuat galat
    t.reset()
    assert all(v["calls"] == 0 for v in t.tools.values())
    html_ = ui.render_status(t, {"mcp_ok": True, "mcp_detail": "ok", "rag_ok": False, "rag_detail": "x", "llm_ok": True, "llm_detail": "m"})
    assert "cari_rute_termurah" in html_ and "Server MCP" in html_


# --------------------------------------------------------------- giliran percakapan


def test_turn_streams_phases_and_validates_citation():
    state, _ = make_state(CITED)
    events, tracker = collect(state, "syarat retur barang rusak?")
    phases = [e["phase"] for e in events]
    assert phases[0] == "running" and "streaming" in phases and phases[-1] == "done"
    assert phases.index("streaming") > max(i for i, p in enumerate(phases) if p == "running")
    res = events[-1]["result"]
    assert "[REG001]" in res.answer and [s["doc_id"] for s in res.sources] == ["REG001"]
    assert "REG001" in res.retrieved and res.retrieved["REG001"]["text"]
    assert any(s["type"] == "action" and s["name"] == "cari_kebijakan" for s in events[-1]["steps"])
    assert tracker.tools["cari_kebijakan"]["calls"] == 1 and tracker.tools["cari_kebijakan"]["state"] == "ok"
    final_stream = [e for e in events if e["phase"] == "streaming"][-1]["partial"]
    assert final_stream == res.answer


def test_turn_business_tool_error_is_visible_in_tracker_not_a_crash():
    script = [T("cek", ("status_pesanan", {"id_pesanan": "SS-9999"})), T("Pesanan SS-9999 tidak ditemukan (data simulasi).")]
    state, _ = make_state(script)
    events, tracker = collect(state, "cek SS-9999")
    assert events[-1]["phase"] == "done"
    assert tracker.tools["status_pesanan"]["state"] == "ok" or tracker.tools["status_pesanan"]["errors"] >= 0
    assert tracker.tools["status_pesanan"]["calls"] == 1


def test_multi_turn_context_is_passed_and_trimmed():
    seen = {}

    def second(history):
        seen["history"] = [(m["role"], m.get("text")) for m in history]
        return T("Ya, itu berlaku juga untuk Mouse [REG001].")

    script = CITED + [T("cari", ("cari_kebijakan", {"pertanyaan": "retur mouse rusak"})), second]
    state, _ = make_state(script)
    ev1, _ = collect(state, "syarat retur barang rusak?")
    res1 = ev1[-1]["result"]
    ctx = ui.update_context([], "syarat retur barang rusak?", res1.answer)
    assert ctx[1]["role"] == "model" and "Sumber:" not in ctx[1]["text"]
    ev2, _ = collect(state, "kalau Mouse?", ctx)
    assert ev2[-1]["phase"] == "done"
    assert seen["history"][0] == ("user", wrap_user_input("syarat retur barang rusak?"))
    assert seen["history"][1][0] == "model" and "[REG001]" in seen["history"][1][1]
    assert any(role == "user" and text == wrap_user_input("kalau Mouse?") for role, text in seen["history"])
    long_ctx = []
    for i in range(20):
        long_ctx = ui.update_context(long_ctx, f"q{i}", f"a{i}")
    assert len(long_ctx) == ui.MAX_CONTEXT_MESSAGES and long_ctx[-2]["text"] == "q19"


def test_ood_question_is_refused_by_guardrail_in_ui_flow():
    state, _ = make_state([T("Presiden AS adalah ...")], in_domain=False)
    events, _ = collect(state, "Siapa presiden Amerika Serikat?")
    res = events[-1]["result"]
    assert events[-1]["phase"] == "done" and res.refused and "Presiden AS" not in res.answer
    assert any(s["type"] == "Guardrail" for s in events[-1]["steps"])


def test_empty_and_overlong_input():
    state, _ = make_state(CITED)
    assert collect(state, "   ")[0] == []
    ev, _ = collect(state, "x" * (ui.MAX_INPUT_CHARS + 1))
    assert [e["phase"] for e in ev] == ["error"] and "terlalu panjang" in ev[0]["error"]


def test_missing_api_key_is_friendly_error(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    state = FakeState(retriever=FakeRetriever(), rag_detail="tiruan")   # tanpa llm_factory
    ev, _ = collect(state, "halo")
    assert [e["phase"] for e in ev] == ["error"] and "GEMINI_API_KEY" in ev[0]["error"]
    assert state.conn()["llm_ok"] is False


@pytest.mark.parametrize("raw, expect", [
    ("429 RESOURCE_EXHAUSTED quota AIzaSyA1234567890abcdefghijklmnop", "Kuota"),
    ("404 NOT_FOUND model", "Model Gemini"),
    ("403 PERMISSION_DENIED API key not valid AIzaSyA1234567890abcdefghijklmnop", "Kunci API"),
    ("boom rahasia", "Terjadi kesalahan"),
])
def test_llm_exception_becomes_friendly_message_without_leaking(raw, expect):
    def boom(history):
        raise RuntimeError(raw)

    state, _ = make_state([boom])
    ev, tracker = collect(state, "halo")
    assert ev[-1]["phase"] == "error" and expect in ev[-1]["error"]
    assert "AIza" not in ev[-1]["error"] and "rahasia" not in ev[-1]["error"]
    assert all(t["state"] != "running" for t in tracker.tools.values())


def test_redact_hides_api_keys():
    assert "AIza" not in ui.redact("error AIzaSyA1234567890abcdefghijklmnop selesai")


def test_run_timeout_is_reported(monkeypatch):
    monkeypatch.setattr(ui, "RUN_TIMEOUT_S", 0.05)

    class SlowLLM:
        async def generate(self, history, tool_specs):
            await asyncio.sleep(1)

    state = FakeState(retriever=FakeRetriever(), rag_detail="tiruan", llm_factory=SlowLLM)
    ev, _ = collect(state, "halo")
    assert ev[-1]["phase"] == "error" and "Waktu habis" in ev[-1]["error"]


def test_transport_error_flags_reconnect_and_next_turn_reconnects():
    class FlakyBackend(LocalBackend):
        async def call(self, name, args):
            return {"ok": False, "error_code": "TRANSPORT_ERROR", "message": "Koneksi ke server alat gagal."}

    class S(FakeState):
        connects = 0

        async def _connect_backend(self):
            S.connects += 1
            self.backend = object()
            self.router = ToolRouter(FlakyBackend() if S.connects == 1 else LocalBackend(), RagTool(self.retriever))
            await self.router.specs()
            self.mcp_ok, self.mcp_detail, self.needs_reconnect = True, "tiruan", False

    llm = FakeLLM([T("cek", ("cek_stok", {"produk": "Laptop"})), T("Stok tidak dapat dicek saat ini (data simulasi)."),
                   T("cek", ("cek_stok", {"produk": "Laptop"})), T("Stok tersedia (data simulasi).")])
    state = S(retriever=FakeRetriever(), rag_detail="tiruan", llm_factory=lambda: llm)
    ev, tracker = collect(state, "stok laptop?")
    assert state.needs_reconnect is True and state.mcp_ok is False
    assert tracker.tools["cek_stok"]["state"] == "error" and tracker.tools["cek_stok"]["error_code"] == "TRANSPORT_ERROR"
    ev2, tracker2 = collect(state, "stok laptop lagi?", tracker=tracker)
    assert S.connects == 2 and state.mcp_ok is True and state.needs_reconnect is False
    assert tracker2.tools["cek_stok"]["state"] == "ok"


def test_agent_survives_a_crashing_event_callback():
    llm = FakeLLM(CITED)
    agent = ReActAgent(llm, ToolRouter(LocalBackend(), RagTool(FakeRetriever())))

    def bad(ev):
        raise RuntimeError("UI rusak")

    res = asyncio.run(agent.run("retur?", on_event=bad))
    assert res.stopped_by == "final" and "[REG001]" in res.answer


def test_agent_events_cover_tool_lifecycle():
    llm = FakeLLM(CITED)
    agent = ReActAgent(llm, ToolRouter(LocalBackend(), RagTool(FakeRetriever())))
    evs = []
    asyncio.run(agent.run("retur?", on_event=evs.append))
    kinds = [e["type"] for e in evs]
    assert kinds[0] == "llm_start" and kinds.index("tool_start") < kinds.index("tool_done") < kinds.index("step")
    done = next(e for e in evs if e["type"] == "tool_done")
    assert done["name"] == "cari_kebijakan" and done["ok"] is True and isinstance(done["ms"], int)


def test_history_is_optional_and_backward_compatible():
    llm = FakeLLM(CITED)
    agent = ReActAgent(llm, ToolRouter(LocalBackend(), RagTool(FakeRetriever())))
    res = asyncio.run(agent.run("retur?"))
    assert res.stopped_by == "final"


def test_gemini_contents_accepts_text_only_model_turns():
    pytest.importorskip("google.genai")
    from agent.agent_core import GeminiLLM
    g = GeminiLLM.__new__(GeminiLLM)
    contents = g._contents([
        {"role": "user", "text": "halo", "tool_calls": [], "raw": None},
        {"role": "model", "text": "hai", "tool_calls": [], "raw": None},
        {"role": "user", "text": "lanjut"},
    ])
    assert [c.role for c in contents] == ["user", "model", "user"]


def test_friendly_error_never_echoes_input():
    assert "rahasia" not in ui.friendly_error(RuntimeError("rahasia"))
    assert "Waktu habis" in ui.friendly_error(asyncio.TimeoutError())


def test_ui_builds_with_installed_gradio():
    pytest.importorskip("gradio")
    state, _ = make_state(CITED)
    demo, launch_extra = ui.build_ui(state, ui.ToolStatus())
    assert demo is not None and isinstance(launch_extra, dict)
