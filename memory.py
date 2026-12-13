from collections import namedtuple

INPUT_ADDR = 0x80
OUTPUT_ADDR = 0x84
WORD_BYTES = 4
DMEM_SIZE = 64 * 1024
MemorySelect = namedtuple("MemorySelect", "in_rd out_wr ram_rd ram_wr read_sel")


def address_decoder(addr, mem_read, mem_write, word_size):
    if not 0 <= addr <= DMEM_SIZE - word_size:
        raise ValueError("memory overflow")
    if addr % word_size:
        raise ValueError("unaligned ar")
    if addr == INPUT_ADDR and mem_write:
        raise ValueError("input port is read-only")
    if addr == OUTPUT_ADDR and mem_read:
        raise ValueError("output port is write-only")
    if INPUT_ADDR < addr < OUTPUT_ADDR + WORD_BYTES and addr != OUTPUT_ADDR:
        raise ValueError("invalid MMIO port address")

    in_rd = mem_read and addr == INPUT_ADDR
    out_wr = mem_write and addr == OUTPUT_ADDR
    ram_rd = mem_read and not in_rd
    ram_wr = mem_write and not out_wr
    return MemorySelect(in_rd, out_wr, ram_rd, ram_wr, in_rd)


def memory_ready(select, ram_ready):
    if select.ram_rd or select.ram_wr:
        return ram_ready
    return select.in_rd or select.out_wr


def zext8(value):
    return value & 0xFF


def mux_read(read_sel, input_byte, memory_data):
    return zext8(input_byte) if read_sel else memory_data


def write_aligner(write_data, word_size):
    if word_size == WORD_BYTES:
        return write_data
    return (write_data & 0xFF) * 0x01010101


def ram_read(dmem, word_addr):
    start = word_addr << 2
    return int.from_bytes(dmem[start : start + WORD_BYTES], "big")


def ram_write(dmem, word_addr, ram_data, byte_mask):
    start = word_addr << 2
    for lane, byte in enumerate(ram_data.to_bytes(WORD_BYTES, "big")):
        if byte_mask & (0b1000 >> lane):
            dmem[start + lane] = byte
