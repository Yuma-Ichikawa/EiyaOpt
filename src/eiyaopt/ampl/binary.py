"""The binary form of nl files, unpacked into the text form."""

from __future__ import annotations

import struct

LISTS = (11, 12, 54)  # operators with any number of arguments
PAIRS = (0, 1, 2, 3, 5, 48, 76, 78)  # operators with two
_NUMBERS = {"n": "d", "s": "h", "l": "i"}


class _Unpacker:
    def __init__(self, data: bytes):
        self.data, self.at = data, 0
        for _ in range(10):  # the first ten lines are text already
            self.at = data.index(b"\n", self.at) + 1
        self.header = data[: self.at].decode("utf8", "replace")
        rows = [line.split("#")[0].split() for line in self.header.split("\n")]
        self.columns, self.rows = int(rows[1][0]), int(rows[1][1])
        self.order = ">" if rows[5][2:3] == ["2"] else "<"
        self.lines: list[str] = []

    def take(self, form: str) -> tuple:
        size = struct.calcsize(self.order + form)
        if self.at + size > len(self.data):
            raise ValueError("The nl file ends too early")
        values = struct.unpack_from(self.order + form, self.data, self.at)
        self.at += size
        return values

    def letter(self) -> str:
        return self.take("c")[0].decode("latin1")

    def write(self, *items):
        self.lines.append(" ".join(map(str, items)))

    def expression(self):
        left = 1
        while left:
            left -= 1
            k = self.letter()
            if k == "o":
                (code,) = self.take("i")
                self.write(f"o{code}")
                if code in LISTS:
                    (count,) = self.take("i")
                    self.write(count)
                    left += count
                else:
                    left += 2 if code in PAIRS else 1
            elif k in _NUMBERS:
                self.write(f"n{self.take(_NUMBERS[k])[0]!r}")
            elif k == "v":
                self.write(f"v{self.take('i')[0]}")
            else:
                raise ValueError(f"The nl file uses “{k}”, which is not supported")

    def pairs(self, count: int):
        for _ in range(count):
            j, c = self.take("id")
            self.write(j, repr(c))

    def limits(self, count: int):
        for _ in range(count):
            k = self.letter()
            form = {"0": "dd", "3": "", "5": "ii"}.get(k, "d")
            self.write(k, *map(repr, self.take(form) if form else ()))

    def segment(self):
        k = self.letter()
        if k in "CLOV":
            numbers = self.take({"C": "i", "L": "i", "O": "ii", "V": "iii"}[k])
            self.write(k + " ".join(map(str, numbers)))
            if k == "V":
                self.pairs(numbers[1])
            self.expression()
        elif k in "JG":
            i, count = self.take("ii")
            self.write(f"{k}{i}", count)
            self.pairs(count)
        elif k in "rb":
            self.write(k)
            self.limits(self.rows if k == "r" else self.columns)
        elif k in "xdkK":  # starting points and column lengths
            (count,) = self.take("i")
            self.take(("id" if k in "xd" else "i") * count) if count else None
        elif k == "S":
            which, count, length = self.take("iii")
            self.at += length
            self.take(("id" if which & 4 else "ii") * count) if count else None
        else:
            raise ValueError(f"The nl file uses the segment “{k}”, which is not supported")

    def text(self) -> str:
        while self.at < len(self.data):
            self.segment()
        return "g" + self.header[1:] + "\n".join(self.lines) + "\n"


def unpack(data: bytes) -> str:
    return _Unpacker(data).text()
