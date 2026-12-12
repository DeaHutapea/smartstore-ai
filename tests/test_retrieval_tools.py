"""Tes tambahan tahap 1-3: filter metadata, metrik, kalibrasi ambang, build_rows, CLI retrieve, measure_tokens.

Semua tes memakai HashEmbedder (tanpa unduh model); tidak menguji kualitas semantik model asli.
"""

import importlib.util
import sys
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))

from knowledge.chunker import chunk_text  # noqa: E402
from knowledge.corpus_loader import Document  # noqa: E402
from knowledge.retriever import Retriever  # noqa: E402
from knowledge.vector_store import VectorStore  # noqa: E402
from test_knowledge_base import HashEmbedder  # noqa: E402


def load_script(name):
    spec = importlib.util.spec_from_file_location(f"script_{name}", ROOT / "scripts" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


TEXTS = {
    "A1": ("tokopedia", "Kebijakan retur Tokopedia: pembeli dapat mengajukan pengembalian barang dalam tujuh hari. " * 12),
    "B1": ("shopee", "Garansi Shopee: pembeli dapat klaim garansi produk elektronik rusak melalui pusat bantuan. " * 12),
    "C1": ("shopee", "Ongkos kirim dihitung berdasarkan berat paket dan jarak pengiriman kurir. " * 12),
}


@pytest.fixture()
def store(tmp_path):
    s = VectorStore(HashEmbedder(), "test_tools", tmp_path)
    for doc_id, (platform, text) in TEXTS.items():
        doc = Document(doc_id, doc_id, text, {"doc_id": doc_id, "platform": platform, "category": "x", "source_url": f"https://e/{doc_id}"})
        s.add_document(doc, chunk_text(text, 60, 10), 60, 10)
    return s


def test_where_filter_returns_only_requested_platform(store):
    hits = store.search("pengembalian barang garansi", k=10, where={"platform": "shopee"})
    assert hits and {h.metadata["platform"] for h in hits} == {"shopee"}
    hits_all = store.search("pengembalian barang garansi", k=10)
    assert "tokopedia" in {h.metadata["platform"] for h in hits_all}


def test_select_threshold_cases():
    cal = load_script("calibrate_threshold")
    thr, acc = cal.select_threshold([0.9, 0.95], [0.5, 0.6])
    assert thr == pytest.approx((0.6 + 0.9) / 2) and acc == 1.0
    thr, acc = cal.select_threshold([0.6, 0.9], [0.7, 0.5])  # tumpang tindih
    assert 0.5 < acc < 1.0
    with pytest.raises(ValueError):
        cal.select_threshold([], [0.5])


def test_metric_functions():
    b = load_script("benchmark")
    assert b.precision_at_k(["a", "b", "c"], {"a", "c"}, 3) == pytest.approx(2 / 3)
    assert b.precision_at_k([], {"a"}, 3) == 0.0
    assert b.recall_at_k(["a", "b"], {"a", "c"}, 2) == 0.5
    assert b.reciprocal_rank(["x", "y", "a"], {"a"}) == pytest.approx(1 / 3)
    assert b.reciprocal_rank(["x"], {"a"}) == 0.0
    df = pd.DataFrame({"is_ood": [True, True, False, False], "is_rejected": [True, False, False, True]})
    m = b.compute_ood_metrics(df)
    assert (m["TP_ood_rejected"], m["FP_indomain_falsely_rejected"], m["FN_ood_missed"], m["TN_indomain_accepted"]) == (1, 1, 1, 1)
    assert m["ood_rejection_precision"] == 0.5 and m["ood_rejection_recall"] == 0.5


def _old_rows(store, queries, threshold, k):
    """Salinan logika inline lama run_benchmark.py (sebelum refactor), sebagai pembanding."""
    rows = []
    for q in queries:
        hits = store.search(q["query"], k=store.count())
        docs_ranked, seen = [], set()
        for hit in hits:
            d = hit.metadata["doc_id"]
            if d not in seen:
                docs_ranked.append((d, hit.similarity)); seen.add(d)
                if len(docs_ranked) == k:
                    break
        exp = set(q["expected_docs"])
        rank = next((i + 1 for i, (d, _) in enumerate(docs_ranked) if d in exp), None)
        top = hits[0].similarity if hits else 0.0
        rows.append((q["id"], docs_ranked[0][0] if docs_ranked else "", round(top, 4), rank, top < threshold,
                     ";".join(d for d, _ in docs_ranked)))
    return rows


def test_build_rows_equivalent_to_previous_inline_logic(store):
    rb = load_script("run_benchmark")
    queries = [
        {"id": "Q1", "type": "synonym", "query": "pengembalian barang tokopedia", "expected_docs": ["A1"]},
        {"id": "Q2", "type": "ambiguous", "query": "garansi produk rusak", "expected_docs": ["B1", "A1"]},
        {"id": "Q3", "type": "out_of_domain", "query": "resep nasi goreng", "expected_docs": []},
    ]
    for thr in (0.2, 0.5):
        new = rb.build_rows(store, queries, thr, 3)
        new_t = [(r["id"], r["top1_doc"], r["top1_score"], r["rank_of_expected"] or None, r["is_rejected"], r["retrieved_doc_ids"]) for r in new]
        assert new_t == _old_rows(store, queries, thr, 3)
    assert new[2]["hit@1"] == "" and new[2]["rr"] == ""


def test_retrieve_cli_run_query_and_where(store):
    rt = load_script("retrieve")
    r = Retriever(store, threshold=0.1)
    out = rt.run_query(r, "klaim garansi produk rusak", k=2)
    assert "DALAM cakupan" in out and "sumber: https://e/" in out
    assert "DI LUAR cakupan" in rt.run_query(Retriever(store, threshold=1.0), "garansi", k=2)
    assert rt.build_where() is None
    assert rt.build_where("shopee") == {"platform": "shopee"}
    assert rt.build_where("shopee", "x") == {"$and": [{"platform": "shopee"}, {"category": "x"}]}
    out = rt.run_query(r, "pengembalian barang", k=3, where=rt.build_where("shopee"))
    assert "A1" not in out


def test_measure_tokens_summarize():
    mt = load_script("measure_tokens")
    s = mt.summarize(["a b", "a b c d", "a " * 10], lambda t: len(t.split()), max_len=5)
    assert s["n_chunks"] == 3 and s["max_tokens"] == 10 and s["pct_over_max"] == pytest.approx(33.33)
    with pytest.raises(ValueError):
        mt.summarize([], len, 5)


def test_p95_uses_nearest_rank_not_max():
    mt = load_script("measure_tokens")
    texts = ["a " * n for n in range(1, 21)]  # panjang 1..20
    s = mt.summarize(texts, lambda t: len(t.split()), max_len=100)
    assert s["p95_tokens"] == 19 and s["max_tokens"] == 20  # 95% dari 20 data = data ke-19
    assert mt.summarize(["a b c"], lambda t: len(t.split()), 5)["p95_tokens"] == 3


def test_display_path_inside_and_outside_repo(tmp_path):
    cal = load_script("calibrate_threshold")
    assert cal.display_path(ROOT / "data" / "ood_calibration_queries.json") == "data/ood_calibration_queries.json"
    outside = cal.display_path(tmp_path / "q.json")
    assert outside.endswith("q.json") and "\\" not in outside


def test_store_persists_across_instances(tmp_path):
    emb = HashEmbedder()
    a = VectorStore(emb, "persist_t", tmp_path)
    text = TEXTS["A1"][1]
    a.add_document(Document("A1", "A1", text, {"doc_id": "A1", "platform": "tokopedia"}), chunk_text(text, 60, 10), 60, 10)
    n = a.count()
    assert n > 0 and VectorStore(HashEmbedder(), "persist_t", tmp_path).count() == n


def test_retriever_default_threshold_rejects_other_config(tmp_path):
    with pytest.raises(ValueError, match="dikalibrasi"):
        Retriever(VectorStore(HashEmbedder(), "other", tmp_path))


def test_run_benchmark_has_tag_option_to_avoid_overwriting_reports():
    src = (ROOT / "scripts" / "run_benchmark.py").read_text(encoding="utf-8")
    assert '"--tag"' in src and "benchmark_{name}{suffix}.csv" in src and "predictions_{name}{suffix}.csv" in src


def test_build_rows_supports_relevant_type_and_extra_keys(store):
    rb = load_script("run_benchmark")
    q = [{"id": "V01", "type": "relevant", "query": "kebijakan retur Tokopedia", "expected_docs": ["A1"], "expected_note": "opsional"}]
    row = rb.build_rows(store, q, 0.1, 3)[0]
    assert row["type"] == "relevant" and row["expected"] == "A1" and row["hit@3"] in (0, 1)
