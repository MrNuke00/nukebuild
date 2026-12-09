from pathlib import Path
import sys
from nukebuild import Project
project = Project("validation_test_failure")
scripts = Path(__file__).parent / "scripts"
py = sys.executable
project.test("setup", command=[py, str(scripts / "setup.py")], fixtures_setup=["failure_fixture"])
project.test("intentional_failure", command=[py, str(scripts / "fail.py")], fixtures_required=["failure_fixture"])
project.test("cleanup", command=[py, str(scripts / "cleanup.py")], fixtures_cleanup=["failure_fixture"])
