"""Tests for CTest-style project test registration and execution."""
from __future__ import annotations
import sys
from pathlib import Path

from nukebuild import Project
from nukebuild.cli.main import main
from nukebuild.configuration import load_config
from tests.conftest import write_project


def test_project_test_registration_resolves_working_directory(tmp_path: Path):
    project = Project("testmodel")
    project.executable("checks", sources=["main.cpp"])
    project.test("unit", command="checks", args=["--fast"], working_directory="tests", timeout=5)
    # Build through the same model path used by the loader.
    (tmp_path / "main.cpp").write_text("int main() { return 0; }\n")
    config = tmp_path / "build.py"
    config.write_text('from nukebuild import Project\nproject = Project("testmodel")\nproject.executable("checks", sources=["main.cpp"])\nproject.test("unit", command="checks", args=["--fast"], working_directory="tests", timeout=5)\n')
    model = load_config(config)
    registered = model.tests["unit"]
    assert registered.command == ("checks", "--fast")
    assert registered.working_directory == (tmp_path / "tests").resolve()
    assert registered.timeout == 5


def test_test_list_and_successful_external_command(tmp_path: Path, monkeypatch, capsys):
    script = tmp_path / "check.py"
    script.write_text("print('test-output')\n")
    config = write_project(
        tmp_path / "project",
        f'''from nukebuild import Project\nimport sys\nproject = Project("testrun")\nproject.executable("app", sources=["main.cpp"])\nproject.test("smoke", command=[sys.executable, r"{script}"])\n''',
        {"main.cpp": "int main() { return 0; }"},
    )
    monkeypatch.chdir(config.parent)
    assert main(["test", "--list"]) == 0
    assert "smoke" in capsys.readouterr().out
    assert main(["test", "smoke"]) == 0
    output = capsys.readouterr().out
    assert "smoke passed" in output


def test_test_failure_returns_nonzero_and_shows_output(tmp_path: Path, monkeypatch, capsys):
    config = write_project(
        tmp_path / "project",
        f'''from nukebuild import Project\nimport sys\nproject = Project("testfail")\nproject.executable("app", sources=["main.cpp"])\nproject.test("broken", command=[sys.executable, "-c", "print('failure-detail'); raise SystemExit(7)"])\n''',
        {"main.cpp": "int main() { return 0; }"},
    )
    monkeypatch.chdir(config.parent)
    assert main(["test"]) == 1
    captured = capsys.readouterr()
    assert "failed (exit code 7)" in captured.err
    assert "failure-detail" in captured.out


def test_unknown_test_is_reported(tmp_path: Path, monkeypatch, capsys):
    config = write_project(
        tmp_path / "project",
        'from nukebuild import Project\nproject = Project("testunknown")\nproject.executable("app", sources=["main.cpp"])\n',
        {"main.cpp": "int main() { return 0; }"},
    )
    monkeypatch.chdir(config.parent)
    assert main(["test", "missing"]) == 1
    assert "unknown test" in capsys.readouterr().err


def test_regex_label_filter_and_junit_report(tmp_path: Path, monkeypatch, capsys):
    config = write_project(
        tmp_path / "filters",
        '''from nukebuild import Project
import sys
project = Project("filters")
project.executable("app", sources=["main.cpp"])
project.test("unit_alpha", command=[sys.executable, "-c", "print('alpha')"], labels=["unit", "fast"])
project.test("unit_beta", command=[sys.executable, "-c", "print('beta')"], labels=["unit", "slow"])
project.test("integration", command=[sys.executable, "-c", "print('integration')"], labels=["integration"])
''',
        {"main.cpp": "int main() { return 0; }"},
    )
    monkeypatch.chdir(config.parent)
    report = tmp_path / "reports" / "junit.xml"
    assert main(["test", "-R", "unit_.*", "-LE", "slow", "--junit", str(report)]) == 0
    output = capsys.readouterr().out
    assert "unit_alpha passed" in output
    assert "unit_beta passed" not in output
    assert "integration passed" not in output
    import xml.etree.ElementTree as ET
    suite = ET.parse(report).getroot()
    assert suite.attrib["tests"] == "1"
    assert suite.find("testcase").attrib["name"] == "unit_alpha"


def test_fixture_setup_and_cleanup_are_automatically_included(tmp_path: Path, monkeypatch):
    marker = tmp_path / "fixture.marker"
    prepare_code = f"open({str(marker)!r}, 'w').write('ready')"
    required_code = (
        "from pathlib import Path; "
        f"assert Path({str(marker)!r}).read_text() == 'ready'"
    )
    cleanup_code = f"from pathlib import Path; Path({str(marker)!r}).unlink()"
    config = write_project(
        tmp_path / "fixtures",
        f'''from nukebuild import Project
import sys
project = Project("fixtures")
project.executable("app", sources=["main.cpp"])
project.test("prepare", command=[sys.executable, "-c", {prepare_code!r}], fixtures_setup=["workspace"])
project.test("uses_workspace", command=[sys.executable, "-c", {required_code!r}], fixtures_required=["workspace"], labels=["integration"])
project.test("dispose", command=[sys.executable, "-c", {cleanup_code!r}], fixtures_cleanup=["workspace"])
''',
        {"main.cpp": "int main() { return 0; }"},
    )
    monkeypatch.chdir(config.parent)
    assert main(["test", "uses_workspace"]) == 0
    assert not marker.exists()


def test_discover_tests_expands_matching_files(tmp_path: Path, monkeypatch, capsys):
    test_dir = tmp_path / "discovery" / "cases"
    test_dir.mkdir(parents=True)
    (test_dir / "one.case").write_text("one")
    (test_dir / "two.case").write_text("two")
    config = write_project(
        tmp_path / "discovery",
        '''from nukebuild import Project
import sys
project = Project("discovery")
project.executable("app", sources=["main.cpp"])
project.discover_tests(command=[sys.executable, "-c", "import pathlib,sys; assert pathlib.Path(sys.argv[1]).is_file()", "{test}"], pattern="*.case", working_directory="cases", labels=["discovered"])
''',
        {"main.cpp": "int main() { return 0; }"},
    )
    monkeypatch.chdir(config.parent)
    assert main(["test", "--list"]) == 0
    assert "discovered_one_case" in capsys.readouterr().out
    assert main(["test", "-L", "discovered", "-j", "2"]) == 0
    assert "2 passed" in capsys.readouterr().out


def test_timeout_is_reported_as_failure(tmp_path: Path, monkeypatch, capsys):
    config = write_project(
        tmp_path / "timeout",
        '''from nukebuild import Project
import sys
project = Project("timeout")
project.executable("app", sources=["main.cpp"])
project.test("slow", command=[sys.executable, "-c", "import time; time.sleep(2)"], timeout=0.05)
''',
        {"main.cpp": "int main() { return 0; }"},
    )
    monkeypatch.chdir(config.parent)
    assert main(["test"]) == 1
    assert "Timed out" in capsys.readouterr().out


def test_test_environment_and_working_directory_are_applied(tmp_path: Path, monkeypatch, capsys):
    work = tmp_path / "runtime"
    work.mkdir()
    config = write_project(
        tmp_path / "runtime-project",
        f'''from nukebuild import Project
import sys
project = Project("runtime_env")
project.executable("app", sources=["main.cpp"])
project.test("environment", command=[sys.executable, "-c", "import os,pathlib; assert os.environ['NUKE_TEST_VALUE']=='present'; assert pathlib.Path.cwd().name=='runtime'"], working_directory=r"{work}", environment={{"NUKE_TEST_VALUE": "present"}}, labels=["environment"])
''',
        {"main.cpp": "int main() { return 0; }"},
    )
    monkeypatch.chdir(config.parent)
    assert main(["test", "-L", "environment"]) == 0
    assert "environment passed" in capsys.readouterr().out


def test_external_test_only_project_does_not_require_build_targets(tmp_path: Path, monkeypatch):
    config = write_project(
        tmp_path / "external-only",
        '''from nukebuild import Project
import sys
project = Project("external_only")
project.test("check", command=[sys.executable, "-c", "raise SystemExit(0)"])
''',
        {},
    )
    monkeypatch.chdir(config.parent)
    assert main(["test"]) == 0


def test_exclude_name_regex_filters_tests(tmp_path: Path, monkeypatch, capsys):
    config = write_project(
        tmp_path / "exclude",
        '''from nukebuild import Project
import sys
project = Project("exclude")
project.executable("app", sources=["main.cpp"])
project.test("keep", command=[sys.executable, "-c", "print('keep')"])
project.test("omit_me", command=[sys.executable, "-c", "print('omit')"])
''',
        {"main.cpp": "int main() { return 0; }"},
    )
    monkeypatch.chdir(config.parent)
    assert main(["test", "-E", "omit_.*"]) == 0
    output = capsys.readouterr().out
    assert "keep passed" in output
    assert "omit_me passed" not in output
