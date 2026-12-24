"""patch_cpu.py: only changes the second NEON query and the x18 restore, and keeps the hashes right."""
import hashlib, struct, sys
from pathlib import Path
import pytest
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import patch_cpu as c


def binary(text: bytes, code: bytes = c.RESTORE) -> bytes:
    pg = 4096; body = bytearray(2 * pg); struct.pack_into("<8I", body, 0, 0xFEEDFACF, 0x0100000C, 0, 6, 1, 16, 0, 0)
    body[pg + 100:pg + 100 + len(text)] = text; body[2000:2000 + len(code)] = code; sig = len(body); cd = 44
    directory = struct.pack(">9I4BI", 0xFADE0C02, cd + 64, 0x20400, 2, cd, 0, 0, 2, sig, 32, 2, 0, 12, 0)
    struct.pack_into("<4I", body, 32, 0x1D, 16, sig, 20 + cd + 64)
    hs = b"".join(hashlib.sha256(body[i * pg:(i + 1) * pg]).digest() for i in range(2))
    return bytes(body) + struct.pack(">5I", 0xFADE0CC0, 20 + len(directory) + 64, 1, 0, 20) + directory.ljust(cd, b"\0") + hs


def test_patches_and_rebuilds_the_hash():
    a = binary(b"hw.optional.AdvSIMD\0" + c.BEFORE); b = c.patch(a)
    assert len(a) == len(b) and b.count(b"hw.optional.AdvSIMD\0") == 1 and c.AFTER in b and c.BEFORE not in b
    assert b[2000:2004] == c.WITHOUT_X18 and c.RESTORE not in b
    assert b[-32:] == hashlib.sha256(b[4096:8192]).digest() and b[-64:-32] == hashlib.sha256(b[:4096]).digest()


@pytest.mark.parametrize("text", [b"nothing\0", b"hw.optional.AdvSIMD\0", c.BEFORE])
def test_refuses_another_version(text):
    with pytest.raises(ValueError): c.patch(binary(text))


@pytest.mark.parametrize("code", [b"", c.RESTORE * 2])
def test_refuses_another_restore_context(code):
    with pytest.raises(ValueError): c.patch(binary(b"hw.optional.AdvSIMD\0" + c.BEFORE, code))
