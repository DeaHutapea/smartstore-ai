"""Tes otomatis tambahan Milestone 5: memetakan baris matriks QA antarmuka (app.py) dengan LLM tiruan.
Tidak memanggil Gemini nyata dan tidak membutuhkan Gradio maupun subproses MCP."""
import asyncio
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

import app as ui  # noqa: E402
from agent.agent_core import RagTool, ToolRouter  # noqa: E402
from test_agent import FakeLLM, FakeRetriever, LocalBackend, T  # noqa: E402


class FakeState(ui.AppState):
    """AppState tanpa subproses MCP: memakai backend lokal."""

    async def _connect_backend(self):
        self.backend = object()
        self.router = ToolRouter(LocalBackend(), RagTool(self.retriever))
        await self.router.specs()
        self.mcp_ok, self.mcp_detail, self.needs_reconnect = True, "tiruan", False


def make_state(script):
    llm = FakeLLM(script)
    return FakeState(retriever=FakeRetriever(), rag_detail="tiruan", llm_factory=lambda: llm), llm


async def _drain(state, message, ctx=None, tracker=None):
    tracker = tracker or ui.ToolStatus()
    events = [ev async for ev in ui.chat_turn(state, message, ctx or [], tracker, stream_delay=0)]
    return events, tracker


def collect(state, message, ctx=None, tracker=None):
    return asyncio.run(_drain(state, message, ctx, tracker))


OK_ANSWER = [T("Cek stok", ("cek_stok", {"produk": "Laptop"})), T("Stok Laptop tersedia (data simulasi).")]


# QA-03: batas panjang input (1000 diterima, 1001 ditolak)


@pytest.mark.parametrize("length, accepted", [(1000, True), (1001, False)])
def test_input_length_limit(length, accepted):
    state, llm = make_state(OK_ANSWER)
    events, _ = collect(state, "x" * length)
    phases = [e["phase"] for e in events]
    if accepted:
        assert phases[-1] == "done" and llm.calls >= 1
    else:
        assert phases == ["error"] and "terlalu panjang" in events[0]["error"] and llm.calls == 0


# QA-02: input kosong tidak memanggil model


@pytest.mark.parametrize("message", ["", "   ", "\n\t "])
def test_empty_input_does_not_call_model(message):
    state, llm = make_state(OK_ANSWER)
    events, tracker = collect(state, message)
    assert events == [] and llm.calls == 0
    assert all(t["calls"] == 0 for t in tracker.tools.values())


# QA-05: reset penghitung alat


def test_tool_counters_reset_after_new_conversation():
    state, _ = make_state(OK_ANSWER)
    _, tracker = collect(state, "stok laptop?")
    assert tracker.tools["cek_stok"]["calls"] == 1
    tracker.reset()
    assert all(t["calls"] == 0 and t["errors"] == 0 and t["state"] == "idle" and t["last_ms"] is None
               for t in tracker.tools.values())


# QA-06: server MCP tidak dapat dihubungi


def test_unreachable_mcp_server_gives_friendly_error():
    class DownState(FakeState):
        async def _connect_backend(self):
            raise ConnectionError("server mati rahasia")

    llm = FakeLLM(OK_ANSWER)
    state = DownState(retriever=FakeRetriever(), rag_detail="tiruan", llm_factory=lambda: llm)
    events, _ = collect(state, "stok laptop?")
    assert [e["phase"] for e in events] == ["error"]
    assert "MCP" in events[0]["error"] and "rahasia" not in events[0]["error"] and llm.calls == 0


# QA-08: pemulihan setelah galat model


def test_recovers_after_model_error():
    def boom(history):
        raise RuntimeError("503 UNAVAILABLE")

    state, _ = make_state([boom] + OK_ANSWER)
    ev1, tracker = collect(state, "stok laptop?")
    assert ev1[-1]["phase"] == "error"
    assert all(t["state"] != "running" for t in tracker.tools.values())
    ev2, _ = collect(state, "stok laptop?", tracker=tracker)
    assert ev2[-1]["phase"] == "done" and "tersedia" in ev2[-1]["result"].answer


# QA-11: dua sesi serentak tidak tercampur


def test_two_concurrent_sessions_do_not_mix():
    plan = {"stok laptop?": ("cek_stok", {"produk": "Laptop"}),
            "status SS-1001?": ("status_pesanan", {"id_pesanan": "SS-1001"})}

    class RoutingLLM:
        def __init__(self):
            self.seen = {}

        async def generate(self, history, tool_specs):
            await asyncio.sleep(0.01)
            unwrap = lambda t: t.removeprefix("<<<USER_INPUT>>>\n").removesuffix("\n<<<END_USER_INPUT>>>")  # noqa: E731
            q = next(unwrap(m["text"]) for m in history if m.get("role") == "user" and unwrap(m.get("text", "")) in plan)
            self.seen[q] = self.seen.get(q, 0) + 1
            if self.seen[q] == 1:
                return T("cek", plan[q])
            return T(f"Hasil untuk {q} (data simulasi).")

    llm = RoutingLLM()
    state = FakeState(retriever=FakeRetriever(), rag_detail="tiruan", llm_factory=lambda: llm)
    ta, tb = ui.ToolStatus(), ui.ToolStatus()

    async def go():
        return await asyncio.gather(_drain(state, "stok laptop?", tracker=ta), _drain(state, "status SS-1001?", tracker=tb))

    (ev_a, _), (ev_b, _) = asyncio.run(go())
    ans_a, ans_b = ev_a[-1]["result"].answer, ev_b[-1]["result"].answer
    assert "stok laptop?" in ans_a and "SS-1001" not in ans_a
    assert "status SS-1001?" in ans_b and "stok laptop" not in ans_b
    assert ta.tools["cek_stok"]["calls"] == 1 and ta.tools["status_pesanan"]["calls"] == 0
    assert tb.tools["status_pesanan"]["calls"] == 1 and tb.tools["cek_stok"]["calls"] == 0


# QA-09: tag script pada jejak di-escape


def test_script_tag_in_trace_is_escaped():
    payload = "<script>alert('xss')</script>"
    steps = [{"type": "action", "thought": payload, "name": "cek_stok", "args": {"produk": payload},
              "observation_summary": payload, "ok": True}, {"type": "Guardrail", "text": payload}]
    out = ui.render_trace(steps, running=payload)
    assert "<script" not in out and "</script" not in out and "&lt;script&gt;" in out


# Temuan T2 (diperbaiki 29 Des 2026): indikator model bahasa menjadi merah setelah API menolak, hijau lagi setelah berhasil


def test_llm_status_turns_red_after_api_rejection():
    def rejected(history):
        raise RuntimeError("403 PERMISSION_DENIED API key not valid")

    state, _ = make_state([rejected])
    events, _ = collect(state, "halo")
    assert events[-1]["phase"] == "error"
    assert state.conn()["llm_ok"] is False

def test_llm_status_recovers_after_successful_turn_and_ignores_transient_errors():
    def rejected(history):
        raise RuntimeError("403 PERMISSION_DENIED API key not valid")

    state, _ = make_state([rejected])
    collect(state, "halo")
    assert state.conn()["llm_ok"] is False and "ditolak" in state.conn()["llm_detail"]
    state2, _ = make_state(OK_ANSWER)
    collect(state2, "Cek stok Laptop")
    assert state2.conn()["llm_ok"] is True

    def busy(history):
        raise RuntimeError("503 UNAVAILABLE model overloaded")

    state3, _ = make_state([busy])
    collect(state3, "halo")
    assert state3.conn()["llm_ok"] is True  # galat sementara tidak menandai kunci ditolak
