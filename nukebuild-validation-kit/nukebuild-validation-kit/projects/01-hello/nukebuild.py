from nukebuild import Project
project = Project("validation_hello", cpp_standard="17")
project.executable("hello", sources=["src/main.cpp"])
