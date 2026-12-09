from pathlib import Path
import sys
from nukebuild import Project
project = Project("validation_test_runner")
py = sys.executable
scripts = Path(__file__).parent / "scripts"
project.test("setup", command=[py, str(scripts / "setup.py")], fixtures_setup=["workspace"])
project.test("unit_alpha", command=[py, str(scripts / "unit_alpha.py")], labels=["unit", "fast"], fixtures_required=["workspace"])
project.test("unit_beta", command=[py, str(scripts / "unit_beta.py")], labels=["unit"], fixtures_required=["workspace"])
project.test("cleanup", command=[py, str(scripts / "cleanup.py")], fixtures_cleanup=["workspace"])
project.discover_tests(command=[py, "{test}"], pattern="discovered/*.py", labels=["discovered"], timeout=30)
