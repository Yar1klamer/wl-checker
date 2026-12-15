"""Exit-country flags and labels."""
from __future__ import annotations

import re
import urllib.parse

def iso_to_flag(iso):
    if not iso or len(iso) != 2 or not iso.isalpha():
        return None
    iso = iso.upper()
    return chr(0x1F1E6 + ord(iso[0]) - ord("A")) + chr(0x1F1E6 + ord(iso[1]) - ord("A"))

def extract_flag(remark, exit_iso=None):
    f = iso_to_flag(exit_iso)
    if f and exit_iso.upper() != "RU":
        return f
    m = re.search(r"[\U0001F1E6-\U0001F1FF]{2}", remark or "")
    if m:
        return m.group(0)
    if f:
        return f
    return "🌐"

def format_wl_uri(uri, label):
    base = uri.split("#", 1)[0]
    return f"{base}#{urllib.parse.quote(label)}"
