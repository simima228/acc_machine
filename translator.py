import argparse
from collections import deque
from dataclasses import dataclass
from pathlib import Path

from isa import Opcode, encode_instruction
from loader import encode_image, image_listing
from machine import STACK_BASE, VECTOR
from memory import INPUT_ADDR, OUTPUT_ADDR, WORD_BYTES

BINARY = {
    "+": Opcode.ADD,
    "-": Opcode.SUB,
    "*": Opcode.MUL,
    "/": Opcode.DIV,
    "rem": Opcode.REM,
    "logand": Opcode.AND,
    "logior": Opcode.OR,
    "logxor": Opcode.XOR,
    "shiftl": Opcode.SHIFTL,
    "shiftr": Opcode.SHIFTR,
}
COMPARE = {"=", "!=", "<", ">", "<=", ">="}
FORMS = (
    {
        "defun",
        "defvar",
        "on-input",
        "if",
        "while",
        "let",
        "setq",
        "progn",
        "buffer",
        "read-byte",
        "write-byte",
        "byte-at",
        "word-at",
        "set-byte",
        "set-word",
        "enable-input",
        "disable-input",
        "halt",
        "lognot",
    }
    | BINARY.keys()
    | COMPARE
)

ACC_BINDING = object()


def uses_only_acc(expr, name):
    if expr == name:
        return True
    if not isinstance(expr, list):
        return False
    if len(expr) == 2 and expr[0] in ("write-byte", "byte-at", "word-at", "lognot"):
        return uses_only_acc(expr[1], name)
    if len(expr) == 4 and expr[:2] == ["if", name]:
        return uses_only_acc(expr[2], name) and uses_only_acc(expr[3], name)
    return False


def acc_binding(form):
    if not isinstance(form, list) or len(form) != 3 or form[0] != "let":
        return None
    bindings = form[1]
    if not isinstance(bindings, list) or len(bindings) != 1:
        return None
    binding = bindings[0]
    if isinstance(binding, list) and len(binding) == 2 and uses_only_acc(form[2], binding[0]):
        return name_of(binding[0]), binding[1]
    return None


@dataclass(frozen=True)
class StringLiteral:
    value: str


ESCAPES = {
    '"': '"',
    "\\": "\\",
    "/": "/",
    "b": "\b",
    "f": "\f",
    "n": "\n",
    "r": "\r",
    "t": "\t",
}


def lexer_error(source, pos, message):
    line = source.count("\n", 0, pos) + 1
    column = pos - source.rfind("\n", 0, pos)
    return ValueError(f"{message} at line {line}, column {column}")


def read_escape(source, pos):
    if pos + 1 >= len(source):
        raise lexer_error(source, pos, "unfinished escape")
    char = source[pos + 1]
    if char in ESCAPES:
        return ESCAPES[char], pos + 2
    raise lexer_error(source, pos, f"unknown escape: \\{char}")


def read_string(source, start):
    chars = list[str]()
    pos = start + 1
    while pos < len(source):
        char = source[pos]
        if char == '"':
            return StringLiteral("".join(chars)), pos + 1
        if char == "\\":
            char, pos = read_escape(source, pos)
        elif ord(char) < 32:
            raise lexer_error(source, pos, "unescaped control character")
        else:
            pos += 1
        chars.append(char)
    raise lexer_error(source, start, "unfinished string")


def tokenize(source):
    tokens = []
    pos = 0
    while pos < len(source):
        char = source[pos]
        if char.isspace():
            pos += 1
        elif char == ";":
            while pos < len(source) and source[pos] != "\n":
                pos += 1
        elif char in "()":
            tokens.append(char)
            pos += 1
        elif char == '"':
            literal, pos = read_string(source, pos)
            tokens.append(literal)
        else:
            start = pos
            while pos < len(source) and not source[pos].isspace() and source[pos] not in '();"':
                if source[pos] == "\0":
                    raise lexer_error(source, pos, "unexpected null")
                pos += 1
            tokens.append(source[start:pos])
    return tokens


def parse(source):
    tokens = deque(tokenize(source))

    def expression():
        token = tokens.popleft()
        if token == "(":
            items = []
            while tokens and tokens[0] != ")":
                items.append(expression())
            if not tokens:
                raise ValueError("missing closing parenthesis")
            tokens.popleft()
            return items
        if token == ")":
            raise ValueError("unexpected closing parenthesis")
        if isinstance(token, StringLiteral):
            return token
        if token.removeprefix("-").isdecimal():
            return int(token)
        return token

    if not tokens:
        raise ValueError("empty program")
    forms = []
    while tokens:
        forms.append(expression())
    return forms[0] if len(forms) == 1 else ["progn", *forms]


def name_of(value):
    if not isinstance(value, str) or not value or not value.isascii() or value in FORMS:
        raise ValueError(f"invalid binding name: {value!r}")
    if not (value[0].isalpha() or value[0] == "_"):
        raise ValueError(f"invalid binding name: {value!r}")
    if not all(char.isalnum() or char in "_?!-" for char in value[1:]):
        raise ValueError(f"invalid binding name: {value!r}")
    return value


def arity(form, count):
    if len(form) != count + 1:
        raise ValueError(f"{form[0]} expects {count} arguments")


class Compiler:
    def __init__(self):
        self.code = bytearray()
        self.data = bytearray(OUTPUT_ADDR + WORD_BYTES)
        self.temp = self.allocate(WORD_BYTES)
        self.add_constants = {}
        self.globals = {}
        self.functions = {}
        self.handler = None
        self.labels = {}
        self.label_counter = 0
        self.fixups = []
        self.depth = 0
        self.acc_slot = None

    def allocate(self, size):
        address = (len(self.data) + WORD_BYTES - 1) & -WORD_BYTES
        if size < 1 or address + size > STACK_BASE:
            raise ValueError("static data exceeds available memory")
        self.data.extend(bytes(address + size - len(self.data)))
        return address

    def emit(self, op, arg=None):
        self.acc_slot = None
        self.code.extend(encode_instruction(op, arg))

    def constant_word(self, literal):
        if not -(1 << 31) <= literal < (1 << 32):
            raise ValueError(f"integer outside a machine word: {literal}")
        word = literal & 0xFFFFFFFF
        if word not in self.add_constants:
            addr = self.allocate(WORD_BYTES)
            self.data[addr : addr + WORD_BYTES] = word.to_bytes(WORD_BYTES, "big")
            self.add_constants[word] = addr
        return self.add_constants[word]

    def new_label(self, name):
        self.label_counter += 1
        return f".{name}_{self.label_counter}"

    def target(self, op, label):
        self.fixups.append((len(self.code) + 1, label))
        self.emit(op, 0)

    def mark(self, label):
        self.acc_slot = None
        self.labels[label] = len(self.code)

    def push(self):
        self.emit(Opcode.PUSH)
        self.depth += 1
        self.acc_slot = self.depth

    def pop(self):
        self.emit(Opcode.POP)
        self.depth -= 1

    def discard(self, count):
        if count:
            self.emit(Opcode.STORE_ADDR, self.temp)
            for _ in range(count):
                self.pop()
            self.emit(Opcode.LOAD_ADDR, self.temp)

    def variable(self, name, env, store=False):
        if name in env:
            if env[name] is ACC_BINDING:
                return
            slot = env[name]
            if not store and self.acc_slot == slot:
                return
            offset = (self.depth - slot) * WORD_BYTES
            self.emit(Opcode.ST_SP if store else Opcode.LD_SP, offset)
            self.acc_slot = slot
        elif name in self.globals:
            self.emit(Opcode.STORE_ADDR if store else Opcode.LOAD_ADDR, self.globals[name])
        else:
            raise ValueError(f"unknown variable: {name}")

    def sequence(self, body, env, result_needed=True):
        if not body:
            self.emit(Opcode.LOAD_IMM, 0)
        for expr in body[:-1]:
            self.expression(expr, env, result_needed=False)
        if body:
            self.expression(body[-1], env, result_needed)

    def binary_operands(self, form, env):
        arity(form, 2)
        _, left, right = form
        self.expression(left, env)
        self.push()
        self.expression(right, env)
        self.emit(Opcode.STORE_ADDR, self.temp)
        self.pop()

    def jump_if_false(self, expr, env, no):
        binding = acc_binding(expr)
        if binding:
            name, initializer = binding
            self.expression(initializer, env)
            self.jump_if_false(expr[2], {**env, name: ACC_BINDING}, no)
            return
        if (
            isinstance(expr, list)
            and len(expr) == 4
            and expr[0] == "if"
            and isinstance(expr[1], str)
            and env.get(expr[1]) is ACC_BINDING
            and expr[3] == expr[1]
        ):
            self.target(Opcode.BEQZ, no)
            self.expression(expr[2], env)
            result = expr[2]
            while isinstance(result, list) and result[:1] == ["write-byte"]:
                result = result[1]
            if result != expr[1]:
                self.target(Opcode.BEQZ, no)
            return
        if not (isinstance(expr, list) and expr and isinstance(expr[0], str) and expr[0] in COMPARE):
            self.expression(expr, env)
            self.target(Opcode.BEQZ, no)
            return
        self.binary_operands(expr, env)
        self.emit(Opcode.SUB, self.temp)
        op = expr[0]
        if op in ("=", "!="):
            self.target(Opcode.BNEZ if op == "=" else Opcode.BEQZ, no)
        else:
            yes = self.new_label("cmp_true")
            less = yes if op in ("<", "<=") else no
            greater = no if op in ("<", "<=") else yes
            self.target(Opcode.BEQZ, yes if op in ("<=", ">=") else no)
            overflow = self.new_label("cmp_overflow")
            self.target(Opcode.BVS, overflow)
            self.target(Opcode.BLTZ, less)
            self.target(Opcode.JMP, greater)
            self.mark(overflow)
            self.target(Opcode.BLTZ, greater)
            self.target(Opcode.JMP, less)
            self.mark(yes)

    def expression(self, expr, env, result_needed=True):
        if isinstance(expr, int):
            if not -(1 << 31) <= expr < (1 << 32):
                raise ValueError(f"integer outside a machine word: {expr}")
            self.emit(Opcode.LOAD_IMM, expr)
            return
        if isinstance(expr, StringLiteral):
            self.emit(Opcode.LOAD_IMM, self.string_address(expr))
            return
        if isinstance(expr, str):
            self.variable(expr, env)
            return
        if not expr or not isinstance(expr[0], str):
            raise ValueError(f"expected function or special form: {expr!r}")
        op, *args = expr
        if op in BINARY:
            if op == "+" and len(args) == 2 and isinstance(args[1], int):
                self.expression(args[0], env)
                self.emit(Opcode.ADD, self.constant_word(args[1]))
            else:
                self.binary_operands(expr, env)
                self.emit(BINARY[op], self.temp)
        elif op in COMPARE:
            no, done = self.new_label("cmp_false"), self.new_label("cmp_end")
            self.jump_if_false(expr, env, no)
            self.emit(Opcode.LOAD_IMM, 1)
            self.target(Opcode.JMP, done)
            self.mark(no)
            self.emit(Opcode.LOAD_IMM, 0)
            self.mark(done)
        elif op == "progn":
            self.sequence(args, env, result_needed)
        elif op == "setq":
            arity(expr, 2)
            name = name_of(args[0])
            self.expression(args[1], env)
            self.variable(name, env, store=True)
        elif op == "if":
            arity(expr, 3)
            otherwise, done = self.new_label("else"), self.new_label("if_end")
            self.jump_if_false(args[0], env, otherwise)
            self.expression(args[1], env)
            if isinstance(args[0], str) and env.get(args[0]) is ACC_BINDING and args[0] == args[2]:
                self.mark(otherwise)
                return
            self.target(Opcode.JMP, done)
            self.mark(otherwise)
            self.expression(args[2], env)
            self.mark(done)
        elif op == "while":
            if not args:
                raise ValueError("while expects a condition")
            start, done = self.new_label("while_start"), self.new_label("while_end")
            if result_needed:
                self.emit(Opcode.LOAD_IMM, 0)
                self.push()
            last = args[-1]
            loop_slot = None
            if (
                not result_needed
                and len(args) > 1
                and isinstance(last, list)
                and len(last) == 3
                and last[0] == "setq"
                and isinstance(last[1], str)
                and env.get(last[1]) == self.acc_slot
            ):
                loop_slot = self.acc_slot
            self.mark(start)
            self.acc_slot = loop_slot
            self.jump_if_false(args[0], env, done)
            self.sequence(args[1:], env)
            if result_needed:
                self.emit(Opcode.ST_SP, 0)
            self.target(Opcode.JMP, start)
            self.mark(done)
            if result_needed:
                self.pop()
        elif op == "let":
            if not args or not isinstance(args[0], list):
                raise ValueError("let expects a binding list")
            local = env.copy()
            register = acc_binding(expr)
            if register:
                name, initializer = register
                self.expression(initializer, env)
                local[name] = ACC_BINDING
                self.expression(args[1], local, result_needed)
                return
            seen = set()
            for binding in args[0]:
                if not isinstance(binding, list) or len(binding) != 2:
                    raise ValueError("expected (name initializer)")
                name = name_of(binding[0])
                if name in seen:
                    raise ValueError(f"duplicate binding: {name}")
                seen.add(name)
                self.expression(binding[1], env)
                self.push()
                local[name] = self.depth
            self.sequence(args[1:], local, result_needed)
            if result_needed:
                self.discard(len(seen))
            else:
                for _ in seen:
                    self.pop()
        elif op == "buffer":
            arity(expr, 1)
            if not isinstance(args[0], int):
                raise ValueError("buffer expects a constant byte count")
            self.emit(Opcode.LOAD_IMM, self.allocate(args[0]))
        elif op in ("byte-at", "word-at", "write-byte", "lognot"):
            arity(expr, 1)
            self.expression(args[0], env)
            if op == "write-byte":
                self.emit(Opcode.STORE_ADDR, OUTPUT_ADDR)
            else:
                self.emit({"byte-at": Opcode.LDB_ACC, "word-at": Opcode.LOAD_ACC, "lognot": Opcode.NOT}[op])
        elif op in ("set-byte", "set-word"):
            arity(expr, 2)
            self.expression(args[0], env)
            self.push()
            self.expression(args[1], env)
            self.push()
            self.emit(Opcode.LD_SP, WORD_BYTES)
            self.emit(Opcode.STORE_ADDR, self.temp)
            self.pop()
            self.emit(Opcode.STB_IND if op == "set-byte" else Opcode.STORE_IND, self.temp)
            self.discard(1)
        elif op in ("read-byte", "enable-input", "disable-input", "halt"):
            arity(expr, 0)
            if op == "read-byte":
                self.emit(Opcode.LOAD_ADDR, INPUT_ADDR)
            elif op == "enable-input":
                if self.handler is None:
                    raise ValueError("enable-input requires an on-input handler")
                self.emit(Opcode.LOAD_IMM, 0)
                self.emit(Opcode.EI)
            elif op == "disable-input":
                self.emit(Opcode.DI)
                self.emit(Opcode.LOAD_IMM, 0)
            else:
                self.emit(Opcode.HALT)
        elif op in self.functions:
            params, body = self.functions[op]
            arity(expr, len(params))
            for arg in args:
                self.expression(arg, env)
                self.push()
            self.target(Opcode.CALL, op)
            if len(params) == 1 and body[-1] == params[0]:
                self.pop()
            else:
                self.discard(len(params))
        else:
            raise ValueError(f"unknown function or misplaced declaration: {op}")

    def string_address(self, literal):
        raw = literal.value.encode("utf-8")
        if b"\0" in raw:
            raise ValueError("embedded null in C string")
        address = self.allocate(len(raw) + 1)
        self.data[address : address + len(raw)] = raw
        return address

    def compile(self, tree, padding=None):
        forms = tree[1:] if isinstance(tree, list) and tree[:1] == ["progn"] else [tree]
        main_forms = []
        for form in forms:
            head = form[0] if isinstance(form, list) and form else None
            if head == "defun":
                if len(form) < 4 or not isinstance(form[2], list):
                    raise ValueError("expected (defun name (parameters) body...)")
                name = name_of(form[1])
                params = [name_of(p) for p in form[2]]
                if name in self.functions or len(set(params)) != len(params):
                    raise ValueError(f"duplicate function or parameter in {name}")
                self.functions[name] = params, form[3:]
            elif head == "defvar":
                arity(form, 2)
                name = name_of(form[1])
                if name in self.globals:
                    raise ValueError(f"duplicate global: {name}")
                self.globals[name] = self.allocate(WORD_BYTES)
                main_forms.append(["setq", name, form[2]])
            elif head == "on-input":
                if self.handler is not None or len(form) < 2:
                    raise ValueError("expected one nonempty on-input handler")
                self.handler = form[1:]
            else:
                main_forms.append(form)

        if self.handler is not None:
            self.target(Opcode.JMP, ".main")
            if padding is not None:
                padding[len(self.code)] = VECTOR
            self.code.extend(bytes(VECTOR - len(self.code)))
            self.mark(".on_input")
            self.emit(Opcode.LOAD_ADDR, self.temp)
            self.push()
            self.sequence(self.handler, {})
            self.pop()
            self.emit(Opcode.STORE_ADDR, self.temp)
            self.emit(Opcode.IRET)
        self.mark(".main")
        self.sequence(main_forms, {})
        self.emit(Opcode.HALT)
        for name, (params, body) in self.functions.items():
            self.mark(name)
            env = {param: i - len(params) for i, param in enumerate(params)}
            self.sequence(body, env)
            self.emit(Opcode.RET)
        for pos, label in self.fixups:
            self.code[pos : pos + WORD_BYTES] = self.labels[label].to_bytes(WORD_BYTES, "big")
        return encode_image(self.code, self.data)


def translate(source, *, padding=None, symbols=None):
    tree = parse(source)
    forms = tree[1:] if isinstance(tree, list) and tree[:1] == ["progn"] else [tree]
    library = parse(Path(__file__).with_name("runtime.lisp").read_text(encoding="utf-8-sig"))
    helpers = {definition[1]: definition for definition in library[1:]}
    for form in forms:
        if isinstance(form, list) and form[:1] == ["defun"] and len(form) >= 2 and isinstance(form[1], str):
            helpers.pop(form[1], None)
    needed = set()

    def find_calls(expr):
        if not isinstance(expr, list) or not expr:
            return
        head = expr[0]
        if isinstance(head, str) and head in helpers and head not in needed:
            needed.add(head)
            find_calls(helpers[head][3:])
        for item in expr:
            find_calls(item)

    for form in forms:
        find_calls(form)
    compiler = Compiler()
    image = compiler.compile(["progn", *(helpers[n] for n in helpers if n in needed), *forms], padding)
    if symbols is not None:
        for name, addr in compiler.labels.items():
            symbols.setdefault(addr, []).append(name)
    return image


def same_path(a, b):
    return a.resolve() == b.resolve() or (a.exists() and b.exists() and a.samefile(b))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--listing", type=Path, help="write decoded instructions and initial data")
    args = parser.parse_args()
    if same_path(args.source, args.output):
        parser.error("output must differ from the source file")
    if args.listing and (same_path(args.listing, args.output) or same_path(args.listing, args.source)):
        parser.error("--listing must have its own output path")
    try:
        padding = dict[int, int]()
        symbols = dict[int, list[str]]()
        image = translate(args.source.read_text(encoding="utf-8-sig"), padding=padding, symbols=symbols)
        args.output.write_bytes(image)
        if args.listing:
            args.listing.write_text(image_listing(image, padding, symbols), encoding="utf-8")
    except ValueError as error:
        parser.exit(1, f"{args.source}: {error}\n")


if __name__ == "__main__":
    main()
