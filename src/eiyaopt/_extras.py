"""How to install an optional part."""


def install(extra: str) -> str:
    return f'pip install "eiyaopt[{extra}]"'
