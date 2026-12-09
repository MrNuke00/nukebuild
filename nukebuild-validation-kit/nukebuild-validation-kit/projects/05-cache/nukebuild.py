from nukebuild import Project
project = Project("validation_cache")
project.cache_variable("TEST_LABEL", default="initial", type="STRING", help="External validation string")
project.cache_variable("TEST_ROOT", default="", type="PATH", help="External validation path")
project.cache_variable("TEST_ENABLED", default=False, type="BOOL", help="External validation boolean")
project.executable("cache_probe", sources=["main.cpp"])
