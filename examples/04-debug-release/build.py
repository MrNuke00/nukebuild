"""Build configuration for the profiles example.

Debug and Release profiles with a per-target override — shows how profile
intent (optimization, debug info, defines) maps to real flags per toolchain.
"""

from nukebuild import Project

project = Project("profiles", version="1.0.0")

project.profile(
    "release",
    optimization="speed",
    debug_info=False,
    defines=["NDEBUG"],
)

project.executable(
    "showcase",
    sources=["src/*.cpp"],
    cpp_standard="17",
    profiles={"release": {"defines": ["SHOWCASE_FAST=1"]}},
)
