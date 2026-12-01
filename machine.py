from enum import Enum, IntEnum, auto


class State(Enum):
    FETCH = auto()
    EXEC = auto()
    HALTED = auto()
    STORE_WRITE = auto()
    LOAD_READ = auto()


class Opcode(IntEnum):
    HALT = 0x00
    LDI = 0x01
    ST = 0x02
    LD = 0x03


class Machine:
    def __init__(self, imem):
        self.imem = imem
        self.dmem = bytearray(256)
        self.ip = 0
        self.ir = 0
        self.ar = 0
        self.acc = 0
        self.state = State.FETCH

    def opcode(self) -> int:
        return self.ir >> 24

    def operand(self):
        return self.ir & 0xFFFFFF

    def _fetch(self):
        instr = self.imem[self.ip: self.ip + 4]
        if len(instr) != 4:
            raise ValueError(f"error: incomplete instruction in IP={self.ip:#x}")
        self.ir = int.from_bytes(instr, "big")
        self.ip += 4
        self.state = State.EXEC

    def _ldi(self):
        self.acc = self.operand()
        self.state = State.FETCH

    def _halt(self):
        self.state = State.HALTED

    def _st(self):
        self.ar = self.operand()
        self.state = State.STORE_WRITE

    def _store_write(self):
        if self.ar + 4 > len(self.dmem):
            raise ValueError(f"error: memory overflow")
        self.dmem[self.ar:self.ar + 4] = self.acc.to_bytes(4, "big")
        self.state = State.FETCH

    def _ld(self):
        self.ar = self.operand()
        self.state = State.LOAD_READ

    def _load_read(self):
        if self.ar + 4 > len(self.dmem):
            raise ValueError(f"error: memory overflow")
        self.acc = int.from_bytes(self.dmem[self.ar:self.ar + 4], "big")
        self.state = State.FETCH

    def _exec(self):
        opcode = self.opcode()
        try:
            instr = Opcode(opcode)
        except ValueError:
            raise ValueError(f"unknown opcode {opcode:#04x} in IR={self.ir:#010x}")
        getattr(self, f"_{instr.name.lower()}")()  # рыбацкая уловка по вызову функции без словарей

    def tick(self):
        if self.state is State.HALTED:
            return
        getattr(self, f"_{self.state.name.lower()}")()  # тоже самое(понравилась конструкция)
