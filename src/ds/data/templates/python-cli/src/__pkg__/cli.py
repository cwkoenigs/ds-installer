"""A small command with no third-party runtime packages."""

from argparse import ArgumentParser
from importlib.metadata import version


def main(args=None):
    parser = ArgumentParser(prog="{{name}}")
    parser.add_argument("--version", action="version", version=version(parser.prog))
    commands = parser.add_subparsers(dest="command", required=True)
    hello = commands.add_parser("hello", help="Print a greeting.")
    hello.add_argument("--name", default="world")
    parsed = parser.parse_args(args)
    print(f"Hello, {parsed.name}.")


if __name__ == "__main__":
    main()
