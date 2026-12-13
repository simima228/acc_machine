from enum import IntEnum, unique


@unique
class Opcode(IntEnum):
    LOAD_IMM = 0x01
    STORE_ADDR = 0x02
    LOAD_ADDR = 0x03
    ADD = 0x04
    SUB = 0x05
    AND = 0x06
    OR = 0x07
    JMP = 0x08
    BEQZ = 0x09
    LDB_ACC = 0x0A
    STB_IND = 0x0B
    LOAD_ACC = 0x0C
    STORE_IND = 0x0D
    PUSH = 0x0E
    POP = 0x0F
    LD_SP = 0x10
    ST_SP = 0x11
    CALL = 0x12
    RET = 0x13
    IRET = 0x14
    EI = 0x15
    SHR = 0x16
    ADC = 0x17
    LOAD = 0x18
    STORE = 0x19
    MUL = 0x1A
    DIV = 0x1B
    REM = 0x1C
    SHIFTL = 0x1D
    SHIFTR = 0x1E
    XOR = 0x1F
    NOT = 0x20
    CLC = 0x21
    CLV = 0x22
    BNEZ = 0x23
    BGTZ = 0x24
    BGEZ = 0x25
    BLTZ = 0x26
    BVS = 0x27
    BVC = 0x28
    BCS = 0x29
    BCC = 0x2A
    HALT = 0x2B
    DI = 0x2C


IMAGE_SIGNATURE = b"AC32"
_OPERAND_BYTES = {}
for width, names in (
    (0, "HALT LOAD_ACC NOT CLV CLC SHR LDB_ACC PUSH POP RET IRET EI DI"),
    (1, "LOAD STORE"),
    (2, "ADD SUB MUL DIV REM SHIFTL SHIFTR AND OR XOR ADC"),
    (
        4,
        "LOAD_IMM LOAD_ADDR STORE_ADDR STORE_IND JMP BEQZ BNEZ BGTZ BGEZ BLTZ BVS BVC BCS BCC STB_IND LD_SP ST_SP CALL",
    ),
):
    for name in names.split():
        _OPERAND_BYTES[Opcode[name]] = width


def encode_instruction(opcode, operand=None):
    if isinstance(opcode, str):
        opcode = Opcode[opcode.upper()]
    opcode = Opcode(opcode)
    width = _OPERAND_BYTES[opcode]
    prefix = bytes([opcode])
    if width == 0:
        if operand is not None:
            raise ValueError(f"{opcode.name} takes no operand")
        return prefix
    if operand is None:
        raise ValueError(f"{opcode.name} needs an operand")
    if width == 4 and -(1 << 31) <= operand < 0:
        operand += 1 << 32
    return prefix + operand.to_bytes(width, "big", signed=width == 1)


def imem_window(memory, ip):
    if not 0 <= ip < len(memory):
        raise ValueError(f"instruction address out of range: {ip:#x}")
    return memory[ip : ip + 5]


def format_decoder(window, ip):
    try:
        op = Opcode(window[0])
    except ValueError:
        raise ValueError(f"unknown opcode {window[0]:#04x} at {ip:#x}") from None
    length = 1 + _OPERAND_BYTES[op]
    if len(window) < length:
        raise ValueError(f"incomplete instruction at IP={ip:#x}")
    operand = int.from_bytes(window[1:length], "big", signed=length == 2)
    return op, operand, length


def decode_instruction(memory, ip):
    return format_decoder(imem_window(memory, ip), ip)
