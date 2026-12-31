"""Commands of the catalogue build: python -m rebuild <command> (uses CATALOGUE_DATABASE_URL).

Each module that adds a command decorates its run function with @command("name"); an
optional .arguments(parser) attribute adds its options.
"""

import argparse
import importlib
import logging

COMMANDS: dict[str, tuple] = {}   # name -> (add_arguments, run)
MODULES = ("rebuild.samples", "rebuild.stage_a", "rebuild.build", "rebuild.compare_exports", "rebuild.keys_report",
           "rebuild.lab.export", "rebuild.lab.persons", "rebuild.lab.discs", "rebuild.lab.works")  # modules that register commands


def command(name: str):
    def register(run):
        COMMANDS[name] = (getattr(run, "arguments", lambda parser: None), run)
        return run
    return register


def parser() -> argparse.ArgumentParser:
    for module in MODULES:
        importlib.import_module(module)
    p = argparse.ArgumentParser(prog="python -m rebuild")
    sub = p.add_subparsers(dest="command", required=True)
    for name, (add_arguments, run) in sorted(COMMANDS.items()):
        cmd = sub.add_parser(name)
        add_arguments(cmd)
        cmd.set_defaults(func=run)
    return p


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    args = parser().parse_args(argv)
    args.func(args)
    return 0
