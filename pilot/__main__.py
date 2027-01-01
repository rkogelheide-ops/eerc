"""python -m pilot <command>: the steps of the pilot (#405)."""

import argparse
import logging

from pilot import draw, review, run, score

COMMANDS = {"draw": draw, "run": run, "review": review, "score": score}


def main(argv: list[str] | None = None) -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    parser = argparse.ArgumentParser(prog="python -m pilot")
    commands = parser.add_subparsers(dest="command", required=True)
    for name, module in COMMANDS.items():
        command = commands.add_parser(name, help=module.__doc__)
        module.arguments(command)
        command.set_defaults(func=module.run_command)
    args = parser.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
