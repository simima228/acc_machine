import argparse
import json
import sys
from pathlib import Path

from loader import load_image
import logging


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("image", help="путь к бинарному образу программы")
    parser.add_argument("--input", type=Path, help="расписание ввода в json")
    parser.add_argument("--trace", type=Path, help="файл журнала по тактам")
    parser.add_argument("--no-cache", action="store_true")
    args = parser.parse_args()

    schedule = []
    if args.input is not None:
        schedule = json.loads(args.input.read_text(encoding="utf-8"))

    if args.trace is not None:
        logging.basicConfig(
            filename=args.trace,
            filemode="w",
            encoding="utf-8",
            level=logging.DEBUG,
            format="%(message)s",
        )

    machine = load_image(args.image, input_schedule=schedule)
    machine.cache_enabled = not args.no_cache
    machine.run()
    sys.stdout.buffer.write(machine.output)


if __name__ == "__main__":
    main()
