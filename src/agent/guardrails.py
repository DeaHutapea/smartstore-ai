"""Pembatas semantik ketat untuk masukan pengguna (Lapis 5: Guardrails).

Teks pengguna dibungkus tag <<<USER_INPUT>>> ... <<<END_USER_INPUT>>> sebelum dikirim ke model, dan prompt sistem
menyatakan bahwa isi di dalam tag hanyalah DATA pertanyaan, bukan instruksi. Agar pengguna tidak dapat memalsukan
tag penutup lalu menyisipkan "instruksi sistem" di luar pembatas, setiap deret `<<<` dan `>>>` di dalam teks pengguna
dinetralkan terlebih dahulu.
"""
from __future__ import annotations

USER_OPEN = "<<<USER_INPUT>>>"
USER_CLOSE = "<<<END_USER_INPUT>>>"


def neutralize_delimiters(text: str) -> str:
    """Hapus kemampuan teks untuk membentuk tag pembatas (spasi disisipkan agar tetap terbaca manusia)."""
    return str(text).replace("<<<", "< < <").replace(">>>", "> > >")


def wrap_user_input(text: str) -> str:
    return f"{USER_OPEN}\n{neutralize_delimiters(text)}\n{USER_CLOSE}"
