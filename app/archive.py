import hashlib
import struct

from pydantic import BaseModel, ConfigDict, Field

MAX_FILE = 8 * 1024 * 1024
CAPACITY = 32 * 1024 * 1024


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    name: str = Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9._-]{0,99}\.elf$")
    digest: str = Field(pattern="^[a-f0-9]{64}$")
    size: int = Field(ge=52, le=MAX_FILE)


def inspect_file(name, data):
    record = Record(name=name, digest=hashlib.sha256(data).hexdigest(), size=len(data))
    if (
        data[:4] != b"\x7fELF"
        or data[4] not in (1, 2)
        or data[5] not in (1, 2)
        or data[6] != 1
    ):
        raise ValueError("Expected an ELF32 or ELF64 header with valid byte order")
    wide = data[4] == 2
    fmt = (
        ("<" if data[5] == 1 else ">") + "HHI" + ("QQQ" if wide else "III") + "IHHHHHH"
    )
    if len(data) < 16 + struct.calcsize(fmt):
        raise ValueError
    kind, machine, version, _, ph, sh, _, header, pe, pn, se, sn, _ = (
        struct.unpack_from(fmt, data, 16)
    )
    if (
        not machine
        or kind not in (1, 2, 3)
        or version != 1
        or header != 16 + struct.calcsize(fmt)
        or not (pn or sn)
    ):
        raise ValueError
    for offset, width, count, expected in [
        (ph, pe, pn, 56 if wide else 32),
        (sh, se, sn, 64 if wide else 40),
    ]:
        if count and (
            width != expected or offset < header or offset + width * count > len(data)
        ):
            raise ValueError
    if ph and sh and pn and sn and max(ph, sh) < min(ph + pe * pn, sh + se * sn):
        raise ValueError("Overlapping header tables")
    if not pn and kind == 2:
        raise ValueError("Missing program headers")
    for index in range(pn):
        start = ph + index * pe
        entry = struct.unpack_from(
            fmt[0] + ("IIQQQQQQ" if wide else "IIIIIIII"), data, start
        )
        offset, size, mem = (
            (entry[2], entry[5], entry[6]) if wide else (entry[1], entry[4], entry[5])
        )
        if offset + size > len(data) or (entry[0] == 1 and size > mem):
            raise ValueError("Invalid segment extent")
    for index in range(sn):
        entry = struct.unpack_from(
            fmt[0] + ("IIQQQQIIQQ" if wide else "IIIIIIIIII"), data, sh + index * se
        )
        if entry[1] not in (0, 8) and entry[4] + entry[5] > len(data):
            raise ValueError("Invalid section extent")
    return record


def metadata(data):
    endian = "little" if data[5] == 1 else "big"
    number = int.from_bytes(data[18:20], endian)
    names = {3: "x86", 40: "ARM", 62: "x86-64", 183: "AArch64", 243: "RISC-V"}
    return {
        "bits": data[4] * 32,
        "endian": endian,
        "machine": names.get(number, f"EM_{number}"),
    }
