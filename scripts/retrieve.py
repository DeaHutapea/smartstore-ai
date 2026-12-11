"""CLI temu balik: jalankan satu kueri ke indeks ChromaDB yang sudah dibangun.

    uv run python scripts/retrieve.py "cara klaim garansi produk rusak" --k 3
    uv run python scripts/retrieve.py "kebijakan retur" --platform Tokopedia

Catatan: --platform/--category hanyalah filter metadata pada pencarian vektor
(bukan hybrid search penuh; tidak ada komponen leksikal/BM25).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from knowledge.embedder import DEFAULT_MODEL  # noqa: E402
from knowledge.retriever import Retriever  # noqa: E402
from knowledge.vector_store import DEFAULT_DB_PATH, VectorStore, collection_name  # noqa: E402


def build_where(platform: str | None = None, category: str | None = None) -> dict | None:
    conds = []
    if platform:
        conds.append({"platform": platform})
    if category:
        conds.append({"category": category})
    if not conds:
        return None
    return conds[0] if len(conds) == 1 else {"$and": conds}


def run_query(retriever: Retriever, query: str, k: int = 3, where: dict | None = None) -> str:
    """Menjalankan kueri dan mengembalikan teks hasil (dipisah dari I/O agar dapat diuji)."""
    result = retriever.retrieve(query, k=k, where=where, dedupe_docs=True)
    status = "DALAM cakupan" if result.in_domain else "DI LUAR cakupan (ditolak)"
    lines = [f"Kueri: {query}", f"Skor top-1: {result.top_score:.4f} (ambang {retriever.threshold:.4f}) -> {status}"]
    for i, h in enumerate(result.hits, 1):
        m = h.metadata
        lines.append(f"{i}. {m.get('doc_id', '?')} | skor {h.similarity:.4f} | bagian: {m.get('section', '') or '-'}")
        lines.append(f"   sumber: {m.get('source_url', '') or 'belum tersedia'}")
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("query")
    ap.add_argument("--k", type=int, default=3)
    ap.add_argument("--platform")
    ap.add_argument("--category")
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--chunk-words", type=int, default=180)
    ap.add_argument("--overlap", type=int, default=36)
    ap.add_argument("--db-path", default=str(DEFAULT_DB_PATH))
    ap.add_argument("--threshold", type=float, default=None,
                    help="wajib diisi untuk konfigurasi selain E5 180/36")
    a = ap.parse_args()

    from knowledge.embedder import SentenceTransformerEmbedder

    name = collection_name(a.model, a.chunk_words, a.overlap)
    store = VectorStore(SentenceTransformerEmbedder(a.model), name, a.db_path)
    if store.count() == 0:
        sys.exit(f"Koleksi '{name}' kosong. Jalankan scripts/build_index.py dengan opsi yang sama.")
    print(run_query(Retriever(store, a.threshold), a.query, a.k, build_where(a.platform, a.category)))


if __name__ == "__main__":
    main()
