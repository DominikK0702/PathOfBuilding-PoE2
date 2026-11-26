"""PoB import codes: zlib-compressed build XML in (url-safe) base64."""

from __future__ import annotations

import base64
import binascii
import re
import zlib


def encode_code(xml: str) -> str:
    return base64.urlsafe_b64encode(zlib.compress(xml.encode("utf-8"), 9)).decode("ascii")


def decode_code(code: str) -> str:
    code = re.sub(r"\s+", "", code or "")
    if not code:
        raise ValueError("empty build code")
    if re.match(r"^https?://", code):
        if "pobb.in" in code:
            raise ValueError("pobb.in links must be resolved first: open the link and copy the build code")
        raise ValueError("expected a PoB build code, got a URL")
    code = code.replace("+", "-").replace("/", "_")
    code += "=" * (-len(code) % 4)
    try:
        raw = base64.urlsafe_b64decode(code)
        xml = zlib.decompress(raw).decode("utf-8")
    except (binascii.Error, zlib.error, UnicodeDecodeError, ValueError) as e:
        raise ValueError(f"not a valid PoB build code ({e})") from None
    if "<PathOfBuilding" not in xml:
        raise ValueError("decoded data is not a PoB build")
    return xml
