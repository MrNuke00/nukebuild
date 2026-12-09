"""Build configuration for the multi-source example.

A multi-file executable with a custom include directory and a preprocessor
definition — shows glob sources, includes and defines.
"""

from nukebuild import Project

project = Project("multi-source", version="1.0.0")

project.executable(
    "greeter",
    sources=["src/*.cpp"],
    include_dirs=["include"],
    defines=['GREETING="from NukeBuild"'],
    cpp_standard="17",
)
