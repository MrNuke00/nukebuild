from nukebuild import Project
project = Project("validation_toolchain_probe")
project.executable("probe", sources=["main.cpp"])
