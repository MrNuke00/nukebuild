"""Build configuration for the hello example: a single-source executable."""

from nukebuild import Project

project = Project("hello")

project.executable(
    "hello",
    sources=["*.cpp"],
    cpp_standard="17",
)
