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
        raise ValueError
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
    return record
