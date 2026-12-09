"""Build configuration for the static-library example.

A static library linked into an executable — shows target-to-target
dependencies and multiple targets in one project.
"""

from nukebuild import Project

project = Project("libdemo", version="1.0.0")

project.static_library(
    "mathx",
    sources=["lib/**/*.cpp"],
    include_dirs=["include"],
)

project.executable(
    "demo",
    sources=["app/*.cpp"],
    include_dirs=["include"],
    depends=["mathx"],
    cpp_standard="17",
)

project.set_default_target("demo")
