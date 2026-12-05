from alu import ALU
from cu import State, CU, AccIn, ArIn, WriteData, IpIn
from cache import Cache
from collections import deque

INPUT_ADDR = 0x80
OUTPUT_ADDR = 0x84
VECTOR = 0x40


class Machine:
    def __init__(self, imem, input_schedule=()):
        self.input_schedule = deque(input_schedule)
        self.input_buffer = deque()
        self.saved_ip = 0
        self.saved_acc = 0
        self.imem = imem
        self.dmem = bytearray(256)
        self.output = bytearray()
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
        self.cache = Cache()
        self.ram_ready_at = None
        self.cache_hits = 0
        self.cache_misses = 0
        self.ticks = 0

    def opcode(self):
        return self.ir >> 24

    def operand(self):
        return self.ir & 0xFFFFFF

    def zflag(self):
        return self.acc == 0

    def _read_cached_word(self, addr):
        if self.ram_ready_at is None:
            word = self.cache.lookup(addr)
            if word is not None:
                self.cache_hits += 1
                return word

            self.cache_misses += 1
            self.ram_ready_at = self.ticks + 10
            return None

        if self.ticks < self.ram_ready_at:
            return None

        word = int.from_bytes(self.dmem[addr:addr + 4], "big")
        self.cache.fill(addr, word)
        self.ram_ready_at = None
        return word

    def _mux_acc(self, sel):
        sources = {
            AccIn.IMM: self.operand(),
            AccIn.MEM: self.dr,
            AccIn.ALU: self.alu_res,
            AccIn.ZERO: 0,
            AccIn.SAVED: self.saved_acc
        }
        return sources[sel]

    def _mux_ar(self, sel):
        sources = {
            ArIn.IR: self.operand(),
            ArIn.ACC: self.acc,
            ArIn.DR: self.dr,
            ArIn.SP_MINUS_4: self.sp - 4,
            ArIn.SP: self.sp,
            ArIn.SP_OFFSET: self.sp + self.operand()
        }
        return sources[sel]

    def _mux_dmem(self, sel):
        sources = {
            WriteData.ACC: self.acc,
            WriteData.IP: self.ip
        }
        return sources[sel]

    def _mux_ip(self, sel):
        sources = {
            IpIn.DR: self.dr,
            IpIn.OPERAND: self.operand(),
            IpIn.VECTOR: VECTOR,
            IpIn.SAVED: self.saved_ip
        }
        return sources[sel]

    def _mux_alu_left(self):
        return self.acc

    def _mux_alu_right(self):
        return self.dr

    def _exec(self, nxt):
        if self.cu.save_context:
            self.saved_ip = self.ip
            self.saved_acc = self.acc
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
            if self.cu.ar_in is ArIn.SP and self.sp == len(self.dmem):
                raise ValueError("stack underflow")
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
                if self.ar == INPUT_ADDR:
                    if not self.input_buffer:
                        raise ValueError("input port is empty")
                    self.dr = self.input_buffer.popleft()
                elif size == 4 and self.ar != OUTPUT_ADDR:
                    offset = self.ar % 4
                    word_addr = self.ar - offset

                    word = self._read_cached_word(word_addr)
                    if word is None:
                        return

                    if size == 1:
                        shift = (3 - offset) * 8
                        self.dr = (word >> shift) & 0xFF
                    else:
                        self.dr = word
                else:
                    self.dr = int.from_bytes(self.dmem[self.ar:self.ar + size], "big")
        if self.cu.mem_write:
            size = self.cu.word_size
            if self.ar + size > len(self.dmem):
                raise ValueError("memory overflow")
            if self.ar % size != 0:
                raise ValueError("unaligned ar")
            value = self._mux_dmem(self.cu.dmem_in)
            if self.ar == OUTPUT_ADDR:
                self.output.append(value & 0xFF)
            else:
                if self.ram_ready_at is None:
                    self.ram_ready_at = self.ticks + 9
                    return

                if self.ticks < self.ram_ready_at:
                    return

                self.ram_ready_at = None
                mask = (1 << (8 * size)) - 1
                data = (value & mask).to_bytes(size, "big")
                self.dmem[self.ar:self.ar + size] = data
                word_addr = self.ar - self.ar % 4
                if self.cache.lookup(word_addr) is not None:
                    updated = int.from_bytes(self.dmem[word_addr:word_addr + 4], "big")
                    self.cache.fill(word_addr, updated)
        if self.cu.ip_wr:
            self.ip = self._mux_ip(self.cu.ip_in)
        if self.cu.acc_load:
            self.acc = self._mux_acc(self.cu.acc_in) & 0xFFFFFFFF
        if self.cu.sp_inc:
            self.sp += 4

        self.state = State.HALTED if self.cu.halt else nxt

    def tick(self):
        if self.state is State.HALTED:
            return
        self.ticks += 1
        while self.input_schedule and self.input_schedule[0][0] == self.ticks:
            _, byte = self.input_schedule.popleft()
            self.input_buffer.append(byte)
        next_state = self.cu.decode(
            self.state,
            self.opcode(),
            self.zflag(),
            irq_pending=bool(self.input_buffer),
        )
        self._exec(next_state)

    def run(self):
        while self.state is not State.HALTED:
            self.tick()
        return
