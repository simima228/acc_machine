import argparse
import json
import sys
from pathlib import Path

from loader import load_image
import logging


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("image", help="path to binary")
    parser.add_argument("--input", type=Path, help="path to json schedule")
    parser.add_argument("--trace", type=Path, help="path to log")
    parser.add_argument("--no-cache", action="store_true", help="disable cache")
    args = parser.parse_args()

    schedule = []
    if args.input is not None:
        try:
            schedule = json.loads(args.input.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError) as error:
            parser.error(str(error))

    if args.trace is not None:
        logging.basicConfig(
            filename=args.trace,
            filemode="w",
            encoding="utf-8",
            level=logging.DEBUG,
            format="%(message)s",
        )

    try:
        machine = load_image(args.image, input_schedule=schedule)
        machine.cache_enabled = not args.no_cache
        machine.run()
        sys.stdout.buffer.write(machine.output)
    except (OSError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
