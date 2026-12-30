"""Build the optional native kernel on platforms with a suitable C++ compiler."""

import os
import shlex
import shutil
import sys
import sysconfig

from setuptools import Extension, setup

flags = ["-std=c++17", "-O3"]
if sys.platform == "win32":
    flags = ["/std:c++20", "/O2", "/EHsc", "/utf-8"]
else:
    # Some prebuilt Pythons record clang++ even on g++-only machines.
    # Retain explicit compiler choices and prefer the interpreter's toolchain.
    default = shlex.split(sysconfig.get_config_var("CXX") or "c++")[0]
    if "CXX" not in os.environ and not shutil.which(default) and shutil.which("c++"):
        os.environ["CXX"] = "c++"

# The search kernel compares many doubles per step. It never produces a NaN.
search = [
    *flags,
    *([] if sys.platform == "win32" else ["-ffinite-math-only", "-fno-signed-zeros"]),
]


def extension(name, source, arguments):
    return Extension(
        f"eiyaopt.{name}",
        sources=[f"native/{source}"],
        language="c++",
        extra_compile_args=arguments,
        optional=True,
    )


setup(
    ext_modules=[
        extension("_knapsack", "knapsack.cpp", flags),
        extension("_search", "search.cpp", search),
    ]
)
