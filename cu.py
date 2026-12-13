from enum import Enum, auto

from alu import ALUModes
from isa import Opcode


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
    SAVED = auto()


class WriteData(Enum):
    IP = auto()
    ACC = auto()


class ArIn(Enum):
    ACC = auto()
    IR = auto()
    DR = auto()
    SP = auto()
    ALU = auto()


class AluLeft(Enum):
    ACC = auto()
    INSTR_ADDR = auto()
    SP = auto()


class AluRight(Enum):
    DR = auto()
    OFFSET = auto()
    WORD_BYTES = auto()


class IpIn(Enum):
    OPERAND = auto()
    DR = auto()
    VECTOR = auto()
    SAVED = auto()
    NEXT = auto()


def opcode_decoder(opcode):
    try:
        return Opcode(opcode)
    except ValueError:
        raise ValueError(f"unknown opcode {opcode:#04x}") from None


def irq_check(irq_pending, irq_enabled, in_interrupt):
    return irq_pending and irq_enabled and not in_interrupt


class CU:
    _ACC_IN = {
        Opcode.LOAD_IMM: AccIn.IMM,
        Opcode.LOAD_ADDR: AccIn.MEM,
        Opcode.LOAD: AccIn.MEM,
        Opcode.LDB_ACC: AccIn.MEM,
        Opcode.LOAD_ACC: AccIn.MEM,
        Opcode.POP: AccIn.MEM,
        Opcode.LD_SP: AccIn.MEM
    }

    _ALU_OP = {
        Opcode.ADD: ALUModes.ADD,
        Opcode.ADC: ALUModes.ADC,
        Opcode.SUB: ALUModes.SUB,
        Opcode.AND: ALUModes.AND,
        Opcode.MUL: ALUModes.MUL,
        Opcode.DIV: ALUModes.DIV,
        Opcode.REM: ALUModes.REM,
        Opcode.SHIFTL: ALUModes.SHIFTL,
        Opcode.SHIFTR: ALUModes.SHIFTR,
        Opcode.XOR: ALUModes.XOR,
        Opcode.OR: ALUModes.OR
    }

    def __init__(self):
        self.irq_enabled = False
        self.in_interrupt = False
        self._clear_signals()

    def _clear_signals(self):
        self.irq_set = False
        self.irq_clr = False
        self.ei_set = False
        self.di_clear = False
        self.save_context = False
        self.restore_flags = False
        self.ir_load = False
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
        self.alu_left_sel = AluLeft.ACC
        self.alu_right_sel = AluRight.DR
        self.dmem_in = WriteData.ACC
        self.ip_in = IpIn.OPERAND
        self.word_size = 4
        self.halt = False
        self.flags_wr = False
        self.clear_carry = False
        self.clear_overflow = False

    def latch_interrupts(self):
        if self.irq_set or self.irq_clr:
            self.in_interrupt = self.irq_set
        if self.ei_set or self.di_clear:
            self.irq_enabled = self.ei_set

    def memory_response(self, state, next_state, mem_ready):
        if not mem_ready:
            self.dr_load = False
            self.ip_wr = False
            return state
        return next_state

    def decode(self, state, opcode, zflag, irq_pending, *, negative=False, carry=False, overflow=False):
        self._clear_signals()
        op = opcode_decoder(opcode) if state not in (State.FETCH, State.HALTED) else None
        if state is State.FETCH:
            if irq_check(irq_pending, self.irq_enabled, self.in_interrupt):
                self.save_context = True
                self.ip_in = IpIn.VECTOR
                self.ip_wr = True
                self.irq_set = True
                next_state = State.FETCH
            else:
                self.ir_load = True
                self.ip_in = IpIn.NEXT
                self.ip_wr = True
                next_state = State.EXEC

        elif state is State.EXEC:

            if op is Opcode.HALT:
                self.halt = True
                next_state = State.HALTED

            elif op is Opcode.LOAD_IMM:
                self.acc_in = AccIn.IMM
                self.acc_load = True
                next_state = State.FETCH

            elif op in (Opcode.LOAD, Opcode.STORE):
                self.ar_load = True
                self.alu_left_sel = AluLeft.INSTR_ADDR
                self.alu_right_sel = AluRight.OFFSET
                self.alu_op = ALUModes.ADD
                self.ar_in = ArIn.ALU
                next_state = State.MEM_READ if op is Opcode.LOAD else State.MEM_WRITE

            elif op is Opcode.STORE_ADDR:
                self.ar_load = True
                self.ar_in = ArIn.IR
                next_state = State.MEM_WRITE

            elif op is Opcode.LOAD_ADDR or op in self._ALU_OP:
                self.ar_load = True
                self.ar_in = ArIn.IR
                next_state = State.MEM_READ

            elif op is Opcode.JMP:
                self.ip_wr = True
                next_state = State.FETCH

            elif op in (Opcode.LDB_ACC, Opcode.LOAD_ACC):
                self.ar_load = True
                self.ar_in = ArIn.ACC
                next_state = State.MEM_READ

            elif op in (Opcode.STB_IND, Opcode.STORE_IND):
                self.ar_load = True
                self.ar_in = ArIn.IR
                next_state = State.MEM_READ

            elif op in (Opcode.PUSH, Opcode.CALL):
                self.alu_left_sel = AluLeft.SP
                self.alu_right_sel = AluRight.WORD_BYTES
                self.alu_op = ALUModes.SUB
                self.ar_load = True
                self.ar_in = ArIn.ALU
                self.sp_load = True
                next_state = State.MEM_WRITE

            elif op in (Opcode.POP, Opcode.RET):
                self.ar_load = True
                self.ar_in = ArIn.SP
                next_state = State.MEM_READ

            elif op in (Opcode.LD_SP, Opcode.ST_SP):
                self.alu_left_sel = AluLeft.SP
                self.alu_right_sel = AluRight.OFFSET
                self.alu_op = ALUModes.ADD
                self.ar_in = ArIn.ALU
                self.ar_load = True
                next_state = State.MEM_READ if op is Opcode.LD_SP else State.MEM_WRITE

            elif op is Opcode.IRET:
                if not self.in_interrupt:
                    raise ValueError("iret outside interrupt handler")

                self.ip_in = IpIn.SAVED
                self.restore_flags = True
                self.ip_wr = True
                self.acc_in = AccIn.SAVED
                self.acc_load = True
                self.irq_clr = True
                next_state = State.FETCH

            elif op in (Opcode.EI, Opcode.DI):
                self.ei_set = op is Opcode.EI
                self.di_clear = op is Opcode.DI
                next_state = State.FETCH

            elif op in (Opcode.CLC, Opcode.CLV):
                self.clear_carry = op is Opcode.CLC
                self.clear_overflow = op is Opcode.CLV
                next_state = State.FETCH

            elif op in (Opcode.SHR, Opcode.NOT):
                self.alu_op = ALUModes[op.name]
                self.acc_in = AccIn.ALU
                self.acc_load = True
                next_state = State.FETCH

            else:
                self.ip_wr = branch_taken(op, zflag, negative, carry, overflow)
                next_state = State.FETCH

        elif state is State.MEM_READ:
            self.mem_read = True
            self.dr_load = True
            if op is Opcode.LDB_ACC:
                self.word_size = 1
            if op in (Opcode.STB_IND, Opcode.STORE_IND):
                next_state = State.IND_ADDR
            else:
                next_state = State.WRITEBACK

        elif state is State.MEM_WRITE:
            self.mem_write = True
            if op is Opcode.STB_IND:
                self.word_size = 1
            elif op is Opcode.CALL:
                self.dmem_in = WriteData.IP
                self.ip_wr = True
            next_state = State.FETCH

        elif state is State.WRITEBACK:
            if op in (Opcode.POP, Opcode.RET):
                self.alu_left_sel = AluLeft.SP
                self.alu_right_sel = AluRight.WORD_BYTES
                self.alu_op = ALUModes.ADD
                self.sp_load = True
            if op is Opcode.RET:
                self.ip_in = IpIn.DR
                self.ip_wr = True
            else:
                self.acc_load = True
                self.acc_in = AccIn.ALU if op in self._ALU_OP else self._ACC_IN[op]
                self.flags_wr = op in (Opcode.ADD, Opcode.ADC, Opcode.SUB, Opcode.MUL)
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
            next_state = State.HALTED

        else:
            raise ValueError(f"unknown state")

        return next_state


def branch_taken(op, zero, negative, carry, overflow):
    if op is Opcode.BEQZ:
        return zero
    if op is Opcode.BNEZ:
        return not zero
    if op is Opcode.BGTZ:
        return not negative and not zero
    if op is Opcode.BGEZ:
        return not negative
    if op is Opcode.BLTZ:
        return negative
    if op is Opcode.BVS:
        return overflow
    if op is Opcode.BVC:
        return not overflow
    if op is Opcode.BCS:
        return bool(carry)
    if op is Opcode.BCC:
        return not carry
    raise ValueError(f"unhandled opcode {op.name}")
