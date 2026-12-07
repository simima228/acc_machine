from isa import decode_instruction
from alu import ALU
from cu import State, CU, AccIn, ArIn, WriteData, IpIn, AluLeft, AluRight
from cache import Cache
from collections import deque
import logging

INPUT_ADDR = 0x80
OUTPUT_ADDR = 0x84
VECTOR = 0x40
WORD_BYTES = 4
DMEM_SIZE = 64 * 1024
STACK_BASE = DMEM_SIZE - 4 * 1024
logger = logging.getLogger(__name__)


class Machine:
    def __init__(self, imem, input_schedule=(), *, compact=False):
        self.input_schedule = deque(input_schedule)
        self.input_buffer = deque()
        self.saved_ip = 0
        self.saved_acc = 0
        self.saved_carry = 0
        self.imem = imem
        self.compact = compact
        self.instr_addr = 0
        self.instr_size = 4
        self.decoded_operand = 0
        self.overflow = False
        self.saved_overflow = False
        self.dmem = bytearray(DMEM_SIZE)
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
        self.carry = 0
        self.cache = Cache()
        self.ram_ready_at = None
        self.cache_hits = 0
        self.cache_misses = 0
        self.ticks = 0
        self.cache_enabled = True

    def opcode(self):
        if self.compact:
            return self.ir >> 32
        return self.ir >> 24

    def operand(self):
        if self.compact:
            return self.decoded_operand
        return self.ir & 0xFFFFFF

    def zflag(self):
        return self.acc == 0

    def _read_cached_word(self, addr):
        if self.ram_ready_at is None:
            if self.cache_enabled:
                word = self.cache.lookup(addr)
                if word is not None:
                    self.cache_hits += 1
                    logger.debug(f"tick={self.ticks} cache_hit addr={addr:#x}")
                    return word

                self.cache_misses += 1
                self.ram_ready_at = self.ticks + 10
                event = "cache_miss"
            else:
                self.ram_ready_at = self.ticks + 9
                event = "ram_read_start"
            logger.debug(f"tick={self.ticks} {event} addr={addr:#x}, ready_at={self.ram_ready_at}")
            return None

        if self.ticks < self.ram_ready_at:
            return None

        word = int.from_bytes(self.dmem[addr:addr + 4], "big")
        if self.cache_enabled:
            self.cache.fill(addr, word)
        self.ram_ready_at = None
        logger.debug(f"tick={self.ticks} ram_read_done addr={addr:#x} word={word}")
        return word

    def _mux_acc(self, sel):
        sources = {
            AccIn.IMM: self.operand(),
            AccIn.MEM: self.dr,
            AccIn.ALU: self.alu_res,
            AccIn.SAVED: self.saved_acc
        }
        return sources[sel]

    def _mux_ar(self, sel):
        sources = {
            ArIn.IR: self.operand(),
            ArIn.ALU: self.alu_res,
            ArIn.ACC: self.acc,
            ArIn.DR: self.dr,
            ArIn.SP: self.sp,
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

    def _mux_alu_left(self, sel):
        return {
            AluLeft.ACC: self.acc,
            AluLeft.INSTR_ADDR: self.instr_addr,
            AluLeft.SP: self.sp,
        }[sel]

    def _mux_alu_right(self, sel):
        return {
            AluRight.DR: self.dr,
            AluRight.OFFSET: self.operand() & 0xFFFFFFFF,
            AluRight.WORD_BYTES: WORD_BYTES,
        }[sel]

    def _exec(self, nxt):
        if self.cu.save_context:
            self.saved_ip = self.ip
            self.saved_acc = self.acc
            self.saved_carry = self.carry
            self.saved_overflow = self.overflow
        if self.cu.restore_flags:
            self.carry = self.saved_carry
            self.overflow = self.saved_overflow
        if self.cu.ir_load:
            self.instr_addr = self.ip
            if not self.compact:
                instr = self.imem[self.ip:self.ip + 4]
                if len(instr) != 4:
                    raise ValueError(f"incomplete instruction at IP={self.ip:#x}")
                self.ir = int.from_bytes(instr, "big")
            else:
                op, value, self.instr_size = decode_instruction(self.imem, self.ip)
                self.decoded_operand = value
                self.ir = (int(op) << 32) | (value & 0xFFFFFFFF)
        if self.cu.ip_inc:
            self.ip += self.instr_size
        if self.cu.clear_carry:
            self.carry = 0
        if self.cu.clear_overflow:
            self.overflow = False
        if self.cu.sp_load and self.sp < STACK_BASE + WORD_BYTES:
            raise ValueError("stack overflow")
        if self.cu.alu_op is not None:
            left = self._mux_alu_left(self.cu.alu_left_sel)
            right = self._mux_alu_right(self.cu.alu_right_sel)
            self.alu_res, carry = self.alu.compute(left, right, self.cu.alu_op, self.carry)
            if self.cu.flags_write:
                self.overflow = self.alu.overflow
                self.carry = carry
        if self.cu.ar_load or self.cu.sp_load:
            addr = self._mux_ar(self.cu.ar_in)
            if self.cu.alu_left_sel is AluLeft.SP and not STACK_BASE <= addr < DMEM_SIZE:
                raise ValueError("stack address out of range")
            if self.cu.ar_in is ArIn.SP and self.sp == len(self.dmem):
                raise ValueError("stack underflow")
            if self.cu.ar_load:
                self.ar = addr
            if self.cu.sp_load:
                self.sp = addr
        size = self.cu.word_size
        if self.cu.mem_read or self.cu.mem_write:
            if self.ar + size > len(self.dmem):
                raise ValueError("memory overflow")
            if self.ar % size != 0:
                raise ValueError("unaligned ar")
            if INPUT_ADDR <= self.ar < OUTPUT_ADDR + WORD_BYTES and self.ar not in (INPUT_ADDR, OUTPUT_ADDR):
                raise ValueError("invalid MMIO port address")
        if self.cu.mem_read:
            if self.cu.dr_load:
                if self.ar == INPUT_ADDR:
                    if not self.input_buffer:
                        raise ValueError("input port is empty")
                    self.dr = self.input_buffer.popleft()
                elif self.ar == OUTPUT_ADDR:
                    raise ValueError("output port is write-only")
                else:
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
        if self.cu.mem_write:
            if self.ar == INPUT_ADDR:
                raise ValueError("input port is read-only")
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
                if self.cache_enabled and self.cache.lookup(word_addr) is not None:
                    updated = int.from_bytes(self.dmem[word_addr:word_addr + 4], "big")
                    self.cache.fill(word_addr, updated)
        if self.cu.ip_wr:
            self.ip = self._mux_ip(self.cu.ip_in)
        if self.cu.acc_load:
            self.acc = self._mux_acc(self.cu.acc_in) & 0xFFFFFFFF
        if self.cu.sp_inc:
            self.sp += WORD_BYTES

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
            negative=bool(self.acc & 0x80000000), carry=self.carry, overflow=self.overflow,
        )
        state_before = self.state
        ip_before = self.ip

        self._exec(next_state)

        logger.debug(
            f"tick={self.ticks} {state_before.name}->{self.state.name} IP={ip_before}->{self.ip}"
            f" IR={self.ir} ACC={self.acc} AR={self.ar} DR={self.dr} SP={self.sp} irq={self.cu.in_interrupt}",
        )

    def run(self):
        while self.state is not State.HALTED:
            self.tick()
        return
