import argparse
import unittest
from collections import deque
from pathlib import Path
from tempfile import TemporaryDirectory

import yaml

from cu import State
from loader import image_listing, load_image
from memory import INPUT_ADDR, OUTPUT_ADDR
from translator import translate

ROOT = Path(__file__).parent
GOLDEN = ROOT / "golden"
TRACE_WINDOW = 10
CACHE_SAMPLES = 2
CASES = {
    "hello": ([], "Hello, world!\n"),
    "factorial": ([], "120"),
    "add64": ([], "1 0"),
    "interrupt_overrun": (
        [*enumerate(b"ABCDEFGHIJKLMNOPQ", start=1), (100, 90), (500, 10)],
        "ABCDEFGHIJKLMNOPZ",
    ),
    "cat": ([(4, 65), (85, 66), (230, 0)], "AB"),
    "hello_user_name": ([(2, 65), (10, 100), (19, 97), (40, 10)], "What is your name?\nHello, Ada!\n"),
    "sort": ([(1, 99), (3, 97), (8, 98), (26, 0)], "abc\0"),
    "linear_filter": ([(1, 3), (2, 1), (3, 2), (4, 3)], "3 8 14"),
    "collatz_length": ([(10, 54), (32, 10)], "8"),
    "infix_to_rpn": ([(1, 40), (2, 49), (3, 43), (4, 50), (5, 41), (6, 42), (7, 51), (8, 10)], "1 2 + 3 *"),
}


def snapshot(name, cache_enabled=True):
    schedule, expected = CASES[name]
    source = (ROOT / "examples" / f"{name}.lisp").read_text(encoding="utf-8-sig")
    padding = dict[int, int]()
    symbols = dict[int, list[str]]()
    image = translate(source, padding=padding, symbols=symbols)
    with TemporaryDirectory() as directory:
        path = Path(directory) / "program.bin"
        path.write_bytes(image)
        machine = load_image(path, schedule)
        machine.cache_enabled = cache_enabled

    selected = {}
    tail = deque[tuple[int, str]](maxlen=TRACE_WINDOW)
    instructions = 0
    while machine.state is not State.HALTED:
        if machine.ticks >= 250000:
            raise RuntimeError(f"{name} did not halt at IP={machine.ip:#x}")
        state = machine.state
        events = tick_events(machine, schedule)
        if state is State.FETCH and machine.state is State.EXEC:
            instructions += 1
        line = trace_line(machine, state, events)
        if machine.ticks <= TRACE_WINDOW or events:
            selected[machine.ticks] = line
        tail.append((machine.ticks, line))
    selected.update(tail)
    output = bytes(machine.output).decode("ascii")
    if output != expected:
        raise ValueError(f"{name}: expected {expected!r}, got {output!r}")
    expected_overruns = 1 if name == "interrupt_overrun" else 0
    if machine.overruns != expected_overruns:
        raise ValueError(f"{name}: expected {expected_overruns} overruns, got {machine.overruns}")
    return {
        "source": LiteralBlock(source),
        "input": [list(pair) for pair in schedule],
        "output": output,
        "listing": LiteralBlock(image_listing(image, padding, symbols)),
        "cache_enabled": cache_enabled,
        "ticks": machine.ticks,
        "instructions": instructions,
        "cache_hits": machine.cache_hits,
        "cache_misses": machine.cache_misses,
        **({"overruns": machine.overruns} if machine.overruns else {}),
        "trace_snippet": [selected[tick] for tick in sorted(selected)],
    }


def tick_events(machine, schedule):
    received = len(schedule) - len(machine.input_schedule)
    irq = machine.cu.in_interrupt
    output_len = len(machine.output)
    hits, misses = machine.cache_hits, machine.cache_misses
    overruns = machine.overruns
    machine.tick()

    events = []
    end = len(schedule) - len(machine.input_schedule)
    for _, byte in schedule[received:end]:
        events.append(f"INPUT={byte:#04x}")
    if machine.overruns > overruns:
        events.append(f"OVERRUN={machine.overruns}")
    if irq != machine.cu.in_interrupt:
        events.append("IRQ_ENTER" if machine.cu.in_interrupt else "IRQ_EXIT")
    if machine.cu.mem_read and machine.cu.dr_load and machine.ar == INPUT_ADDR:
        events.append(f"READ[{INPUT_ADDR:#x}]={machine.dr:#04x}")
    if len(machine.output) > output_len:
        events.append(f"WRITE[{OUTPUT_ADDR:#x}]={machine.output[-1]:#04x}")
    if hits < machine.cache_hits <= CACHE_SAMPLES:
        events.append(f"CACHE_HIT[{machine.ar:#06x}]")
    if misses < machine.cache_misses <= CACHE_SAMPLES:
        events.append(f"CACHE_MISS[{machine.ar:#06x}]")
    return events


def trace_line(machine, previous, events):
    suffix = "  " + " ".join(events) if events else ""
    return (
        f"{machine.ticks:6}  {previous.name}->{machine.state.name}  "
        f"IP={machine.ip:#06x} ACC={machine.acc:#010x} SP={machine.sp:#07x} "
        f"IRQ={int(machine.cu.in_interrupt)} OUT={len(machine.output)}{suffix}"
    )


class LiteralBlock(str):
    pass


class GoldenDumper(yaml.SafeDumper):
    def represent_block(self, value):
        return self.represent_scalar("tag:yaml.org,2002:str", str(value), style="|")

    def represent_str(self, value):
        style = '"' if "\n" in value or "\0" in value else None
        return self.represent_scalar("tag:yaml.org,2002:str", value, style=style)

    def represent_list(self, values):
        pair = len(values) == 2 and all(isinstance(item, int) for item in values)
        return self.represent_sequence("tag:yaml.org,2002:seq", values, flow_style=pair)


GoldenDumper.add_representer(LiteralBlock, GoldenDumper.represent_block)
GoldenDumper.add_representer(str, GoldenDumper.represent_str)
GoldenDumper.add_representer(list, GoldenDumper.represent_list)


def variants(cases, mode=None):
    for name in cases:
        if mode != "off":
            yield name, True
        if mode in ("off", "both") or (mode is None and name == "linear_filter"):
            yield name, False


def snapshot_path(name, enabled):
    directory = GOLDEN / "cache" if enabled else GOLDEN / "no_cache"
    return directory / f"{name}.yml"


def write_snapshot(name, enabled):
    path = snapshot_path(name, enabled)
    data = snapshot(name, enabled)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as stream:
        yaml.dump(data, stream, Dumper=GoldenDumper, allow_unicode=True, sort_keys=False, width=160)
    print(f"{path.relative_to(ROOT)}: {data['ticks']} ticks")


class GoldenTests(unittest.TestCase):
    selected = tuple(variants(CASES))

    def test_examples(self):
        for name, enabled in self.selected:
            with self.subTest(name=name, cache_enabled=enabled):
                path = snapshot_path(name, enabled)
                expected = yaml.safe_load(path.read_text(encoding="utf-8"))
                self.assertEqual(snapshot(name, enabled), expected)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--case", choices=CASES, action="append", help="repeat to select several examples")
    parser.add_argument(
        "--cache", choices=("on", "off", "both"), help="apply the selected cache mode to every requested example"
    )
    parser.add_argument("--update", action="store_true")
    args, remaining = parser.parse_known_args()
    GoldenTests.selected = tuple(variants(args.case or CASES, args.cache))
    if args.update:
        if remaining:
            parser.error("unexpected arguments: " + " ".join(remaining))
        for name, enabled in GoldenTests.selected:
            write_snapshot(name, enabled)
    else:
        unittest.main(argv=[__file__, *remaining])
