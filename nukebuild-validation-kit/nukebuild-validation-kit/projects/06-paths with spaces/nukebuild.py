from nukebuild import Project
project = Project("validation_spaces")
project.executable("spaces", sources=["src/main.cpp"])
