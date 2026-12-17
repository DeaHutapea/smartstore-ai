"""Inti agen ReAct (Milestone 4): LLM + RAG (ChromaDB) + alat bisnis via MCP.

Lapisan:
  * LLM (protokol)      : GeminiLLM (google-genai) untuk produksi, LLM tiruan untuk tes.
  * McpToolBackend      : klien FastMCP (stdio atau in-memory) ke mcp_server.py.
  * ToolRouter          : menggabungkan alat MCP + alat RAG lokal `cari_kebijakan`.
  * ReActAgent          : loop Thought -> Action -> Observation dengan pengaman:
        batas langkah, deteksi panggilan berulang, koreksi diri atas galat alat,
        verifikasi sitasi (id dokumen harus berasal dari hasil RAG), dan penolakan aman
        bila tidak ada bukti dari korpus maupun alat bisnis.
"""

from __future__ import annotations

import asyncio
import json
import re
import time
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

MCP_CALL_TIMEOUT_S = 30.0
# Galat yang berarti "alat berjalan benar, hasilnya negatif": tetap bukti sah (bukan alasan menolak menjawab).
EVIDENCE_ERROR_CODES = frozenset({"NOT_FOUND", "INFEASIBLE"})
CITATION_RE = re.compile(r"\[([A-Z]{2,}\d+)\]")
REFUSAL_TEXT = (
    "Maaf, saya tidak menemukan informasi yang mendukung jawaban ini pada basis pengetahuan "
    "kebijakan marketplace maupun pada alat bisnis SmartStore AI, sehingga saya tidak dapat menjawabnya "
    "tanpa risiko mengarang."
)
STEP_LIMIT_TEXT = (
    "Maaf, saya belum dapat menyelesaikan permintaan ini dalam batas langkah yang diizinkan. "
    "Silakan sederhanakan atau pecah pertanyaan Anda."
)

SYSTEM_PROMPT = """Anda adalah asisten SmartStore AI untuk belanja e-commerce multi-penjual (Tokopedia/Shopee) di Indonesia.
Gunakan pola ReAct: pikirkan langkah berikutnya, panggil alat bila perlu, baca hasilnya, lalu lanjutkan.

Aturan:
1. Pertanyaan tentang kebijakan/aturan marketplace (retur, refund, garansi, pembayaran, dll.): WAJIB panggil `cari_kebijakan`.
   Jawab HANYA dari potongan yang dikembalikan. Setiap kalimat berbasis dokumen harus diakhiri sitasi id dokumen
   dalam kurung siku, misalnya [REG001]. Jangan menulis id yang tidak ada pada hasil alat.
2. Pertanyaan harga/keranjang/rute/stok/status pesanan: gunakan alat bisnis (cari_rute_termurah, optimasi_keranjang,
   cek_stok, status_pesanan). Jangan menebak angka; semua angka harus berasal dari hasil alat.
3. optimasi_keranjang SUDAH memeriksa stok dari basis data dan hanya memilih penjual yang stoknya cukup; hasilnya memuat
   stok penjual terpilih. Jangan memanggil cek_stok lagi untuk penjual terpilih. Gunakan cek_stok hanya bila pengguna
   menanyakan stok secara khusus. `jumlah` opsional (sejajar dengan `produk`, bawaan 1 unit per produk).
4. Bila alat mengembalikan ok=false, baca error_code dan `message`:
   INVALID_ARGUMENT -> perbaiki argumen sesuai pesan lalu coba lagi (maksimal beberapa kali);
   NOT_FOUND -> data memang tidak ada, sampaikan apa adanya tanpa mengulang;
   INFEASIBLE -> tidak ada solusi; jangan ulang dengan argumen sama, laporkan alasannya dan tawarkan melonggarkan anggaran/tenggat;
   INTERNAL_ERROR/TIMEOUT -> boleh coba sekali lagi, lalu sampaikan bahwa alat sedang bermasalah.
5. Bila cari_kebijakan mengembalikan in_domain=false atau tidak ada bukti, katakan dengan jujur bahwa informasi tidak
   ditemukan. Jangan menjawab dari pengetahuan sendiri.
6. Data stok/pesanan/harga katalog adalah data simulasi; sebutkan hal ini pada jawaban akhir bila relevan.
7. Jawab dalam Bahasa Indonesia, ringkas, dan jangan menampilkan proses berpikir internal."""




@dataclass
class ToolCall:
    name: str
    args: dict[str, Any]


@dataclass
class LLMTurn:
    text: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    raw: Any = None  # konten asli model (dipakai Gemini untuk thought signature)


class LLM(Protocol):
    async def generate(self, history: list[dict], tool_specs: list[dict]) -> LLMTurn: ...


# ---------------------------------------------------------------------------
# Alat RAG lokal
# ---------------------------------------------------------------------------

RAG_TOOL_SPEC = {
    "name": "cari_kebijakan",
    "description": (
        "Cari potongan dokumen kebijakan resmi Tokopedia/Shopee (retur, refund, garansi, pembayaran, dll.) pada "
        "basis pengetahuan. Mengembalikan potongan teks dengan doc_id untuk disitasi. in_domain=false berarti "
        "korpus tidak memuat jawaban."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "pertanyaan": {"type": "string", "description": "Pertanyaan atau kata kunci pencarian"},
            "platform": {"type": "string", "enum": ["tokopedia", "shopee", "general"],
                         "description": "Opsional: batasi pada satu platform"},
            "k": {"type": "integer", "description": "Jumlah potongan (1-8), bawaan 4"},
        },
        "required": ["pertanyaan"],
    },
}


class RagTool:
    def __init__(self, retriever):
        self.retriever = retriever

    def __call__(self, pertanyaan: str, platform: str | None = None, k: int = 4) -> dict:
        if not isinstance(pertanyaan, str) or not pertanyaan.strip():
            return {"ok": False, "error_code": "INVALID_ARGUMENT", "message": "pertanyaan wajib berupa teks tidak kosong"}
        if platform is not None and platform not in ("tokopedia", "shopee", "general"):
            return {"ok": False, "error_code": "INVALID_ARGUMENT",
                    "message": "platform harus salah satu dari: tokopedia, shopee, general"}
        if isinstance(k, float) and k.is_integer():  # LLM sering mengirim 4.0
            k = int(k)
        if isinstance(k, bool) or not isinstance(k, int) or not 1 <= k <= 8:
            return {"ok": False, "error_code": "INVALID_ARGUMENT", "message": "k harus bilangan bulat 1-8"}
        where = {"platform": platform} if platform else None
        res = self.retriever.retrieve(pertanyaan.strip(), k=k, where=where)
        if not res.in_domain:
            return {"ok": True, "in_domain": False, "passages": [],
                    "message": "Tidak ada dokumen yang cukup relevan pada korpus."}
        passages = [{
            "doc_id": h.metadata.get("doc_id"), "title": h.metadata.get("title"),
            "section": h.metadata.get("section"), "source_url": h.metadata.get("source_url"),
            "score": round(float(h.similarity), 4), "text": h.text,
        } for h in res.hits]
        return {"ok": True, "in_domain": True, "passages": passages}


# ---------------------------------------------------------------------------
# Backend MCP
# ---------------------------------------------------------------------------

def stdio_transport():
    """Transport stdio: menjalankan server sebagai subprocess `python -m src.agent.mcp_server` dari akar repositori.

    Memakai interpreter yang sama (sys.executable), jadi di bawah `uv run` subprocess otomatis memakai virtualenv uv.
    """
    from fastmcp.client.transports import StdioTransport

    root = Path(__file__).resolve().parents[2]
    return StdioTransport(command=sys.executable, args=["-m", "src.agent.mcp_server"], cwd=str(root))


class McpToolBackend:
    """Klien FastMCP. `target`: objek FastMCP (in-memory), path skrip, URL, atau transport.
    Tanpa target, server dijalankan sebagai subprocess stdio (cara produksi, lihat stdio_transport)."""

    def __init__(self, target=None, *, client=None, timeout: float = MCP_CALL_TIMEOUT_S):
        if client is None:
            from fastmcp import Client
            client = Client(target if target is not None else stdio_transport())
        self._client = client
        self.timeout = timeout

    async def __aenter__(self):
        await self._client.__aenter__()
        return self

    async def __aexit__(self, *exc):
        return await self._client.__aexit__(*exc)

    async def list_specs(self) -> list[dict]:
        tools = await self._client.list_tools()
        # FastMCP/MCP SDK v2 memakai input_schema; inputSchema dipertahankan untuk versi lama.
        return [{"name": t.name, "description": t.description or "",
                 "parameters": getattr(t, "input_schema", None) or getattr(t, "inputSchema", None) or {"type": "object"}}
                for t in tools]

    async def call(self, name: str, args: dict) -> dict:
        try:
            res = await asyncio.wait_for(self._client.call_tool(name, args, raise_on_error=False), self.timeout)
        except asyncio.TimeoutError:
            return {"ok": False, "error_code": "TIMEOUT",
                    "message": f"Alat '{name}' tidak merespons dalam {self.timeout:g} detik."}
        except Exception:  # noqa: BLE001 - server mati / koneksi putus; detail tidak dikirim ke model
            return {"ok": False, "error_code": "TRANSPORT_ERROR", "message": "Koneksi ke server alat gagal."}
        if res.is_error:
            text = " ".join(getattr(c, "text", "") for c in res.content)[:300]
            low = text.lower()
            code = "INVALID_ARGUMENT" if "validation" in low else "UNKNOWN_TOOL" if "unknown tool" in low else "PROTOCOL_ERROR"
            return {"ok": False, "error_code": code, "message": text or "Panggilan alat ditolak"}
        data = res.structured_content if res.structured_content is not None else res.data
        if isinstance(data, dict):
            return {k: v for k, v in data.items() if v is not None}  # buang field kosong dari skema output
        return {"ok": True, "result": data}


class ToolRouter:
    def __init__(self, backend: McpToolBackend | None, rag: RagTool | None):
        self.backend, self.rag = backend, rag
        self.mcp_names: set[str] = set()

    async def specs(self) -> list[dict]:
        specs = []
        if self.backend:
            specs = await self.backend.list_specs()
            self.mcp_names = {s["name"] for s in specs}
        if self.rag:
            specs.append(RAG_TOOL_SPEC)
        return specs

    async def call(self, name: str, args: dict) -> dict:
        if not isinstance(args, dict):
            return {"ok": False, "error_code": "INVALID_ARGUMENT", "message": "Argumen alat harus berupa objek JSON (pasangan nama dan nilai)."}
        try:
            if name == RAG_TOOL_SPEC["name"] and self.rag:
                return self.rag(**args)
            if name in self.mcp_names:
                return await self.backend.call(name, args)
            return {"ok": False, "error_code": "UNKNOWN_TOOL", "message": f"Alat '{name}' tidak ada"}
        except TypeError as e:  # argumen tak dikenal pada alat lokal
            return {"ok": False, "error_code": "INVALID_ARGUMENT", "message": f"Argumen tidak sesuai: {e}"}
        except Exception:  # noqa: BLE001
            return {"ok": False, "error_code": "INTERNAL_ERROR", "message": "Terjadi kesalahan internal pada alat."}


# ---------------------------------------------------------------------------
# Hasil dan agen
# ---------------------------------------------------------------------------

@dataclass
class AgentResult:
    answer: str
    steps: list[dict]
    sources: list[dict]
    warnings: list[str]
    refused: bool = False
    stopped_by: str = "final"  # final | max_steps | repeated_calls | refusal
    retrieved: dict = field(default_factory=dict)  # doc_id -> potongan in_domain (untuk UI)

    def format_transcript(self, question: str) -> str:
        out = [f"### Pertanyaan\n{question}\n"]
        for i, s in enumerate(self.steps, 1):
            if s["type"] == "action":
                out.append(f"**Langkah {i} - Thought:** {s.get('thought') or '(tidak ada teks)'}")
                out.append(f"- Action: `{s['name']}({json.dumps(s['args'], ensure_ascii=False)})`")
                out.append(f"- Observation: `{s['observation_summary']}`\n")
            else:
                out.append(f"**{s['type']}:** {s['text']}\n")
        out.append(f"### Jawaban akhir ({self.stopped_by})\n{self.answer}\n")
        if self.warnings:
            out.append("Peringatan: " + "; ".join(self.warnings))
        return "\n".join(out)


def _summarize(obs: dict, limit: int = 300) -> str:
    slim = dict(obs)
    if "passages" in slim:
        slim["passages"] = [{"doc_id": p["doc_id"], "score": p["score"]} for p in slim["passages"]]
    s = json.dumps(slim, ensure_ascii=False)
    return s if len(s) <= limit else s[:limit] + "..."


class ReActAgent:
    def __init__(self, llm: LLM, router: ToolRouter, max_steps: int = 6, max_repeat: int = 2):
        self.llm, self.router = llm, router
        self.max_steps, self.max_repeat = max_steps, max_repeat

    async def run(self, question: str, history: list[dict] | None = None, on_event=None) -> AgentResult:
        """`history`: giliran sebelumnya [{"role": "user"|"model", "text": ...}] agar dialog multi-turn kontekstual.
        `on_event(dict)`: callback opsional untuk UI (llm_start, tool_start, tool_done, step); galat di callback diabaikan."""
        def emit(ev: dict) -> None:
            if on_event is not None:
                try:
                    on_event(ev)
                except Exception:  # noqa: BLE001 - UI tidak boleh mematikan agen
                    pass

        specs = await self.router.specs()
        history = [{"role": m["role"], "text": m["text"], "tool_calls": [], "raw": None}
                   for m in (history or []) if m.get("role") in ("user", "model") and m.get("text")]
        history.append({"role": "user", "text": question})
        steps: list[dict] = []
        retrieved: dict[str, dict] = {}   # doc_id -> passage (hanya yang in_domain)
        rag_calls = rag_in_domain = business_ok = 0
        seen: dict[str, int] = {}
        repeat_breaks = 0
        revised = False

        for _ in range(self.max_steps):
            emit({"type": "llm_start"})
            turn = await self.llm.generate(history, specs)
            history.append({"role": "model", "text": turn.text, "tool_calls": turn.tool_calls, "raw": turn.raw})

            if turn.tool_calls:
                for call in turn.tool_calls:
                    key = call.name + json.dumps(call.args, sort_keys=True, default=str)
                    seen[key] = seen.get(key, 0) + 1
                    if seen[key] > self.max_repeat:
                        repeat_breaks += 1
                        obs = {"ok": False, "error_code": "REPEATED_CALL",
                               "message": "Panggilan identik sudah diulang. Ubah argumen atau berikan jawaban akhir."}
                    else:
                        emit({"type": "tool_start", "name": call.name, "args": call.args})
                        t0 = time.perf_counter()
                        obs = await self.router.call(call.name, call.args)
                        emit({"type": "tool_done", "name": call.name, "ok": bool(obs.get("ok")),
                              "error_code": obs.get("error_code"), "ms": int((time.perf_counter() - t0) * 1000)})
                    if call.name == RAG_TOOL_SPEC["name"]:
                        rag_calls += 1
                        if obs.get("ok") and obs.get("in_domain"):
                            rag_in_domain += 1
                            for p in obs["passages"]:
                                retrieved.setdefault(p["doc_id"], p)
                    elif obs.get("ok") or obs.get("error_code") in EVIDENCE_ERROR_CODES:
                        business_ok += 1
                    steps.append({"type": "action", "thought": turn.text.strip(), "name": call.name, "args": call.args,
                                  "observation_summary": _summarize(obs), "ok": bool(obs.get("ok"))})
                    emit({"type": "step", "step": steps[-1]})
                    history.append({"role": "tool", "name": call.name, "response": obs})
                if repeat_breaks >= 2:
                    return self._finish(REFUSAL_TEXT if not (rag_in_domain or business_ok) else STEP_LIMIT_TEXT,
                                        steps, retrieved, [], "repeated_calls", refused=not (rag_in_domain or business_ok))
                continue

            # Tidak ada panggilan alat: kandidat jawaban akhir.
            answer = turn.text.strip()
            if not (rag_in_domain or business_ok):
                steps.append({"type": "Guardrail", "text": "Tidak ada bukti dari korpus/alat; jawaban ditolak."})
                emit({"type": "step", "step": steps[-1]})
                return self._finish(REFUSAL_TEXT, steps, retrieved, [], "refusal", refused=True)

            cited = CITATION_RE.findall(answer)
            invalid = sorted({c for c in cited if c not in retrieved})
            missing = bool(retrieved) and not cited
            if (invalid or missing) and not revised:
                revised = True
                msg = ("Sitasi tidak valid: " + ", ".join(invalid) + ". " if invalid else "Jawaban belum memuat sitasi. ")
                msg += "Revisi jawaban. Gunakan hanya id dokumen dari hasil cari_kebijakan: " + ", ".join(sorted(retrieved)) + "."
                steps.append({"type": "Guardrail", "text": msg})
                emit({"type": "step", "step": steps[-1]})
                history.append({"role": "user", "text": msg})
                continue
            warnings: list[str] = []
            if invalid:
                for c in invalid:
                    answer = answer.replace(f"[{c}]", "")
                warnings.append("Sitasi tidak terverifikasi dihapus: " + ", ".join(invalid))
            if missing and not CITATION_RE.findall(answer):
                warnings.append("Jawaban berbasis dokumen tanpa sitasi")
            return self._finish(answer, steps, retrieved, warnings, "final")

        return self._finish(STEP_LIMIT_TEXT, steps, retrieved, ["Batas langkah tercapai"], "max_steps")

    @staticmethod
    def _finish(answer, steps, retrieved, warnings, stopped_by, refused=False) -> AgentResult:
        cited = [c for c in dict.fromkeys(CITATION_RE.findall(answer)) if c in retrieved]
        sources = [{"doc_id": c, "title": retrieved[c]["title"], "source_url": retrieved[c]["source_url"]} for c in cited]
        if sources:
            answer += "\n\nSumber:\n" + "\n".join(f"- [{s['doc_id']}] {s['title']} - {s['source_url']}" for s in sources)
        return AgentResult(answer, steps, sources, warnings, refused, stopped_by, dict(retrieved))


# ---------------------------------------------------------------------------
# Adaptor Gemini (google-genai). TIDAK diuji terhadap API nyata di sandbox pembuat.
# ---------------------------------------------------------------------------

class GeminiLLM:
    def __init__(self, api_key: str | None = None, model: str = "gemini-3.5-flash-lite", temperature: float = 0.1):
        from google import genai
        self._genai = genai
        self.client = genai.Client(api_key=api_key) if api_key else genai.Client()
        self.model, self.temperature = model, temperature

    def _contents(self, history: list[dict]):
        from google.genai import types
        contents, pending = [], []
        def flush():
            nonlocal pending
            if pending:
                contents.append(types.Content(role="user", parts=pending))
                pending = []
        for m in history:
            if m["role"] == "tool":
                pending.append(types.Part.from_function_response(name=m["name"], response={"output": m["response"]}))
                continue
            flush()
            if m["role"] == "user":
                contents.append(types.Content(role="user", parts=[types.Part(text=m["text"])]))
            elif m.get("raw") is not None:
                contents.append(m["raw"])
            else:  # giliran model dari riwayat percakapan sebelumnya (hanya teks)
                contents.append(types.Content(role="model", parts=[types.Part(text=m["text"])]))
        flush()
        return contents

    async def generate(self, history: list[dict], tool_specs: list[dict]) -> LLMTurn:
        from google.genai import types
        decls = [types.FunctionDeclaration(name=s["name"], description=s["description"],
                                           parameters_json_schema=s["parameters"]) for s in tool_specs]
        config = types.GenerateContentConfig(
            system_instruction=SYSTEM_PROMPT, temperature=self.temperature,
            tools=[types.Tool(function_declarations=decls)],
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
        )
        resp = await self.client.aio.models.generate_content(model=self.model, contents=self._contents(history), config=config)
        content = resp.candidates[0].content
        parts = content.parts or []
        text = "".join(p.text for p in parts if p.text and not getattr(p, "thought", False))
        calls = [ToolCall(p.function_call.name, dict(p.function_call.args or {})) for p in parts if p.function_call]
        return LLMTurn(text=text, tool_calls=calls, raw=content)
