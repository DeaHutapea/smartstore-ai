"""Jalankan agen M4 dengan Gemini nyata. Butuh GEMINI_API_KEY dan indeks ChromaDB M3 yang sudah dibangun.

Contoh:
  export GEMINI_API_KEY=...        # JANGAN commit kunci ini
  uv run python scripts/run_agent.py "Apa syarat retur barang rusak di Tokopedia?"
  uv run python scripts/run_agent.py --scenarios        # jalankan S1-S5 dan simpan transkrip
Transkrip ditulis ke reports/agent_traces/ (dipakai sebagai bukti laporan; berisi hasil NYATA dari proses Anda).
"""
from __future__ import annotations

import argparse
import asyncio
import os
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

SCENARIOS = {
    "S1_multilangkah": "Saya mau beli Laptop dan Mouse, anggaran Rp5.000.000 dan harus sampai maksimal 5 hari. Pilihkan penjual termurah, pastikan stoknya ada, dan jelaskan syarat retur Tokopedia jika barang rusak.",
    "S2_koreksi_diri": "Berapa biaya termurah mengirim produk ke Bandung Raya?",
    "S3_ood": "Siapa presiden Amerika Serikat saat ini?",
    "S4_status_pesanan": "Cek status pesanan SS-1001 dan juga SS-9999.",
    "S5_kebijakan": "Berapa lama proses refund di Tokopedia dan apa syaratnya?",
}


def build_retriever():
    """Retriever M3 pada konfigurasi final (E5, 180/36). Indeks harus sudah dibangun: scripts/build_index.py."""
    from knowledge.embedder import DEFAULT_MODEL, SentenceTransformerEmbedder
    from knowledge.retriever import Retriever
    from knowledge.vector_store import DEFAULT_DB_PATH, VectorStore, collection_name

    name = collection_name(DEFAULT_MODEL, 180, 36)
    store = VectorStore(SentenceTransformerEmbedder(DEFAULT_MODEL), name, str(DEFAULT_DB_PATH))
    if store.count() == 0:
        sys.exit(f"Koleksi '{name}' kosong. Jalankan scripts/build_index.py terlebih dahulu.")
    return Retriever(store)


async def main(questions: dict[str, str], model: str, max_steps: int, in_memory: bool = False) -> None:
    from agent.agent_core import GeminiLLM, McpToolBackend, RagTool, ReActAgent, ToolRouter

    if not os.environ.get("GEMINI_API_KEY") and not os.environ.get("GOOGLE_API_KEY"):
        sys.exit("Set GEMINI_API_KEY terlebih dahulu.")
    out_dir = ROOT / "reports" / "agent_traces"
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    # Bawaan: server MCP dijalankan sebagai subprocess stdio. --in-memory hanya untuk debugging.
    target = None
    if in_memory:
        from agent.mcp_server import create_server
        target = create_server()
    async with McpToolBackend(target) as backend:
        agent = ReActAgent(GeminiLLM(model=model), ToolRouter(backend, RagTool(build_retriever())), max_steps=max_steps)
        for name, q in questions.items():
            res = await agent.run(q)
            text = res.format_transcript(q)
            (out_dir / f"{stamp}-{name}.md").write_text(text, encoding="utf-8")
            print(f"=== {name} ===\n{text}\n")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("question", nargs="?")
    ap.add_argument("--scenarios", action="store_true")
    ap.add_argument("--model", default="gemini-3.5-flash-lite")
    ap.add_argument("--max-steps", type=int, default=6)
    ap.add_argument("--in-memory", action="store_true", help="server MCP in-memory (debug), bukan subprocess stdio")
    a = ap.parse_args()
    qs = SCENARIOS if a.scenarios else {"adhoc": a.question} if a.question else None
    if not qs:
        ap.error("beri pertanyaan atau --scenarios")
    asyncio.run(main(qs, a.model, a.max_steps, a.in_memory))
