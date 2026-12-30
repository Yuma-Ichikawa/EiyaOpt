"""Entry point of the bundled command line, also used for solver processes and MCP."""

from multiprocessing import freeze_support

from eiyaopt.cli import main

if __name__ == "__main__":
    freeze_support()
    raise SystemExit(main())
