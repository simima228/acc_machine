import logging
from collections import deque

from alu import ALU
from cache import (
    Cache,
    WaitRegister,
    address_split,
    byte_mask_decoder,
    byte_select,
    dec4,
    fill_select,
    mux_wait,
    mux_word,
    ram_command_decoder,
    tag_match,
)
from cu import CU, AccIn, AluLeft, AluRight, ArIn, IpIn, State, WriteData
from input_schedule import checked_schedule
from isa import decode_instruction
from memory import (
    DMEM_SIZE,
    WORD_BYTES,
    address_decoder,
    memory_ready,
    mux_read,
    ram_read,
    ram_write,
    write_aligner,
)
from memory import (
    INPUT_ADDR as INPUT_ADDR,
)
from memory import (
    OUTPUT_ADDR as OUTPUT_ADDR,
)

INPUT_FIFO_SIZE = 16
VECTOR = 0x40
STACK_BASE = DMEM_SIZE - 4 * 1024
logger = logging.getLogger(__name__)


class Machine:
    def __init__(self, imem, input_schedule=(), *, compact=False):
        self.input_schedule = checked_schedule(input_schedule)
        self.input_buffer = deque[int](maxlen=INPUT_FIFO_SIZE)
        self.overrun = False
        self.overruns = 0
        self.saved_ip = 0
        self.saved_acc = 0
        self.saved_carry = 0
        self.imem = imem
        self.compact = compact
        self.instr_addr = 0
        self.overflow = False
        self.saved_overflow = False
        self.dmem = bytearray(DMEM_SIZE)
        self.output_register = 0
        self.output = bytearray()
        self.ip = 0
        self.ir = 0
        self.ar = 0
        self.acc = 0
        self.dr = 0
        self.sp = len(self.dmem)  # init stack
        self.state = State.FETCH
        self.alu = ALU()
        self.cu = CU()
        self.carry = 0
        self.cache = Cache()
        self.wait = WaitRegister()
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
            return self.ir & 0xFFFFFFFF
        return self.ir & 0xFFFFFF

    def zflag(self):
        return self.acc == 0

    def nflag(self):
        return bool(self.acc & 0x80000000)

    def _memory_access(self):
        size = self.cu.word_size
        select = address_decoder(self.ar, self.cu.mem_read, self.cu.mem_write, size)
        write_data = self._mux_dmem(self.cu.dmem_in)
        ram_ready, memory_data = False, 0
        if select.ram_rd or select.ram_wr:
            ram_ready, memory_data = self._ram_cycle(select, size, write_data)

        input_byte = self._read_fifo(select.in_rd)
        if select.out_wr:
            self._latch_output(write_data)
        read_data = mux_read(select.read_sel, input_byte, memory_data)
        return memory_ready(select, ram_ready), read_data

    def _ram_cycle(self, select, size, write_data):
        addr = address_split(self.ar)
        line = self.cache.lines[addr.index]
        hit = tag_match(self.cache_enabled, line.valid, line.tag, addr.tag)
        control = ram_command_decoder(
            select.ram_rd, select.ram_wr, self.cache_enabled, hit, self.wait.idle, self.wait.last
        )
        next_wait = mux_wait(control.wait_sel, dec4(self.wait.value))
        if select.ram_rd and self.wait.idle:
            self._log_read_start(addr, hit, next_wait)

        ram_word = 0
        if control.ram_en and control.ram_ready:
            ram_word = ram_read(self.dmem, addr.word_addr)
        word = mux_word(hit, line.data, ram_word)
        memory_data = byte_select(word, addr.offset, size)
        fill_word = fill_select(select.ram_wr, size, ram_word, write_data, addr.offset)
        ram_data = write_aligner(write_data, size)
        byte_mask = byte_mask_decoder(addr.offset, size)

        self.wait.latch(control.wait_we, next_wait)
        if control.ram_we:
            ram_write(self.dmem, addr.word_addr, ram_data, byte_mask)
        if control.line_wr:
            evicted = self.cache.fill(self.ar, fill_word)
            if select.ram_rd:
                logger.debug(
                    "tick=%d cache_fill word_addr=%#x line=%d tag=%#x evicted=%s",
                    self.ticks,
                    addr.word_addr << 2,
                    addr.index,
                    addr.tag,
                    "none" if evicted is None else hex(evicted),
                )
        if select.ram_rd and control.ram_ready and not hit:
            logger.debug("tick=%d ram_read_done addr=%#x word=%d", self.ticks, addr.word_addr << 2, ram_word)
        return control.ram_ready, memory_data

    def _log_read_start(self, addr, hit, next_wait):
        word_addr = addr.word_addr << 2
        if not self.cache_enabled:
            logger.debug("tick=%d ram_read_start addr=%#x ready_at=%d", self.ticks, word_addr, self.ticks + next_wait)
        elif hit:
            self.cache_hits += 1
            logger.debug(
                "tick=%d cache_hit addr=%#x word_addr=%#x line=%d tag=%#x",
                self.ticks,
                self.ar,
                word_addr,
                addr.index,
                addr.tag,
            )
        else:
            self.cache_misses += 1
            logger.debug(
                "tick=%d cache_miss addr=%#x word_addr=%#x line=%d tag=%#x ready_at=%d",
                self.ticks,
                self.ar,
                word_addr,
                addr.index,
                addr.tag,
                self.ticks + next_wait,
            )

    def _read_fifo(self, in_rd):
        if not in_rd:
            return 0
        if not self.input_buffer:
            raise ValueError("input port is empty")
        return self.input_buffer.popleft()

    def _latch_output(self, write_data):
        self.output_register = write_data & 0xFF
        self.output.append(self.output_register)

    def _mux_acc(self, sel, alu_res):
        sources = {AccIn.IMM: self.operand(), AccIn.MEM: self.dr, AccIn.ALU: alu_res, AccIn.SAVED: self.saved_acc}
        return sources[sel]

    def _mux_ar(self, sel, alu_res):
        sources = {
            ArIn.IR: self.operand(),
            ArIn.ALU: alu_res,
            ArIn.ACC: self.acc,
            ArIn.DR: self.dr,
            ArIn.SP: self.sp,
        }
        return sources[sel]

    def _mux_dmem(self, sel):
        sources = {WriteData.ACC: self.acc, WriteData.IP: self.ip}
        return sources[sel]

    def ip_plus_len(self, length):
        return (self.ip + length) & 0xFFFFFFFF

    def _mux_ip(self, sel, length):
        sources = {
            IpIn.DR: self.dr,
            IpIn.OPERAND: self.operand(),
            IpIn.VECTOR: VECTOR,
            IpIn.SAVED: self.saved_ip,
            IpIn.NEXT: self.ip_plus_len(length),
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
            AluRight.OFFSET: self.operand(),
            AluRight.WORD_BYTES: WORD_BYTES,
        }[sel]

    def _instruction_input(self):
        if self.compact:
            op, value, length = decode_instruction(self.imem, self.ip)
            return (int(op) << 32) | (value & 0xFFFFFFFF), length
        instr = self.imem[self.ip : self.ip + 4]
        if len(instr) != 4:
            raise ValueError(f"incomplete instruction at IP={self.ip:#x}")
        return int.from_bytes(instr, "big"), 4

    def _save_context(self):
        self.saved_ip = self.ip
        self.saved_acc = self.acc
        self.saved_carry = self.carry
        self.saved_overflow = self.overflow

    def _latch_flags(self, carry, overflow):
        if self.cu.restore_flags:
            self.carry, self.overflow = self.saved_carry, self.saved_overflow
        elif self.cu.flags_wr:
            self.carry, self.overflow = carry, overflow
        if self.cu.clear_carry:
            self.carry = 0
        if self.cu.clear_overflow:
            self.overflow = False

    def _exec(self, nxt):
        read_data = 0
        if self.cu.mem_read or self.cu.mem_write:
            mem_ready, read_data = self._memory_access()
            nxt = self.cu.memory_response(self.state, nxt, mem_ready)

        instruction, length = 0, 0
        if self.cu.ir_load:
            instruction, length = self._instruction_input()

        alu_res, carry, overflow = 0, 0, False
        if self.cu.alu_op is not None:
            left = self._mux_alu_left(self.cu.alu_left_sel)
            right = self._mux_alu_right(self.cu.alu_right_sel)
            alu_res, carry, overflow = self.alu.compute(left, right, self.cu.alu_op, self.carry)

        if self.cu.sp_load:
            if alu_res < STACK_BASE:
                raise ValueError("stack overflow")
            if alu_res > DMEM_SIZE:
                raise ValueError("stack underflow")
        addr, next_ip, next_acc = self.ar, self.ip, self.acc
        if self.cu.ar_load:
            addr = self._mux_ar(self.cu.ar_in, alu_res)
            if self.cu.alu_left_sel is AluLeft.SP and not STACK_BASE <= addr < DMEM_SIZE:
                raise ValueError("stack address out of range")
            if self.cu.ar_in is ArIn.SP and self.sp == len(self.dmem):
                raise ValueError("stack underflow")
        if self.cu.ip_wr:
            next_ip = self._mux_ip(self.cu.ip_in, length)
        if self.cu.acc_load:
            next_acc = self._mux_acc(self.cu.acc_in, alu_res)
        if self.cu.save_context:
            self._save_context()
        if self.cu.ir_load:
            self.instr_addr = self.ip
            self.ir = instruction
        if self.cu.dr_load:
            self.dr = read_data
        if self.cu.ar_load:
            self.ar = addr
        if self.cu.sp_load:
            self.sp = alu_res
        if self.cu.ip_wr:
            self.ip = next_ip
        if self.cu.acc_load:
            self.acc = next_acc & 0xFFFFFFFF
        self._latch_flags(carry, overflow)
        self.cu.latch_interrupts()
        self.state = nxt

    def _receive_input(self):
        self.overrun = False
        input_valid = bool(self.input_schedule) and self.input_schedule[0][0] == self.ticks
        if not input_valid:
            return
        _, byte = self.input_schedule.popleft()
        if len(self.input_buffer) == INPUT_FIFO_SIZE:
            self.overrun = True
            self.overruns += 1
            logger.debug("tick=%d input_overrun byte=%#x overruns=%d", self.ticks, byte, self.overruns)
        else:
            self.input_buffer.append(byte)

    def tick(self):
        if self.state is State.HALTED:
            return
        self.ticks += 1
        self._receive_input()
        next_state = self.cu.decode(
            self.state,
            self.opcode(),
            self.zflag(),
            irq_pending=bool(self.input_buffer),
            negative=self.nflag(),
            carry=self.carry,
            overflow=self.overflow,
        )
        state_before = self.state
        ip_before = self.ip

        self._exec(next_state)

        logger.debug(
            f"tick={self.ticks} {state_before.name}->{self.state.name} IP={ip_before:#x}->{self.ip:#x}"
            f" IR={self.ir} ACC={self.acc} AR={self.ar} DR={self.dr} SP={self.sp:#x} irq={self.cu.in_interrupt}",
        )

    def run(self, limit=None):
        if limit is not None and (type(limit) is not int or limit <= 0):
            raise ValueError("tick limit must be a positive integer")
        start = self.ticks
        while self.state is not State.HALTED:
            if limit is not None and self.ticks - start >= limit:
                raise TimeoutError(f"tick limit {limit} reached at IP={self.ip:#x}, state={self.state.name}")
            self.tick()
