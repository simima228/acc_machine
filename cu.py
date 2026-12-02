from enum import IntEnum, Enum, auto

from alu import ALUModes


class Opcode(IntEnum):
    HALT = 0x00
    LDI = 0x01
    ST = 0x02
    LD = 0x03
    ADD = 0x04
    SUB = 0x05
    AND = 0x06
    OR = 0x07
    JMP = 0x08
    JZ = 0x09
    LDB_ACC = 0x0A
    STB_IND = 0x0B
    LD_ACC = 0x0C
    ST_IND = 0x0D
    PUSH = 0x0E
    POP = 0x0F


class State(Enum):
    FETCH = auto()
    EXEC = auto()
    HALTED = auto()
    MEM_WRITE = auto()
    MEM_READ = auto()
    WRITEBACK = auto()
    IND_ADDR = auto()


class AccIn(Enum):
    IMM = auto()
    MEM = auto()
    ALU = auto()
    ZERO = auto()  # CLA


class ArIn(Enum):
    ACC = auto()
    IR = auto()
    DR = auto()
    SP_MINUS_4 = auto()
    SP = auto()


class CU:
    _ACC_IN = {
        Opcode.LDI: AccIn.IMM,
        Opcode.LD: AccIn.MEM,
        Opcode.LDB_ACC: AccIn.MEM,
        Opcode.LD_ACC: AccIn.MEM,
        Opcode.ADD: AccIn.ALU,
        Opcode.SUB: AccIn.ALU,
        Opcode.AND: AccIn.ALU,
        Opcode.OR: AccIn.ALU,
    }

    _ALU_OP = {
        Opcode.ADD: ALUModes.ADD,
        Opcode.SUB: ALUModes.SUB,
        Opcode.AND: ALUModes.AND,
        Opcode.OR: ALUModes.OR
    }

    def __init__(self):
        self.ir_load = False
        self.ip_inc = False
        self.ip_wr = False
        self.ar_load = False
        self.ar_in = None
        self.sp_load = False
        self.mem_read = False
        self.mem_write = False
        self.dr_load = False
        self.acc_load = False
        self.acc_in = None
        self.alu_op = None
        self.word_size = 4
        self.halt = False

    def decode(self, state, opcode, zflag):
        self.__init__()
        next_state = None
        if state is State.FETCH:
            self.ir_load = True
            self.ip_inc = True
            next_state = State.EXEC

        elif state is State.EXEC:
            try:
                op = Opcode(opcode)
            except ValueError:
                raise ValueError(f"unknown opcode {opcode:#04x}")

            if op is Opcode.HALT:
                self.halt = True
                next_state = State.HALTED

            elif op is Opcode.LDI:
                self.acc_in = AccIn.IMM
                self.acc_load = True
                next_state = State.FETCH

            elif op is Opcode.ST:
                self.ar_load = True
                self.ar_in = ArIn.IR
                next_state = State.MEM_WRITE

            elif op in (Opcode.LD, Opcode.ADD, Opcode.SUB, Opcode.AND, Opcode.OR):
                self.ar_load = True
                self.ar_in = ArIn.IR
                next_state = State.MEM_READ

            elif op is Opcode.JMP:
                self.ip_wr = True
                next_state = State.FETCH

            elif op is Opcode.JZ:
                self.ip_wr = zflag
                next_state = State.FETCH

            elif op in (Opcode.LDB_ACC, Opcode.LD_ACC):
                self.ar_load = True
                self.ar_in = ArIn.ACC
                next_state = State.MEM_READ

            elif op in (Opcode.STB_IND, Opcode.ST_IND):
                self.ar_load = True
                self.ar_in = ArIn.IR
                next_state = State.MEM_READ

            elif op is Opcode.PUSH:
                self.ar_load = True
                self.ar_in = ArIn.SP_MINUS_4
                self.sp_load = True
                next_state = State.MEM_WRITE

            elif op is Opcode.POP:
                self.ar_load = True
                self.ar_in = ArIn.SP
                self.sp_load = True
                next_state = State.MEM_READ

        elif state is State.MEM_READ:
            self.mem_read = True
            self.dr_load = True
            if opcode == Opcode.LDB_ACC:
                self.word_size = 1
            if opcode in (Opcode.STB_IND, Opcode.ST_IND):
                next_state = State.IND_ADDR
            else:
                next_state = State.WRITEBACK

        elif state is State.MEM_WRITE:
            self.mem_write = True
            if opcode == Opcode.STB_IND:
                self.word_size = 1
            next_state = State.FETCH

        elif state is State.WRITEBACK:
            op = Opcode(opcode)
            self.acc_load = True
            self.acc_in = self._ACC_IN[op]
            if self.acc_in is None:
                raise ValueError(f"no acc source for {op.name}")
            if self.acc_in is AccIn.ALU:
                self.alu_op = self._ALU_OP[op]
            next_state = State.FETCH

        elif state is State.IND_ADDR:
            self.ar_load = True
            self.ar_in = ArIn.DR
            next_state = State.MEM_WRITE

        elif state is State.HALTED:
            pass

        else:
            raise ValueError(f"unknown state")

        return next_state
