from enum import Enum, auto


class ALUModes(Enum):
    ADD = auto()
    SUB = auto()
    AND = auto()
    OR = auto()


class ALU:
    def compute(self, a, b, mode):
        if mode == ALUModes.ADD:
            return (a + b) & 0xFFFFFFFF
        elif mode == ALUModes.SUB:
            return (a - b) & 0xFFFFFFFF
        elif mode == ALUModes.AND:
            return (a & b) & 0xFFFFFFFF
        elif mode == ALUModes.OR:
            return (a | b) & 0xFFFFFFFF
        else:
            raise ValueError(f"unknown ALU mode {mode}")