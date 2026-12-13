import unittest
from pathlib import Path

from alu import ALU, ALUModes, signed_word
from cu import State
from isa import encode_instruction as encode
from loader import split_image
from machine import Machine
from translator import translate


def execute(image, data=b"", cache=True):
    compact, code, initial = split_image(image)
    machine = Machine(code, enumerate(data, 1), compact=compact)
    machine.dmem[: len(initial)] = initial
    machine.cache_enabled = cache
    machine.run(limit=250000)
    return machine


class RpnTests(unittest.TestCase):
    source = Path(__file__).with_name("examples") / "infix_to_rpn.lisp"
    image = translate(source.read_text(encoding="utf-8"))

    def test_first_line_only(self):
        for cache in (True, False):
            with self.subTest(cache=cache):
                m = execute(self.image, b"1+2\n3\n", cache)
                self.assertEqual(m.output, b"1 2 +")
                self.assertFalse(m.cu.irq_enabled)
                self.assertEqual(bytes(m.input_buffer), b"3\n")

    def test_invalid_syntax(self):
        for expr in (b"", b" ", b"1++2", b"1+", b"*2", b"()", b"1 2", b"2(3)", b"(1)2", b"(1+)", b"(1", b"1)", b"1a"):
            with self.subTest(expr=expr):
                self.assertEqual(execute(self.image, expr + b"\n").output, b"-1")

    def test_precedence_and_spaces(self):
        self.assertEqual(execute(self.image, b"12 + (3-2)*4\n").output, b"12 3 2 - 4 * +")


class RuntimeTests(unittest.TestCase):
    def test_user_function_overrides_runtime(self):
        program = "(defun print-int (x) x) (write-byte (print-int 65))"
        self.assertEqual(execute(translate(program)).output, b"A")

    def test_signed_division(self):
        for x, y, expected in (
            (-7, 3, -2),
            (7, -3, -2),
            (-7, -3, 2),
            (7, 3, 2),
            (-1, 3, 0),
            (-2147483648, 1, -2147483648),
        ):
            with self.subTest(x=x, y=y):
                q = signed_word(ALU.compute(x, y, ALUModes.DIV)[0])
                r = signed_word(ALU.compute(x, y, ALUModes.REM)[0])
                self.assertEqual(q, expected)
                self.assertEqual(q * y + r, x)

    def test_tick_limit(self):
        m = Machine(encode("JMP", 0), compact=True)
        with self.assertRaisesRegex(TimeoutError, "tick limit 5"):
            m.run(limit=5)
        self.assertEqual(m.ticks, 5)
        with self.assertRaises(ValueError):
            m.run(limit=0)
        m = Machine(encode("HALT"), compact=True)
        m.run(limit=2)
        self.assertEqual(m.state, State.HALTED)
