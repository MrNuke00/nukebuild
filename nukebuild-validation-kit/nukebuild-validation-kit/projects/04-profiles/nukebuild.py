from nukebuild import Project
project = Project("validation_profiles", cpp_standard="17")
project.profile("release", optimization="speed", defines=["NDEBUG"])
project.executable("profiles", sources=["main.cpp"])
