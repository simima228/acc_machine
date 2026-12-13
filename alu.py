from enum import Enum, auto


class ALUModes(Enum):
    ADD = auto()
    SUB = auto()
    AND = auto()
    OR = auto()
    SHR = auto()
    ADC = auto()
    MUL = auto()
    DIV = auto()
    REM = auto()
    SHIFTL = auto()
    SHIFTR = auto()
    XOR = auto()
    NOT = auto()


def signed_word(value):
    value &= 0xFFFFFFFF
    return value - (1 << 32) if value & 0x80000000 else value


class ALU:
    @staticmethod
    def compute(a, b, mode, carry=0):
        a &= 0xFFFFFFFF
        b &= 0xFFFFFFFF
        if mode in (ALUModes.ADD, ALUModes.ADC, ALUModes.SUB, ALUModes.MUL):
            if mode is ALUModes.SUB:
                exact = signed_word(a) - signed_word(b)
                carry_out = a < b
            elif mode is ALUModes.MUL:
                exact = signed_word(a) * signed_word(b)
                carry_out = a * b > 0xFFFFFFFF
            else:
                extra = carry if mode is ALUModes.ADC else 0
                exact = signed_word(a) + signed_word(b) + extra
                carry_out = a + b + extra > 0xFFFFFFFF
            overflow = not -(1 << 31) <= exact < (1 << 31)
            return exact & 0xFFFFFFFF, int(carry_out), overflow
        elif mode in (ALUModes.DIV, ALUModes.REM):
            x, y = signed_word(a), signed_word(b)
            if y == 0:
                raise ValueError("division by zero")
            if mode is ALUModes.REM:
                magnitude = abs(x) % abs(y)
                return (-magnitude if x < 0 else magnitude) & 0xFFFFFFFF, 0, False
            if x == -(1 << 31) and y == -1:
                raise ValueError("integer overflow")
            quotient = abs(x) // abs(y)
            if (x < 0) != (y < 0):
                quotient = -quotient
            return quotient & 0xFFFFFFFF, 0, False
        elif mode is ALUModes.SHIFTL:
            return (a << (b & 31)) & 0xFFFFFFFF, 0, False
        elif mode is ALUModes.SHIFTR:
            return (signed_word(a) >> (b & 31)) & 0xFFFFFFFF, 0, False
        elif mode is ALUModes.XOR:
            return a ^ b, 0, False
        elif mode is ALUModes.NOT:
            return (~a) & 0xFFFFFFFF, 0, False
        elif mode == ALUModes.AND:
            return (a & b) & 0xFFFFFFFF, 0, False
        elif mode == ALUModes.OR:
            return (a | b) & 0xFFFFFFFF, 0, False
        elif mode == ALUModes.SHR:
            return (a & 0xFFFFFFFF) >> 1, 0, False
        else:
            raise ValueError(f"unknown ALU mode {mode}")
