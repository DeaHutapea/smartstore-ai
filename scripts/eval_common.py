"""Utilitas bersama skrip evaluasi (Lapis 5). Tidak menyimpan kunci API; kunci dibaca dari lingkungan."""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for _p in (ROOT / "src", ROOT):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

DEFAULT_MODEL = "gemini-3.5-flash-lite"
# Harga per 1 juta token (USD) sengaja TIDAK diberi bawaan: isi dari https://ai.google.dev/gemini-api/docs/pricing
# lewat --price-in/--price-out. Tanpa harga, kolom biaya ditampilkan "-" (tidak ada angka karangan).
DEFAULT_PRICE_IN = DEFAULT_PRICE_OUT = None


def require_key() -> None:
    if not (os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")):
        sys.exit("Set GEMINI_API_KEY terlebih dahulu (jangan simpan di berkas).")


def build_retriever():
    """Retriever nyata untuk evaluasi. app.build_retriever() mengembalikan (retriever, keterangan)."""
    from app import build_retriever as _b
    retriever, info = _b()
    if retriever is None:
        sys.exit(f"RAG tidak tersedia: {info}")
    return retriever


def doc_ids_of(result) -> list[str]:
    return sorted(result.retrieved)


def tools_called(result) -> list[str]:
    return [s["name"] for s in result.steps if s.get("type") == "action"]
