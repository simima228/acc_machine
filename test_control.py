import unittest

from cu import State, WriteData
from isa import encode_instruction as encode
from machine import Machine
from memory import address_decoder


class ControlTests(unittest.TestCase):
    def test_address_width(self):
        self.assertTrue(address_decoder(0x125, True, False, 1).ram_rd)
        with self.assertRaisesRegex(ValueError, "unaligned ar"):
            address_decoder(0x125, True, False, 4)

    def test_call_ret(self):
        m = Machine(encode("CALL", 6) + encode("HALT") + encode("RET"), compact=True)
        m.carry, m.overflow = 1, True
        m.tick()
        m.tick()
        self.assertEqual((m.sp, m.ar), (0xFFFC, 0xFFFC))
        for _ in range(9):
            m.tick()
            self.assertEqual((m.state, m.ip), (State.MEM_WRITE, 5))
            self.assertEqual(m.cu.dmem_in, WriteData.IP)
            self.assertFalse(m.cu.ip_wr)
        m.tick()
        self.assertEqual(m.dmem[-4:], (5).to_bytes(4, "big"))
        self.assertEqual((m.ip, m.ticks), (6, 12))
        m.tick()
        m.tick()
        for wait in range(10, 0, -1):
            m.tick()
            self.assertEqual((m.state, m.wait.value), (State.MEM_READ, wait))
            self.assertFalse(m.cu.dr_load)
        m.tick()
        self.assertTrue(m.cu.dr_load)
        self.assertEqual((m.state, m.dr), (State.WRITEBACK, 5))
        m.tick()
        self.assertEqual((m.ip, m.sp, m.ticks), (5, 0x10000, 26))
        self.assertEqual((m.carry, m.overflow), (1, True))

    def test_byte_write_hit(self):
        code = encode("LOAD_ADDR", 0x124) + encode("LOAD_IMM", 0xAA) + encode("STB_IND", 0x100)
        m = Machine(code + encode("HALT"), compact=True)
        m.dmem[0x100:0x104] = (0x125).to_bytes(4, "big")
        m.dmem[0x124:0x128] = bytes.fromhex("11223344")
        for _ in range(40):
            m.tick()
        self.assertEqual(m.state, State.FETCH)
        self.assertEqual(m.dmem[0x124:0x128], bytes.fromhex("11aa3344"))
        self.assertEqual(m.cache.lookup(0x124), 0x11AA3344)

    def test_irq_during_read(self):
        code = encode("EI") + encode("LOAD_ADDR", 0x100) + encode("HALT")
        handler = encode("LOAD_ADDR", 0x80) + encode("IRET")
        m = Machine(code.ljust(0x40, b"\0") + handler, [(5, 65)], compact=True)
        m.dmem[0x103] = 12
        m.carry, m.overflow = 1, True
        for _ in range(16):
            m.tick()
            self.assertFalse(m.cu.in_interrupt)
        m.tick()
        self.assertTrue(m.cu.save_context)
        self.assertEqual((m.ip, m.saved_ip, m.saved_acc), (0x40, 6, 12))
        for _ in range(4):
            m.tick()
        self.assertEqual(m.acc, 65)
        m.tick()
        m.tick()
        self.assertEqual((m.ip, m.acc, m.carry, m.overflow), (6, 12, 1, True))
        self.assertFalse(m.cu.in_interrupt)

    def test_overrun_pulse(self):
        m = Machine(encode("JMP", 0), [(i, i) for i in range(1, 18)], compact=True)
        for _ in range(16):
            m.tick()
            self.assertFalse(m.overrun)
        m.tick()
        self.assertTrue(m.overrun)
        self.assertEqual(list(m.input_buffer), list(range(1, 17)))
        m.tick()
        self.assertFalse(m.overrun)
        self.assertEqual(m.overruns, 1)

    def test_halt(self):
        m = Machine(encode("HALT"), compact=True)
        m.tick()
        self.assertFalse(m.cu.halt)
        m.tick()
        self.assertTrue(m.cu.halt)
        self.assertEqual(m.state, State.HALTED)
        m.tick()
        self.assertEqual(m.ticks, 2)
