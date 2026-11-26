import base64
import zlib

import pytest

from pob2_mcp.codec import decode_code, encode_code

XML = '<?xml version="1.0" encoding="UTF-8"?>\n<PathOfBuilding2><Build level="1"/></PathOfBuilding2>'


def test_roundtrip():
    assert decode_code(encode_code(XML)) == XML


def test_encode_is_urlsafe():
    code = encode_code(XML * 50)
    assert "+" not in code and "/" not in code


def test_decodes_standard_b64_and_missing_padding():
    std = base64.b64encode(zlib.compress(XML.encode())).decode()
    assert decode_code(std) == XML
    assert decode_code(std.rstrip("=")) == XML
    assert decode_code("  " + std[:20] + "\n" + std[20:] + "  ") == XML


def test_invalid_code_raises_valueerror():
    with pytest.raises(ValueError):
        decode_code("not a code!!")
    with pytest.raises(ValueError):
        decode_code("")


def test_pobbin_link_rejected_with_hint():
    with pytest.raises(ValueError, match="pobb.in"):
        decode_code("https://pobb.in/abc123")
