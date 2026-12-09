from nukebuild import Project
project = Project("validation_multi", cpp_standard="17")
project.executable("multi", sources=["src/*.cpp"], include_dirs=["include"], defines=["VALIDATION_BUILD=1"])
