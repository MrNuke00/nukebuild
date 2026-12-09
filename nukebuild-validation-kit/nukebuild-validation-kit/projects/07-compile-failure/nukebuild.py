from nukebuild import Project
project = Project("validation_expected_failure")
project.executable("broken", sources=["broken.cpp"])
