"""Ukur panjang token chunk per konfigurasi terhadap batas urutan model.

    uv run python scripts/measure_tokens.py --all          # 4 konfigurasi ablation
    uv run python scripts/measure_tokens.py --model intfloat/multilingual-e5-small --chunk-words 180 --overlap 36

Prefix "passage: " (model E5) ikut dihitung, sama seperti saat embedding.

Butuh tokenizer asli model (unduh dari Hugging Face). Fungsi summarize() dapat
diuji dengan tokenizer tiruan; angka asli baru ada setelah skrip dijalankan dengan tokenizer sungguhan.
"""

from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path
from typing import Callable

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from knowledge.chunker import chunk_text  # noqa: E402
from knowledge.corpus_loader import load_corpus  # noqa: E402
from knowledge.embedder import DEFAULT_MODEL  # noqa: E402


def summarize(texts: list[str], count_tokens: Callable[[str], int], max_len: int) -> dict:
    if not texts:
        raise ValueError("tidak ada teks untuk diukur")
    lens = sorted(count_tokens(t) for t in texts)
    p95 = lens[math.ceil(0.95 * len(lens)) - 1]  # nearest-rank: nilai terkecil yang >= 95% data
    over = sum(n > max_len for n in lens)
    return {
        "n_chunks": len(lens),
        "mean_tokens": round(sum(lens) / len(lens), 1),
        "p95_tokens": p95,
        "max_tokens": lens[-1],
        "max_seq_length": max_len,
        "pct_over_max": round(100 * over / len(lens), 2),
    }


E5 = "intfloat/multilingual-e5-small"
MINILM = "paraphrase-multilingual-MiniLM-L12-v2"
ALL_CONFIGS = [(E5, 180, 36), (E5, 120, 24), (MINILM, 80, 16), (MINILM, 120, 24)]


def measure(model_name: str, chunk_words: int, overlap: int, docs) -> dict:
    from sentence_transformers import SentenceTransformer

    model = SentenceTransformer(model_name, device="cpu")
    tok = model.tokenizer
    prefix = "passage: " if "e5" in model_name.lower() else ""
    texts = [c.text for d in docs for c in chunk_text(d.text, chunk_words, overlap)]
    stats = summarize(texts, lambda t: len(tok.encode(prefix + t, add_special_tokens=True)), model.max_seq_length)
    return {"model": model_name.split("/")[-1], "chunk": f"{chunk_words}/{overlap}", **stats}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--chunk-words", type=int, default=180)
    ap.add_argument("--overlap", type=int, default=36)
    ap.add_argument("--all", action="store_true", help="ukur 4 konfigurasi ablation")
    a = ap.parse_args()

    docs, _ = load_corpus()
    configs = ALL_CONFIGS if a.all else [(a.model, a.chunk_words, a.overlap)]
    results = [measure(m, c, o, docs) for m, c, o in configs]
    cols = list(results[0])
    print("| " + " | ".join(cols) + " |")
    print("|" + "---|" * len(cols))
    for r in results:
        print("| " + " | ".join(str(r[c]) for c in cols) + " |")


if __name__ == "__main__":
    main()
