"""SmartStore AI - dashboard web interaktif (Milestone 5, Gradio).

Menjalankan agen ReAct (M4) lengkap dengan RAG (M3), alat bisnis via MCP stdio (M1-M2), dan menampilkan:
  * dialog multi-turn dengan jawaban yang mengalir (streaming),
  * panel Sumber Rujukan (sitasi tervalidasi + potongan dokumen),
  * accordion Jejak Penalaran ReAct (<details> per langkah, tampil langsung saat agen bekerja),
  * panel Status Alat MCP (hidup/idle/berjalan/galat, jumlah panggilan, latensi).

Jalankan:
  export GEMINI_API_KEY=...          # JANGAN commit kunci ini (PowerShell: $env:GEMINI_API_KEY="...")
  uv run python app.py               # lalu buka http://127.0.0.1:7860
Opsi: --model, --port, --host, --share, --no-rag, --in-memory (debug).

Catatan desain: jawaban akhir baru dialirkan SETELAH lolos pengaman (verifikasi sitasi, penolakan tanpa bukti),
jadi yang mengalir ke layar adalah jawaban yang sudah terverifikasi, bukan token mentah dari model.
"""
from __future__ import annotations

import argparse
import asyncio
import html
import inspect
import json
import os
import re
import sys
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))

MCP_TOOLS = ("cari_rute_termurah", "optimasi_keranjang", "cek_stok", "status_pesanan")
RAG_TOOL = "cari_kebijakan"
DEFAULT_MODEL = os.environ.get("SMARTSTORE_MODEL", "gemini-3.5-flash-lite")
MAX_INPUT_CHARS = 1000
MAX_CONTEXT_MESSAGES = 12          # 6 giliran terakhir dibawa sebagai konteks
RUN_TIMEOUT_S = 120.0
SOURCES_MARK = "\n\nSumber:\n"
NOTE = "Data stok, pesanan, dan harga adalah data simulasi untuk tugas kuliah, bukan data marketplace nyata."

EXAMPLES = [
    "Saya mau beli Laptop dan Mouse, anggaran Rp5.000.000 dan harus sampai maksimal 5 hari. Pilihkan penjual termurah, pastikan stoknya ada, dan jelaskan syarat retur Tokopedia jika barang rusak.",
    "Cek status pesanan SS-1001 dan juga SS-9999.",
    "Berapa lama proses refund di Tokopedia dan apa syaratnya?",
    "Berapa biaya termurah mengirim produk ke Bandung Raya?",
    "Siapa presiden Amerika Serikat saat ini?",
]

CSS = """
.ss-card{border:1px solid var(--border-color-primary);border-radius:10px;padding:10px 12px;margin:6px 0;background:var(--background-fill-secondary);color:var(--body-text-color);font-size:.92rem}
.ss-badge{display:inline-block;border-radius:999px;padding:1px 9px;font-size:.78rem;border:1px solid var(--border-color-primary)}
.ss-dot{display:inline-block;width:10px;height:10px;border-radius:50%;margin-right:6px;background:#9aa0a6;vertical-align:middle}
.ss-ok{background:#1e8e3e}.ss-run{background:#f9ab00}.ss-err{background:#d93025}.ss-idle{background:#9aa0a6}
.ss-trace details{border:1px solid var(--border-color-primary);border-radius:8px;margin:6px 0;padding:6px 10px;background:var(--background-fill-secondary);color:var(--body-text-color)}
.ss-trace summary{cursor:pointer;font-weight:600}
.ss-trace pre{white-space:pre-wrap;word-break:break-word;margin:4px 0;font-size:.82rem}
.ss-muted{opacity:.75;font-size:.85rem}
.ss-guard{border-left:4px solid #f9ab00}
.ss-src a{word-break:break-all}
"""


def esc(x) -> str:
    return html.escape(str(x), quote=True)


def redact(text: str) -> str:
    return re.sub(r"(?:AIza|AQ\.)[0-9A-Za-z_.\-]{20,}", "[KUNCI-DISEMBUNYIKAN]", str(text))


def short_json(obj, limit: int = 400) -> str:
    s = json.dumps(obj, ensure_ascii=False, default=str)
    return s if len(s) <= limit else s[:limit] + "..."


def safe_url(url) -> str | None:
    try:
        u = urlparse(str(url))
    except ValueError:
        return None
    return str(url) if u.scheme in ("http", "https") and u.netloc else None


# ---------------------------------------------------------------------------
# Logika murni (tanpa Gradio) agar bisa diuji
# ---------------------------------------------------------------------------

class ToolStatus:
    """Melacak status tiap alat dari peristiwa agen: idle -> running -> ok/error."""

    def __init__(self, names=MCP_TOOLS + (RAG_TOOL,)):
        self.tools = {n: {"state": "idle", "calls": 0, "errors": 0, "last_ms": None, "error_code": None} for n in names}

    def on_event(self, ev: dict) -> None:
        name = ev.get("name")
        if ev.get("type") == "tool_start" and name in self.tools:
            self.tools[name]["state"] = "running"
        elif ev.get("type") == "tool_done" and name in self.tools:
            t = self.tools[name]
            t["calls"] += 1
            t["last_ms"] = ev.get("ms")
            t["error_code"] = ev.get("error_code")
            if ev.get("ok"):
                t["state"] = "ok"
            else:
                t["state"] = "error"
                t["errors"] += 1

    def settle(self) -> None:
        """Dipanggil di akhir giliran: alat yang tersisa 'running' (mis. dibatalkan) kembali idle."""
        for t in self.tools.values():
            if t["state"] == "running":
                t["state"] = "idle"

    def reset(self) -> None:
        for t in self.tools.values():
            t.update(state="idle", calls=0, errors=0, last_ms=None, error_code=None)


_STATE_CLASS = {"idle": "ss-idle", "running": "ss-run", "ok": "ss-ok", "error": "ss-err"}
_STATE_LABEL = {"idle": "siaga", "running": "berjalan", "ok": "berhasil", "error": "galat"}


def render_status(tracker: ToolStatus, conn: dict) -> str:
    def badge(label, ok, detail):
        cls = "ss-ok" if ok else "ss-err"
        return f'<div class="ss-card"><span class="ss-dot {cls}"></span><b>{esc(label)}</b><br><span class="ss-muted">{esc(detail)}</span></div>'

    parts = [
        badge("Server MCP (stdio)", conn.get("mcp_ok"), conn.get("mcp_detail", "")),
        badge("Basis pengetahuan (ChromaDB)", conn.get("rag_ok"), conn.get("rag_detail", "")),
        badge("Model bahasa (Gemini)", conn.get("llm_ok"), conn.get("llm_detail", "")),
    ]
    rows = []
    for name, t in tracker.tools.items():
        lat = f"{t['last_ms']} ms" if t["last_ms"] is not None else "-"
        err = f" ({esc(t['error_code'])})" if t["state"] == "error" and t["error_code"] else ""
        rows.append(
            f'<div class="ss-card"><span class="ss-dot {_STATE_CLASS[t["state"]]}"></span><b>{esc(name)}</b>'
            f' <span class="ss-badge">{_STATE_LABEL[t["state"]]}{err}</span><br>'
            f'<span class="ss-muted">panggilan: {t["calls"]} | galat: {t["errors"]} | terakhir: {lat}</span></div>'
        )
    return "".join(parts) + '<div class="ss-muted" style="margin-top:8px">Alat yang dipanggil agen</div>' + "".join(rows)


def render_timing(t: dict | None) -> str:
    """Satu baris ringkasan latensi per komponen (Tracing Lapis 5)."""
    if not t:
        return ""
    tok = f" · token {t['tokens_in']}→{t['tokens_out']}" if t.get("tokens_in") or t.get("tokens_out") else ""
    return (f'<div class="ss-card ss-muted">⏱️ Total {t["total_ms"]} ms · LLM {t["llm_ms"]} ms ({t["llm_calls"]}×) · '
            f'Retrieval {t["retrieval_ms"]} ms · MCP {t["mcp_ms"]} ms{tok}</div>')


def render_trace(steps: list[dict], running: str | None = None, timing: dict | None = None) -> str:
    if not steps and not running:
        return '<div class="ss-muted">Belum ada langkah. Ajukan pertanyaan untuk melihat jejak penalaran agen.</div>'
    out = ['<div class="ss-trace">']
    for i, s in enumerate(steps, 1):
        if s.get("type") == "action":
            ok = s.get("ok")
            icon = "✅" if ok else "⚠️"
            thought = s.get("thought") or "(model tidak menulis alasan pada langkah ini)"
            out.append(
                f'<details><summary>{icon} Langkah {i}: {esc(s["name"])}</summary>'
                f'<b>Thought</b><pre>{esc(thought)}</pre>'
                f'<b>Action</b><pre>{esc(s["name"])}({esc(short_json(s["args"]))})</pre>'
                f'<b>Observation</b><pre>{esc(s["observation_summary"])}</pre></details>'
            )
        else:
            out.append(
                f'<details open class="ss-guard"><summary>🛡️ Langkah {i}: {esc(s.get("type", "Guardrail"))}</summary>'
                f'<pre>{esc(s.get("text", ""))}</pre></details>'
            )
    if running:
        out.append(f'<div class="ss-card"><span class="ss-dot ss-run"></span>{esc(running)}</div>')
    out.append(render_timing(timing))
    out.append("</div>")
    return "".join(out)


def render_sources(result) -> str:
    if result is None:
        return '<div class="ss-muted">Sumber rujukan akan tampil di sini bila jawaban mengutip dokumen kebijakan.</div>'
    if not result.sources:
        msg = "Jawaban ini tidak mengutip dokumen kebijakan."
        if result.refused:
            msg = "Pertanyaan ditolak: tidak ada bukti dari korpus maupun alat bisnis."
        return f'<div class="ss-muted">{esc(msg)}</div>'
    cards = []
    for src in result.sources:
        p = (getattr(result, "retrieved", None) or {}).get(src["doc_id"], {})
        url = safe_url(src.get("source_url"))
        link = f'<a href="{esc(url)}" target="_blank" rel="noopener noreferrer">{esc(url)}</a>' if url else esc(src.get("source_url", "-"))
        snippet = (p.get("text") or "").strip().replace("\n", " ")
        if len(snippet) > 320:
            snippet = snippet[:320] + "..."
        meta = []
        if p.get("section"):
            meta.append(f'bagian: {p["section"]}')
        if p.get("score") is not None:
            meta.append(f'skor: {p["score"]}')
        cards.append(
            f'<div class="ss-card ss-src"><b>[{esc(src["doc_id"])}]</b> {esc(src.get("title", ""))}<br>'
            f'<span class="ss-muted">{esc(" | ".join(meta))}</span><br>{link}'
            + (f'<details><summary>Lihat potongan teks</summary><pre style="white-space:pre-wrap">{esc(snippet)}</pre></details>' if snippet else "")
            + "</div>"
        )
    return "".join(cards)


def chunk_answer(text: str, words_per_chunk: int = 3):
    """Menghasilkan awalan bertambah dari `text` (per beberapa kata, spasi dan baris baru dipertahankan)."""
    pieces = re.findall(r"\s*\S+", text)
    acc = ""
    for i in range(0, len(pieces), words_per_chunk):
        acc += "".join(pieces[i:i + words_per_chunk])
        yield acc
    if acc != text:   # spasi/baris baru di akhir teks
        yield text


def strip_sources(answer: str) -> str:
    return answer.split(SOURCES_MARK)[0]


def update_context(ctx: list[dict], question: str, answer: str) -> list[dict]:
    new = list(ctx) + [{"role": "user", "text": question}, {"role": "model", "text": strip_sources(answer)}]
    return new[-MAX_CONTEXT_MESSAGES:]


def friendly_error(exc: BaseException) -> str:
    """Pesan ramah untuk pengguna; detail teknis (bisa memuat data sensitif) hanya ke stderr, tersamarkan."""
    low = str(exc).lower()
    if isinstance(exc, asyncio.TimeoutError):
        return f"Waktu habis (>{RUN_TIMEOUT_S:g} detik). Coba pertanyaan yang lebih singkat atau ulangi."
    if "api key" in low or "api_key" in low or "permission" in low or "401" in low or "403" in low or "unauthenticated" in low:
        return "Kunci API Gemini ditolak. Periksa GEMINI_API_KEY lalu jalankan ulang aplikasi."
    if "429" in low or "resource_exhausted" in low or "quota" in low:
        return "Kuota Gemini habis atau terlalu banyak permintaan. Tunggu sebentar lalu coba lagi."
    if "404" in low or "not_found" in low or "not found" in low:
        return "Model Gemini tidak tersedia untuk akun ini. Jalankan ulang dengan --model yang valid."
    return "Terjadi kesalahan saat memproses pertanyaan. Silakan coba lagi."


def llm_rejection(exc: BaseException) -> str | None:
    """Keterangan singkat bila galat berarti kunci/model ditolak API (bukan galat sementara); selain itu None."""
    low = str(exc).lower()
    if "api key" in low or "api_key" in low or "permission" in low or "401" in low or "403" in low or "unauthenticated" in low:
        return "kunci API ditolak"
    if "404" in low or "not_found" in low or "not found" in low:
        return "model tidak tersedia untuk akun ini"
    return None


class MissingApiKey(RuntimeError):
    pass


class AppState:
    """Menyimpan koneksi bersama (klien MCP stdio, retriever, LLM) yang dipakai semua sesi."""

    def __init__(self, model: str = DEFAULT_MODEL, max_steps: int = 6, retriever=None, rag_detail: str = "dinonaktifkan",
                 in_memory: bool = False, llm_factory=None):
        self.model, self.max_steps, self.in_memory = model, max_steps, in_memory
        self.retriever, self.rag_detail = retriever, rag_detail
        self.llm_factory = llm_factory
        self.backend = None
        self.router = None
        self.agent = None
        self.mcp_detail = "belum terhubung"
        self.mcp_ok = False
        self.needs_reconnect = False
        self.llm_error: str | None = None   # diisi bila panggilan Gemini terakhir ditolak (kunci/model); dikosongkan saat berhasil
        self._lock = asyncio.Lock()

    def conn(self) -> dict:
        key = bool(os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")) or self.llm_factory is not None
        return {
            "mcp_ok": self.mcp_ok, "mcp_detail": self.mcp_detail,
            "rag_ok": self.retriever is not None, "rag_detail": self.rag_detail,
            "llm_ok": key and not self.llm_error,
            "llm_detail": (f"ditolak: {self.llm_error}" if self.llm_error else f"model: {self.model}") if key else "GEMINI_API_KEY belum diset",
        }

    async def _close_backend(self) -> None:
        if self.backend is not None:
            try:
                await self.backend.__aexit__(None, None, None)
            except BaseException:  # noqa: BLE001 - penutupan best-effort (task anyio berbeda, proses sudah mati, dll.)
                pass
        self.backend = self.router = self.agent = None
        self.mcp_ok = False

    async def _connect_backend(self) -> None:
        from agent.agent_core import McpToolBackend, RagTool, ToolRouter
        target = None
        if self.in_memory:
            from agent.mcp_server import create_server
            target = create_server()
        backend = McpToolBackend(target)
        try:
            await backend.__aenter__()
            router = ToolRouter(backend, RagTool(self.retriever) if self.retriever is not None else None)
            specs = await router.specs()
        except BaseException as e:  # noqa: BLE001
            self.mcp_ok, self.mcp_detail = False, "gagal terhubung ke server MCP"
            print("[app] gagal menghubungkan MCP:", redact(repr(e))[:300], file=sys.stderr)
            raise
        self.backend, self.router = backend, router
        self.mcp_ok = True
        self.mcp_detail = f"terhubung via {'in-memory' if self.in_memory else 'stdio'} | {len(specs)} alat"
        self.needs_reconnect = False

    async def ensure_backend(self) -> None:
        async with self._lock:
            if self.needs_reconnect:
                await self._close_backend()
            if self.backend is None:
                await self._connect_backend()

    async def reconnect(self) -> None:
        async with self._lock:
            await self._close_backend()
            await self._connect_backend()

    async def get_agent(self):
        await self.ensure_backend()
        async with self._lock:
            if self.agent is None:
                from agent.agent_core import ReActAgent
                if self.llm_factory is not None:
                    llm = self.llm_factory()
                else:
                    if not (os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")):
                        raise MissingApiKey("GEMINI_API_KEY belum diset")
                    from agent.agent_core import GeminiLLM
                    llm = GeminiLLM(model=self.model)
                self.agent = ReActAgent(llm, self.router, max_steps=self.max_steps)
            return self.agent


async def chat_turn(state: AppState, message: str, ctx: list[dict], tracker: ToolStatus, stream_delay: float = 0.012):
    """Generator asinkron untuk satu giliran. Menghasilkan dict {phase, ...}:
    running (steps, running_text) -> streaming (partial) -> done (result) | error (error)."""
    message = (message or "").strip()
    if not message:
        return
    if len(message) > MAX_INPUT_CHARS:
        yield {"phase": "error", "error": f"Pertanyaan terlalu panjang (maksimal {MAX_INPUT_CHARS} karakter)."}
        return
    try:
        agent = await state.get_agent()
    except MissingApiKey:
        yield {"phase": "error", "error": "GEMINI_API_KEY belum diset. Set variabel lingkungan lalu jalankan ulang aplikasi."}
        return
    except BaseException as e:  # noqa: BLE001
        if isinstance(e, (KeyboardInterrupt, SystemExit)):
            raise
        print("[app] gagal menyiapkan agen:", redact(repr(e))[:300], file=sys.stderr)
        yield {"phase": "error", "error": "Server alat (MCP) tidak dapat dihubungi. Tekan 'Hubungkan ulang MCP' lalu coba lagi."}
        return

    from agent.observability import TraceRecorder, default_logger
    recorder = TraceRecorder(message, logger=default_logger(), model=getattr(getattr(agent, "llm", None), "model", None))
    queue: asyncio.Queue = asyncio.Queue()

    def fan_out(ev: dict) -> None:           # satu peristiwa -> antrean UI + perekam jejak/latensi
        recorder(ev)
        queue.put_nowait(ev)

    task = asyncio.ensure_future(asyncio.wait_for(agent.run(message, history=ctx, on_event=fan_out), RUN_TIMEOUT_S))
    steps: list[dict] = []
    running = "Agen sedang berpikir..."
    try:
        yield {"phase": "running", "steps": steps, "running": running}
        while not (task.done() and queue.empty()):
            try:
                ev = await asyncio.wait_for(queue.get(), 0.15)
            except asyncio.TimeoutError:
                continue
            tracker.on_event(ev)
            kind = ev.get("type")
            if kind == "step":
                steps.append(ev["step"])
            elif kind == "llm_start":
                running = "Agen sedang berpikir..."
            elif kind == "tool_start":
                running = f"Memanggil alat {ev.get('name')}..."
            elif kind == "tool_done" and ev.get("error_code") == "TRANSPORT_ERROR":
                state.needs_reconnect = True
                state.mcp_ok, state.mcp_detail = False, "koneksi terputus (akan dihubungkan ulang)"
            yield {"phase": "running", "steps": steps, "running": running}
        try:
            result = task.result()
        except BaseException as e:  # noqa: BLE001
            if isinstance(e, (KeyboardInterrupt, SystemExit)):
                raise
            print("[app] agen gagal:", type(e).__name__, redact(e)[:300], file=sys.stderr)
            recorder.finish(error=type(e).__name__)
            state.llm_error = llm_rejection(e)
            yield {"phase": "error", "error": friendly_error(e), "steps": steps}
            return
        for partial in chunk_answer(result.answer):
            yield {"phase": "streaming", "partial": partial, "steps": steps}
            if stream_delay:
                await asyncio.sleep(stream_delay)
        timing = recorder.finish(result)
        state.llm_error = None
        yield {"phase": "done", "result": result, "steps": steps, "timing": timing}
    finally:
        tracker.settle()
        if not task.done():
            task.cancel()


# ---------------------------------------------------------------------------
# Retriever M3
# ---------------------------------------------------------------------------

def build_retriever():
    """Mengembalikan (retriever | None, keterangan). Gagal membangun tidak menghentikan aplikasi."""
    try:
        from knowledge.embedder import DEFAULT_MODEL as EMB, SentenceTransformerEmbedder
        from knowledge.retriever import Retriever
        from knowledge.vector_store import DEFAULT_DB_PATH, VectorStore, collection_name
        name = collection_name(EMB, 180, 36)
        store = VectorStore(SentenceTransformerEmbedder(EMB), name, str(DEFAULT_DB_PATH))
        n = store.count()
        if n == 0:
            return None, f"koleksi '{name}' kosong; jalankan scripts/build_index.py"
        return Retriever(store), f"{n} potongan dokumen | {EMB}"
    except Exception as e:  # noqa: BLE001
        print("[app] RAG tidak tersedia:", redact(repr(e))[:300], file=sys.stderr)
        return None, "tidak tersedia (lihat log terminal)"


# ---------------------------------------------------------------------------
# Antarmuka Gradio
# ---------------------------------------------------------------------------

def _accepts(fn, **kw) -> dict:
    """Hanya teruskan argumen yang didukung versi Gradio terpasang (API berubah antar versi mayor)."""
    try:
        params = inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return kw
    if any(p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values()):
        return kw
    return {k: v for k, v in kw.items() if k in params}


def build_ui(state: AppState, tracker: ToolStatus):
    import gradio as gr

    style = dict(theme=gr.themes.Soft(), css=CSS)
    if int(str(gr.__version__).split(".")[0]) >= 6:   # Gradio 6: theme/css pindah ke launch()
        blocks_kw, launch_extra = {"title": "SmartStore AI"}, style
    else:
        blocks_kw, launch_extra = {"title": "SmartStore AI", **style}, {}

    def status_html():
        return render_status(tracker, state.conn())

    with gr.Blocks(**blocks_kw) as demo:
        gr.Markdown(
            "# 🛒 SmartStore AI\n"
            "Asisten belanja multi-penjual: optimasi keranjang, rute termurah, cek stok & pesanan, "
            "dan tanya kebijakan marketplace dengan sitasi dokumen.\n\n"
            f"> ℹ️ {NOTE}"
        )
        ctx = gr.State([])
        with gr.Row():
            with gr.Column(scale=3):
                chatbot = gr.Chatbot(**_accepts(gr.Chatbot.__init__, label="Percakapan", height=520, type="messages",
                                                placeholder="Tanyakan sesuatu, mis. optimasi keranjang atau syarat refund."))
                with gr.Row():
                    txt = gr.Textbox(placeholder="Tulis pertanyaan lalu tekan Enter...", show_label=False, scale=8,
                                     lines=1, max_lines=4, container=False)
                    send = gr.Button("Kirim", variant="primary", scale=1)
                with gr.Row():
                    new_chat = gr.Button("Percakapan baru")
                    reconnect = gr.Button("Hubungkan ulang MCP")
                gr.Examples(examples=[[e] for e in EXAMPLES], inputs=[txt], label="Contoh pertanyaan")
                with gr.Accordion("Jejak penalaran agen (ReAct: Thought, Action, Observation)", open=True):
                    trace = gr.HTML(render_trace([]))
            with gr.Column(scale=2):
                gr.Markdown("### Status Alat MCP")
                status = gr.HTML(status_html())
                gr.Markdown("### Sumber Rujukan")
                sources = gr.HTML(render_sources(None))

        outputs = [chatbot, txt, ctx, trace, sources, status, send]

        async def respond(message, chat, context):
            chat = list(chat or [])
            context = list(context or [])
            message = (message or "").strip()
            if not message:
                yield chat, gr.update(), context, gr.update(), gr.update(), gr.update(), gr.update()
                return
            chat.append({"role": "user", "content": message})
            chat.append({"role": "assistant", "content": "⏳ Agen sedang bekerja..."})
            busy = gr.update(value="", interactive=False)
            yield chat, busy, context, render_trace([], "Memulai..."), gr.update(), status_html(), gr.update(interactive=False)
            async for ev in chat_turn(state, message, context, tracker):
                ph = ev["phase"]
                if ph == "running":
                    yield (chat, busy, context, render_trace(ev["steps"], ev["running"]), gr.update(), status_html(), gr.update())
                elif ph == "streaming":
                    chat[-1]["content"] = ev["partial"]
                    yield chat, busy, context, gr.update(), gr.update(), gr.update(), gr.update()
                elif ph == "done":
                    res = ev["result"]
                    final = res.answer
                    if res.refused:
                        final = "🛡️ **Ditolak oleh pengaman:** tidak ada bukti dari dokumen maupun alat.\n\n" + final
                    if res.warnings:
                        final += "\n\n⚠️ Peringatan: " + "; ".join(res.warnings)
                    chat[-1]["content"] = final
                    context = update_context(context, message, res.answer)
                    yield (chat, gr.update(value="", interactive=True), context, render_trace(ev["steps"], timing=ev.get("timing")),
                           render_sources(res), status_html(), gr.update(interactive=True))
                    return
                else:  # error
                    chat[-1]["content"] = f"❌ {ev['error']}"
                    yield (chat, gr.update(value=message, interactive=True), context, render_trace(ev.get("steps", [])),
                           gr.update(), status_html(), gr.update(interactive=True))
                    return

        def reset_chat():
            tracker.reset()
            return [], [], render_trace([]), render_sources(None), status_html()

        async def do_reconnect():
            try:
                await state.reconnect()
            except BaseException as e:  # noqa: BLE001
                if isinstance(e, (KeyboardInterrupt, SystemExit)):
                    raise
            return status_html()

        async def on_load():
            try:
                await state.ensure_backend()
            except BaseException as e:  # noqa: BLE001
                if isinstance(e, (KeyboardInterrupt, SystemExit)):
                    raise
            return status_html()

        txt.submit(respond, [txt, chatbot, ctx], outputs)
        send.click(respond, [txt, chatbot, ctx], outputs)
        new_chat.click(reset_chat, None, [chatbot, ctx, trace, sources, status])
        reconnect.click(do_reconnect, None, status)
        demo.load(on_load, None, status)
    return demo, launch_extra


def main() -> None:
    ap = argparse.ArgumentParser(description="Dashboard web SmartStore AI (Milestone 5)")
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=7860)
    ap.add_argument("--max-steps", type=int, default=6)
    ap.add_argument("--share", action="store_true", help="tautan publik sementara dari Gradio")
    ap.add_argument("--no-rag", action="store_true", help="matikan RAG (tanpa memuat model embedding)")
    ap.add_argument("--in-memory", action="store_true", help="server MCP in-memory (debug), bukan subproses stdio")
    a = ap.parse_args()

    if not (os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")):
        print("[app] PERINGATAN: GEMINI_API_KEY belum diset; antarmuka tampil tetapi pertanyaan belum dapat dijawab.", file=sys.stderr)
    retriever, rag_detail = (None, "dinonaktifkan (--no-rag)") if a.no_rag else build_retriever()
    print(f"[app] RAG: {rag_detail}", file=sys.stderr)
    state = AppState(model=a.model, max_steps=a.max_steps, retriever=retriever, rag_detail=rag_detail, in_memory=a.in_memory)
    tracker = ToolStatus()
    demo, launch_extra = build_ui(state, tracker)
    try:
        demo.queue(default_concurrency_limit=4)
    except TypeError:
        demo.queue()
    demo.launch(server_name=a.host, server_port=a.port, share=a.share, **launch_extra)


if __name__ == "__main__":
    main()