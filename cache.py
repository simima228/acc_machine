from collections import namedtuple
from enum import Enum, auto


class WaitSel(Enum):
    RAM = auto()
    MISS = auto()
    DEC = auto()


Address = namedtuple("Address", "tag index offset word_addr")
RamControl = namedtuple("RamControl", "wait_sel wait_we ram_ready ram_en ram_we line_wr")


def address_split(addr):
    return Address(addr >> 6, (addr >> 2) & 0xF, addr & 3, (addr >> 2) & 0x3FFF)


def tag_match(cache_enabled, valid, stored_tag, tag):
    return cache_enabled and valid and stored_tag == tag


def mux_word(hit, line_data, ram_word):
    return line_data if hit else ram_word


def byte_select(word, offset, word_size):
    if word_size == 4:
        return word
    return (word >> (8 * (3 - offset))) & 0xFF


def byte_mask_decoder(offset, word_size):
    return 0b1111 if word_size == 4 else 0b1000 >> offset


def byte_merge(ram_word, write_data, offset):
    shift = 8 * (3 - offset)
    return (ram_word & ~(0xFF << shift)) | ((write_data & 0xFF) << shift)


def fill_select(ram_wr, word_size, ram_word, write_data, offset):
    if not ram_wr:
        return ram_word
    if word_size == 4:
        return write_data
    return byte_merge(ram_word, write_data, offset)


def ram_command_decoder(ram_rd, ram_wr, cache_enabled, hit, idle, last):
    hit = cache_enabled and hit
    read_hit = ram_rd and hit
    ram_en = ram_wr or (ram_rd and not hit)
    complete = ram_en and last
    ram_ready = read_hit or complete
    ram_we = ram_wr and complete
    line_wr = cache_enabled and complete and (ram_rd or (ram_wr and hit))
    wait_we = ram_en
    wait_sel = WaitSel.DEC
    if idle:
        wait_sel = WaitSel.MISS if ram_rd and cache_enabled else WaitSel.RAM
    return RamControl(wait_sel=wait_sel, wait_we=wait_we, ram_ready=ram_ready,
                      ram_en=ram_en, ram_we=ram_we, line_wr=line_wr)


def dec4(value):
    return (value - 1) & 0xF


def mux_wait(sel, wait_dec):
    return {WaitSel.RAM: 9, WaitSel.MISS: 10, WaitSel.DEC: wait_dec}[sel]


class WaitRegister:
    def __init__(self):
        self.value = 0

    @property
    def idle(self):
        return self.value == 0

    @property
    def last(self):
        return self.value == 1

    def latch(self, wait_we, next_wait):
        if wait_we:
            self.value = next_wait


class CacheLine:
    def __init__(self):
        self.valid = False
        self.tag = 0
        self.data = 0


class Cache:
    def __init__(self):
        self.lines = [CacheLine() for _ in range(16)]

    def lookup(self, addr):
        fields = address_split(addr)
        line = self.lines[fields.index]
        if tag_match(True, line.valid, line.tag, fields.tag):
            return line.data
        return None

    def fill(self, addr, value):
        fields = address_split(addr)
        line = self.lines[fields.index]
        evicted_addr = None
        if line.valid and line.tag != fields.tag:
            evicted_addr = (line.tag << 6) | (fields.index << 2)
        line.tag = fields.tag
        line.data = value
        line.valid = True
        return evicted_addr
