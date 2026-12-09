from nukebuild import Project
project = Project("validation_libraries", cpp_standard="17")
project.static_library("math_static", sources=["static/*.cpp"], include_dirs=["include"])
project.shared_library("text_shared", sources=["shared/*.cpp"], include_dirs=["include"], defines=["TEXT_SHARED_BUILD"])
project.executable("library_app", sources=["app/main.cpp"], include_dirs=["include"], depends=["math_static", "text_shared"])
project.set_default_target("library_app")
