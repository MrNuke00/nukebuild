"""Generate factual project documentation from the validated project model."""
from __future__ import annotations

from pathlib import Path
from typing import List

from nukebuild.model.project import ProjectModel


def _relative(path: Path, root: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except (ValueError, OSError):
        return path.as_posix()


def render_project_markdown(model: ProjectModel) -> str:
    """Return Markdown containing only values represented by ProjectModel."""
    lines: List[str] = [
        f"# {model.name}", "", "## Project overview", "",
        f"- **Version:** `{model.version}`",
        f"- **Configuration:** `{model.root / 'build.py'}`",
        f"- **Build directory:** `{model.build_dir}`",
        f"- **Default profile:** `{model.default_profile}`",
        f"- **Default target:** `{model.default_target or 'Not explicitly set'}`",
        f"- **Declared toolchain:** `{model.toolchain or 'Platform default'}`", "",
        "## Build profiles", "",
    ]
    for profile in model.profiles.values():
        lines += [f"### {profile.name}", "",
                  f"- Optimization: `{profile.optimization or 'unspecified'}`",
                  f"- Debug information: `{profile.debug_info}`",
                  f"- Debug runtime: `{profile.debug_runtime}`",
                  f"- Defines: `{', '.join(profile.defines) or 'None'}`",
                  f"- Compile options: `{', '.join(profile.compile_options) or 'None'}`",
                  f"- Link options: `{', '.join(profile.link_options) or 'None'}`", ""]
    lines += ["## Targets", ""]
    if not model.targets:
        lines += ["No targets are declared.", ""]
    for target in model.targets.values():
        lines += [f"### {target.name}", "",
                  f"- **Kind:** `{target.kind.value}`",
                  f"- **C++ standard:** `{target.cpp_standard or 'Not specified'}`",
                  f"- **Dependencies:** {', '.join(f'`{x}`' for x in target.dependencies) or 'None'}",
                  "", "#### Source files", ""]
        lines += [f"- `{_relative(p, model.root)}`" for p in target.sources] or ["- None"]
        lines += ["", "#### Include directories", ""]
        lines += [f"- `{_relative(p, model.root)}`" for p in target.include_dirs] or ["- None"]
        lines += ["", "#### Target options", "",
                  f"- Defines: `{', '.join(target.defines) or 'None'}`",
                  f"- Compile options: `{', '.join(target.compile_options) or 'None'}`",
                  f"- Link options: `{', '.join(target.link_options) or 'None'}`", ""]
        if target.profile_overrides:
            lines += ["#### Profile overrides", ""]
            for name, override in target.profile_overrides.items():
                lines += [f"- **{name}:** defines `{', '.join(override.defines) or 'None'}`; "
                          f"compile `{', '.join(override.compile_options) or 'None'}`; "
                          f"link `{', '.join(override.link_options) or 'None'}`"]
            lines.append("")
    lines += ["## Registered tests", ""]
    if not model.tests:
        lines += ["No tests are registered in this project.", ""]
    else:
        for test in model.tests.values():
            lines += [f"### {test.name}", "", f"- Command: `{' '.join(test.command)}`",
                      f"- Working directory: `{_relative(test.working_directory, model.root)}`",
                      f"- Labels: `{', '.join(test.labels) or 'None'}`",
                      f"- Timeout: `{test.timeout if test.timeout is not None else 'Not set'}`", ""]
    lines += ["## Useful commands", "", "```powershell",
              "nukebuild targets", "nukebuild configure", "nukebuild build",
              "nukebuild test", "nukebuild run", "nukebuild docs open", "```", "",
              "> Generated from the validated project configuration. Edit `build.py` "
              "> and run `nukebuild docs build` to refresh this page.", ""]
    return "\n".join(lines)
