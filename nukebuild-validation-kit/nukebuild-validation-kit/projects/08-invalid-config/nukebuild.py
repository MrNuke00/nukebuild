from nukebuild import Project
project = Project("validation_invalid")
project.executable("missing_source", sources=["does_not_exist.cpp"])
