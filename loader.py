from pathlib import Path

from machine import Machine, STACK_BASE
from isa import IMAGE_SIGNATURE


def load_image(path, input_schedule=()):
    raw = Path(path).read_bytes()
    compact = raw.startswith(IMAGE_SIGNATURE)
    if compact:
        raw = raw[len(IMAGE_SIGNATURE):]
    if len(raw) < 4:
        raise ValueError("header incomplete")
    code_size = int.from_bytes(raw[:4], "big")
    if code_size == 0 or (not compact and code_size % 4 != 0) or code_size > len(raw) - 4:
        raise ValueError("invalid code size")
    code = raw[4:4 + code_size]
    data = raw[4 + code_size:]
    m = Machine(code, input_schedule=input_schedule, compact=compact)
    if len(data) > STACK_BASE:
        raise ValueError("data image overlaps reserved stack")
    m.dmem[:len(data)] = data
    return m


def encode_image(code, data=b""):
    if not code:
        raise ValueError("empty program")
    return IMAGE_SIGNATURE + len(code).to_bytes(4, "big") + code + data
