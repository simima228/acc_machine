from pathlib import Path

from machine import Machine, STACK_BASE
from isa import IMAGE_SIGNATURE, decode_instruction


def split_image(raw):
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
    if len(data) > STACK_BASE:
        raise ValueError("data image overlaps reserved stack")
    return compact, code, data


def load_image(path, input_schedule=()):
    compact, code, data = split_image(Path(path).read_bytes())
    m = Machine(code, input_schedule=input_schedule, compact=compact)
    m.dmem[:len(data)] = data
    return m


def encode_image(code, data=b""):
    if not code:
        raise ValueError("empty program")
    return IMAGE_SIGNATURE + len(code).to_bytes(4, "big") + code + data


def image_listing(image, padding=None, symbols=None):
    compact, code, data = split_image(image)
    if not compact:
        raise ValueError("listing requires an AC32 image")
    symbols = symbols or {}
    lines = [".text"]
    ip = 0
    while ip < len(code):
        if padding and ip in padding:
            end = padding[ip]
            if not ip < end <= len(code) or any(code[ip:end]):
                raise ValueError(f"invalid padding at {ip:#x}")
            ip = end
            continue
        for name in symbols.get(ip, ()):
            lines.append(f"{name}:")
        op, operand, size = decode_instruction(code, ip)
        raw = code[ip:ip + size].hex(" ")
        arg = ""
        if size > 1:
            sign = "-" if operand < 0 else ""
            arg = f" {sign}0x{abs(operand):04X}"
        if operand in symbols and (op.name in ("CALL", "JMP") or op.name.startswith("B")):
            arg += "  ; " + ", ".join(symbols[operand])
        lines.append(f"0x{ip:04X}  {raw:<14}  {op.name}{arg}")
        ip += size
    lines.append(".data")
    for addr in range(0, len(data), 16):
        row = data[addr:addr + 16]
        if any(row):
            lines.append(f"0x{addr:04X}  {row.hex(' ')}")
    return "\n".join(lines) + "\n"
