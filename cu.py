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
    LD_SP = 0x10
    ST_SP = 0x11
    CALL = 0x12
    RET = 0x13
    IRET = 0x14
    EI = 0x15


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
    SAVED = auto()


class WriteData(Enum):
    IP = auto()
    ACC = auto()


class ArIn(Enum):
    ACC = auto()
    IR = auto()
    DR = auto()
    SP_MINUS_4 = auto()
    SP = auto()
    SP_OFFSET = auto()


class IpIn(Enum):
    OPERAND = auto()
    DR = auto()
    VECTOR = auto()
    SAVED = auto()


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
        Opcode.POP: AccIn.MEM,
        Opcode.LD_SP: AccIn.MEM
    }

    _ALU_OP = {
        Opcode.ADD: ALUModes.ADD,
        Opcode.SUB: ALUModes.SUB,
        Opcode.AND: ALUModes.AND,
        Opcode.OR: ALUModes.OR
    }

    def __init__(self):
        self.irq_enabled = False
        self.in_interrupt = False
        self._clear_signals()

    def _clear_signals(self):
        self.save_context = False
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
        self.sp_inc = False
        self.dmem_in = WriteData.ACC
        self.ip_in = IpIn.OPERAND
        self.word_size = 4
        self.halt = False

    def decode(self, state, opcode, zflag, irq_pending):
        self._clear_signals()
        next_state = None
        if state is State.FETCH:
            if irq_pending and self.irq_enabled and not self.in_interrupt:
                self.save_context = True
                self.ip_in = IpIn.VECTOR
                self.ip_wr = True
                self.in_interrupt = True
                next_state = State.FETCH
            else:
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

            elif op in (Opcode.PUSH, Opcode.CALL):
                self.ar_load = True
                self.ar_in = ArIn.SP_MINUS_4
                self.sp_load = True
                next_state = State.MEM_WRITE

            elif op in (Opcode.POP, Opcode.RET):
                self.ar_load = True
                self.ar_in = ArIn.SP
                next_state = State.MEM_READ

            elif op in (Opcode.LD_SP, Opcode.ST_SP):
                self.ar_in = ArIn.SP_OFFSET
                self.ar_load = True
                next_state = State.MEM_READ if op is Opcode.LD_SP else State.MEM_WRITE

            elif op is Opcode.IRET:
                if not self.in_interrupt:
                    raise ValueError("IRET outside interrupt handler")

                self.ip_in = IpIn.SAVED
                self.ip_wr = True
                self.acc_in = AccIn.SAVED
                self.acc_load = True
                self.in_interrupt = False
                next_state = State.FETCH

            elif op is Opcode.EI:
                self.irq_enabled = True
                next_state = State.FETCH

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
            elif opcode == Opcode.CALL:
                self.dmem_in = WriteData.IP
                self.ip_wr = True
            next_state = State.FETCH

        elif state is State.WRITEBACK:
            op = Opcode(opcode)
            if op is Opcode.RET:
                self.ip_in = IpIn.DR
                self.ip_wr = True
                self.sp_inc = True
            else:
                self.sp_inc = (op is Opcode.POP)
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
