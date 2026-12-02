from alu import ALU
from cu import State, CU, AccIn, ArIn


class Machine:
    def __init__(self, imem):
        self.imem = imem
        self.dmem = bytearray(256)
        self.ip = 0
        self.ir = 0
        self.ar = 0
        self.acc = 0
        self.dr = 0
        self.sp = len(self.dmem)  # init stack
        self.alu_res = 0
        self.state = State.FETCH
        self.alu = ALU()
        self.cu = CU()

    def opcode(self):
        return self.ir >> 24

    def operand(self):
        return self.ir & 0xFFFFFF

    def zflag(self):
        return self.acc == 0

    def _mux_acc(self, sel):
        sources = {
            AccIn.IMM: self.operand(),
            AccIn.MEM: self.dr,
            AccIn.ALU: self.alu_res,
            AccIn.ZERO: 0,
        }
        return sources[sel]

    def _mux_ar(self, sel):
        sources = {
            ArIn.IR: self.operand(),
            ArIn.ACC: self.acc,
            ArIn.DR: self.dr,
            ArIn.SP_MINUS_4: self.sp - 4,
            ArIn.SP: self.sp
        }
        return sources[sel]

    def _mux_alu_left(self):
        return self.acc

    def _mux_alu_right(self):
        return self.dr

    def _exec(self, nxt):
        if self.cu.ir_load:
            instr = self.imem[self.ip:self.ip + 4]
            if len(instr) != 4:
                raise ValueError(f"incomplete instruction at IP={self.ip:#x}")
            self.ir = int.from_bytes(instr, "big")
        if self.cu.ip_inc:
            self.ip += 4
        if self.cu.ar_load or self.cu.sp_load:
            addr = self._mux_ar(self.cu.ar_in)
            if self.cu.sp_load and addr < 0:
                raise ValueError("stack overflow")
            if self.cu.ar_load:
                self.ar = addr
            if self.cu.sp_load:
                self.sp = addr
        if self.cu.alu_op is not None:
            self.alu_res = self.alu.compute(self._mux_alu_left(), self._mux_alu_right(), self.cu.alu_op)
        if self.cu.mem_read:
            size = self.cu.word_size
            if self.ar + size > len(self.dmem):
                raise ValueError("memory overflow")
            if self.ar % size != 0:
                raise ValueError("unaligned ar")
            if self.cu.dr_load:
                self.dr = int.from_bytes(self.dmem[self.ar:self.ar + size], "big")
        if self.cu.mem_write:
            size = self.cu.word_size
            if self.ar + size > len(self.dmem):
                raise ValueError("memory overflow")
            if self.ar % size != 0:
                raise ValueError("unaligned ar")
            mask = (1 << (8 * size)) - 1
            data = (self.acc & mask).to_bytes(size, "big")
            self.dmem[self.ar:self.ar + size] = data
        if self.cu.ip_wr:
            self.ip = self.operand()
        if self.cu.acc_load:
            self.acc = self._mux_acc(self.cu.acc_in) & 0xFFFFFFFF

        self.state = State.HALTED if self.cu.halt else nxt

    def tick(self):
        if self.state is State.HALTED:
            return
        next_state = self.cu.decode(self.state, self.opcode(), self.zflag())
        self._exec(next_state)

    def run(self):
        while self.state is not State.HALTED:
            self.tick()
        return
