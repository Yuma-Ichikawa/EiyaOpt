"""Build the optional native kernel on platforms with a suitable C++ compiler."""

import os
import shlex
import shutil
import sys
import sysconfig

from setuptools import Extension, setup

extensions = []
if sys.platform != "win32":
    # Some prebuilt Pythons record clang++ even on g++-only machines.
    # Retain explicit compiler choices and prefer the interpreter's toolchain.
    default = shlex.split(sysconfig.get_config_var("CXX") or "c++")[0]
    if "CXX" not in os.environ and not shutil.which(default) and shutil.which("c++"):
        os.environ["CXX"] = "c++"
    extensions.append(
        Extension(
            "eiyaopt._knapsack",
            sources=["native/knapsack.cpp"],
            language="c++",
            extra_compile_args=["-std=c++17", "-O3"],
            optional=True,
        )
    )

setup(ext_modules=extensions)
