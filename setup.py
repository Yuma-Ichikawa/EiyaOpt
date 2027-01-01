"""Build the native kernels. Without a C++ compiler the package still installs and works.

The kernels use only the stable ABI, so one wheel per platform serves Python 3.11 and later.
Set EIYAOPT_REQUIRE_NATIVE=1 to fail instead of falling back, as the release build does.
"""

import os
import shlex
import shutil
import sys
import sysconfig
from glob import glob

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


# Free-threaded Python has no stable ABI yet.
stable = not sysconfig.get_config_var("Py_GIL_DISABLED")
macros = [("Py_LIMITED_API", "0x030B0000")] if stable else []


def extension(name, source, arguments):
    return Extension(
        f"eiyaopt.{name}",
        sources=[f"native/{source}"],
        depends=sorted(glob("native/*.hpp") + glob("native/core/*.hpp")),
        language="c++",
        extra_compile_args=arguments,
        define_macros=macros,
        py_limited_api=stable,
        optional=os.getenv("EIYAOPT_REQUIRE_NATIVE") != "1",
    )


setup(
    ext_modules=[
        extension("_knapsack", "knapsack.cpp", flags),
        extension("_search", "search.cpp", search),
        extension("_graph", "graph.cpp", flags),
        extension("_core", "core.cpp", flags),
        extension("_spatial", "spatial.cpp", flags),
        extension("_selection", "selection.cpp", flags),
        extension("_spins", "spins.cpp", flags),
        extension("_tour", "tour.cpp", flags),
        extension("_routes", "routes.cpp", flags),
    ],
    options={"bdist_wheel": {"py_limited_api": "cp311"}} if stable else {},
)
