"""How to install an optional part. EiyaOpt is not on PyPI, so the address belongs to the command."""

SOURCE = "git+https://github.com/Yuma-Ichikawa/EiyaOpt"


def install(extra: str) -> str:
    return f'pip install "eiyaopt[{extra}] @ {SOURCE}"'
