"""Observabilitas agen (Lapis 5): log terstruktur JSONL dan tracing latensi per komponen.

* `TraceRecorder` dipasang sebagai `on_event` pada `ReActAgent.run`; ia mengubah peristiwa agen menjadi span
  (llm, retrieval, mcp) berikut latensi dan jumlah token, lalu meringkasnya per giliran.
* `JsonlLogger` menulis satu objek JSON per baris. Demi minimisasi data (UU PDP), teks pertanyaan TIDAK dicatat;
  yang dicatat hanya panjang dan hash pendek. Teks hanya dicatat bila SMARTSTORE_LOG_TEXT=1 (untuk evaluasi).
* Kunci API disamarkan dari setiap nilai string sebelum ditulis.

Variabel lingkungan: SMARTSTORE_LOG (jalur berkas, bawaan logs/agent_trace.jsonl; "off" mematikan log).
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

DEFAULT_LOG_PATH = "logs/agent_trace.jsonl"
RAG_TOOL_NAME = "cari_kebijakan"
_KEY_RE = re.compile(r"(?:AIza|AQ\.)[0-9A-Za-z_.\-]{20,}")


def redact(value):
    if isinstance(value, str):
        return _KEY_RE.sub("[KUNCI-DISEMBUNYIKAN]", value)
    if isinstance(value, dict):
        return {k: redact(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact(v) for v in value]
    return value


def component_of(tool_name: str) -> str:
    return "retrieval" if tool_name == RAG_TOOL_NAME else "mcp"


class JsonlLogger:
    def __init__(self, path: str | os.PathLike | None, log_text: bool = False):
        self.path = Path(path) if path else None
        self.log_text = log_text
        self._lock = threading.Lock()

    @property
    def enabled(self) -> bool:
        return self.path is not None

    def log(self, event: str, **fields) -> None:
        if not self.enabled:
            return
        rec = {"ts": datetime.now(timezone.utc).isoformat(timespec="milliseconds"), "event": event, **redact(fields)}
        try:
            with self._lock:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                with self.path.open("a", encoding="utf-8") as f:
                    f.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")
        except OSError:       # log tidak boleh mematikan aplikasi
            self.path = None


def default_logger() -> JsonlLogger:
    raw = os.environ.get("SMARTSTORE_LOG", DEFAULT_LOG_PATH)
    path = None if raw.strip().lower() in ("", "off", "0", "false", "none") else raw
    return JsonlLogger(path, log_text=os.environ.get("SMARTSTORE_LOG_TEXT") == "1")


def percentile(values, p: float):
    """Persentil dengan interpolasi linear (p dalam 0-100). None bila data kosong."""
    xs = sorted(v for v in values if v is not None)
    if not xs:
        return None
    if len(xs) == 1:
        return float(xs[0])
    k = (len(xs) - 1) * p / 100.0
    lo, hi = math.floor(k), math.ceil(k)
    return float(xs[lo] + (xs[hi] - xs[lo]) * (k - lo))


class TraceRecorder:
    """Callable `on_event` untuk ReActAgent. Satu instans per giliran."""

    def __init__(self, question: str = "", logger: JsonlLogger | None = None, model: str | None = None,
                 run_id: str | None = None):
        self.run_id = run_id or uuid.uuid4().hex[:12]
        self.logger, self.model = logger, model
        self.spans: list[dict] = []
        self._t0 = time.perf_counter()
        q = question or ""
        meta = {"question_len": len(q), "question_sha8": hashlib.sha256(q.encode("utf-8")).hexdigest()[:8]}
        if logger is not None and logger.log_text:
            meta["question"] = q
        if logger is not None:
            logger.log("run_start", run_id=self.run_id, model=model, **meta)

    def __call__(self, ev: dict) -> None:
        kind = ev.get("type")
        if kind == "llm_done":
            span = {"component": "llm", "name": "llm", "ms": ev.get("ms"),
                    "tokens_in": ev.get("tokens_in"), "tokens_out": ev.get("tokens_out")}
        elif kind == "tool_done":
            span = {"component": component_of(ev.get("name", "")), "name": ev.get("name"), "ms": ev.get("ms"),
                    "ok": ev.get("ok"), "error_code": ev.get("error_code")}
        else:
            return
        self.spans.append(span)
        if self.logger is not None:
            self.logger.log("span", run_id=self.run_id, **span)

    def summary(self) -> dict:
        def total(comp):
            return sum(s["ms"] or 0 for s in self.spans if s["component"] == comp)
        llm = [s for s in self.spans if s["component"] == "llm"]
        return {
            "run_id": self.run_id,
            "total_ms": int((time.perf_counter() - self._t0) * 1000),
            "llm_ms": total("llm"), "retrieval_ms": total("retrieval"), "mcp_ms": total("mcp"),
            "llm_calls": len(llm),
            "tool_calls": sum(1 for s in self.spans if s["component"] != "llm"),
            "tool_errors": sum(1 for s in self.spans if s["component"] != "llm" and not s.get("ok")),
            "tokens_in": sum(s.get("tokens_in") or 0 for s in llm),
            "tokens_out": sum(s.get("tokens_out") or 0 for s in llm),
        }

    def finish(self, result=None, error: str | None = None) -> dict:
        summ = self.summary()
        extra = {}
        if result is not None:
            extra = {"stopped_by": result.stopped_by, "refused": result.refused, "steps": len(result.steps),
                     "cited": [s["doc_id"] for s in result.sources]}
        if error:
            extra["error"] = error
        if self.logger is not None:
            self.logger.log("run_end", **summ, **extra)
        return summ
