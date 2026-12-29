# -*- coding: utf-8 -*-
# Parte di py-LAMP (GPL v3 o successiva).
"""Testi in italiano e inglese, scritti uno accanto all'altro nel codice."""
from __future__ import annotations

import ctypes

_lang = 'en'


def set_language(lang: str = '') -> None:
    """'it', 'en' oppure vuota: la lingua dell'interfaccia di Windows."""
    global _lang
    if not lang:
        lang = 'it' if ctypes.windll.kernel32.GetUserDefaultUILanguage() & 0x3FF == 0x10 else 'en'
    _lang = 'it' if lang == 'it' else 'en'


def tr(it: str, en: str) -> str:
    return it if _lang == 'it' else en
