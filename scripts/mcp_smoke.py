"""Uji asap server MCP lewat transport stdio (server dijalankan sebagai subprocess).

Langkah: list_tools -> tampilkan skema ringkas -> panggil tiap alat sekali (kasus sukses) -> beberapa kasus galat.
Keluar dengan kode 1 bila ada panggilan sukses yang gagal atau kasus galat yang tidak ditolak dengan benar.

Jalankan dari akar repositori:  uv run python scripts/mcp_smoke.py
"""
from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

# (nama alat, argumen, kode galat yang diharapkan atau None bila harus sukses)
CALLS = [
    ("cari_rute_termurah", {"kota_tujuan": "Bandung"}, None),
    ("optimasi_keranjang", {"produk": ["Laptop", "Mouse"], "anggaran_ribu": 5000, "tenggat_hari": 5}, None),
    ("cek_stok", {"produk": "Laptop"}, None),
    ("status_pesanan", {"id_pesanan": "SS-1001"}, None),
    # kasus galat
    ("status_pesanan", {"id_pesanan": "SS-9999"}, "NOT_FOUND"),
    ("optimasi_keranjang", {"produk": ["Laptop"], "anggaran_ribu": 1, "tenggat_hari": 1}, "INFEASIBLE"),
    ("cari_rute_termurah", {"kota_tujuan": "Bandung Raya"}, "SCHEMA"),
    ("status_pesanan", {"id_pesanan": "SS-1001'; DROP TABLE orders;--"}, "SCHEMA"),
]


def _schema(t):
    return getattr(t, "input_schema", None) or getattr(t, "inputSchema", None) or {}


def _out_schema(t):
    return getattr(t, "output_schema", None) or getattr(t, "outputSchema", None)


async def main() -> int:
    from fastmcp import Client

    from agent.agent_core import stdio_transport

    failures = 0
    async with Client(stdio_transport()) as client:
        tools = await client.list_tools()
        print(f"== list_tools: {len(tools)} alat")
        for t in tools:
            ann = getattr(t, "annotations", None)
            read_only = getattr(ann, "read_only_hint", None) if ann is not None else None
            props = list((_schema(t).get("properties") or {}).keys())
            print(f"- {t.name}: readOnlyHint={read_only}, outputSchema={'ada' if _out_schema(t) else 'TIDAK ADA'}, parameter={props}")

        print("\n== panggilan")
        for name, args, expect in CALLS:
            res = await client.call_tool(name, args, raise_on_error=False)
            if res.is_error:
                text = " ".join(getattr(c, "text", "") for c in res.content)[:200]
                got = "SCHEMA" if "validation" in text.lower() else "PROTOCOL_ERROR"
                body = {"is_error": True, "text": text}
            else:
                body = res.structured_content or {}
                got = body.get("error_code") if body.get("ok") is False else None
            status = "OK " if got == expect else "GAGAL"
            failures += got != expect
            print(f"[{status}] {name}({json.dumps(args, ensure_ascii=False)}) -> diharapkan={expect}, hasil={got}")
            print("       " + json.dumps(body, ensure_ascii=False)[:400])
    print(f"\nRingkasan: {len(CALLS) - failures}/{len(CALLS)} sesuai harapan")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
