"""Entry point of the packaged window application. Arguments fall through to the CLI."""

import sys
from multiprocessing import freeze_support
from pathlib import Path

if __name__ == "__main__":
    freeze_support()
    arguments = [a for a in sys.argv[1:] if not a.startswith("-psn")]
    if arguments[:1] == ["--self-test"]:
        from eiyaopt.desktop import main

        raise SystemExit(main(probe=arguments[1]))
    if not arguments or (len(arguments) == 1 and Path(arguments[0]).is_file()):
        from eiyaopt.desktop import main

        raise SystemExit(main(arguments[0] if arguments else None))
    from eiyaopt.cli import main

    raise SystemExit(main(arguments))
