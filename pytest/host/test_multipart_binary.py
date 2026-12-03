"""Host tier — multipart uploads keep binary content byte-exact.

A firmware image is uploaded to /api/flash, /api/firmware/upload and /api/ota as a
multipart/form-data file part. The parser once stripped whitespace from each part,
so an image ending in 0x20 lost that byte: esptool padded it back as 0xFF, the
appended SHA-256 no longer matched, and the flashed part refused to boot
("Image hash failed - image is corrupt"). Seen 2026-12-03 on an ESP32-C6 image.
"""
import io
import sys
import types

import pytest

try:
    import gpiod  # noqa: F401  (on the Pi)
except ImportError:                      # a laptop: the parser needs no GPIO
    sys.modules["gpiod"] = types.ModuleType("gpiod")

import portal  # noqa: E402

BOUNDARY = "----wbtestboundary"
EDGES = [b"\x00\x01payload \x20", b"img\n", b"img\r\n", b"img\t", b" \n leading",
         b"\r\n", b"", bytes(range(256))]


def _body(fields, files):
    out = io.BytesIO()
    for name, value in fields.items():
        out.write(f"--{BOUNDARY}\r\nContent-Disposition: form-data; "
                  f"name=\"{name}\"\r\n\r\n{value}\r\n".encode())
    for name, filename, data in files:
        out.write(f"--{BOUNDARY}\r\nContent-Disposition: form-data; name=\"{name}\"; "
                  f"filename=\"{filename}\"\r\nContent-Type: application/octet-stream"
                  f"\r\n\r\n".encode())
        out.write(data)
        out.write(b"\r\n")
    out.write(f"--{BOUNDARY}--\r\n".encode())
    return out.getvalue()


def _parse(body):
    fake = types.SimpleNamespace(
        headers={"Content-Type": f"multipart/form-data; boundary={BOUNDARY}",
                 "Content-Length": str(len(body))},
        rfile=io.BytesIO(body), sent=[])
    fake._send_json = lambda obj, code=200: fake.sent.append((code, obj))
    return portal.Handler._parse_multipart(fake)


@pytest.mark.parametrize("data", EDGES, ids=[repr(e[-4:]) for e in EDGES])
def test_file_part_is_byte_exact(data):
    fields, files = _parse(_body({"slot": "SLOT1"}, [("bin@0x20000", "app.bin", data)]))
    assert fields == {"slot": "SLOT1"}
    assert [f["content"] for f in files] == [data]


def test_several_parts_each_byte_exact():
    parts = [(f"bin@0x{i:x}", f"f{i}.bin", d) for i, d in enumerate(EDGES)]
    fields, files = _parse(_body({"slot": " SLOT3 ", "chip": "esp32c6"}, parts))
    assert fields == {"slot": "SLOT3", "chip": "esp32c6"}       # text fields still trimmed
    assert [f["content"] for f in files] == [d for _, _, d in parts]
    assert [f["filename"] for f in files] == [fn for _, fn, _ in parts]
