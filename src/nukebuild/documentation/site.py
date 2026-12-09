"""Build and open a dependency-free, offline HTML documentation site."""
from __future__ import annotations

import html
import os
import re
import shutil
import subprocess
import sys
import webbrowser
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

from nukebuild.model.project import ProjectModel
from nukebuild.documentation.project import render_project_markdown

_PACKAGE_ROOT = Path(__file__).resolve().parent
_REFERENCE = _PACKAGE_ROOT / "reference"
_STYLE = """*{box-sizing:border-box}body{margin:0;font:16px/1.65 system-ui,-apple-system,Segoe UI,sans-serif;color:#263238;background:#f5f7fa}header{background:#1b365d;color:white;padding:22px 4vw}header a{color:white;text-decoration:none}header small{opacity:.8}main{display:grid;grid-template-columns:270px minmax(0,900px);gap:38px;max-width:1320px;margin:28px auto;padding:0 24px}nav{position:sticky;top:20px;align-self:start;background:white;border:1px solid #e1e6ed;border-radius:10px;padding:18px;max-height:calc(100vh - 40px);overflow:auto}nav a{display:block;padding:5px 7px;color:#1b365d;text-decoration:none;border-radius:5px;font-size:14px}nav a:hover{background:#edf2f8}article{background:white;border:1px solid #e1e6ed;border-radius:10px;padding:36px;min-width:0}h1,h2,h3{line-height:1.25;color:#1b365d}h1{font-size:2rem}h2{margin-top:2em;border-bottom:1px solid #e5e9ef;padding-bottom:8px}h3{margin-top:1.5em}code{background:#eef1f5;padding:2px 5px;border-radius:4px;font-family:Consolas,monospace}pre{background:#17212f;color:#e8edf5;padding:18px;border-radius:8px;overflow:auto}pre code{background:none;padding:0;color:inherit}table{border-collapse:collapse;width:100%;display:block;overflow:auto}th,td{border:1px solid #dce2e9;padding:8px 11px;text-align:left}th{background:#edf2f8}blockquote{border-left:4px solid #c5a059;margin:18px 0;padding:8px 16px;background:#faf8f2}a{color:#245b94}footer{color:#687586;font-size:13px;margin-top:40px}@media(max-width:760px){main{display:block;margin:14px auto}nav{position:static;max-height:none;margin-bottom:16px}article{padding:22px}}"""
_SCRIPT = """document.getElementById('search').addEventListener('input',e=>{const q=e.target.value.toLowerCase();document.querySelectorAll('nav a').forEach(a=>a.hidden=!a.textContent.toLowerCase().includes(q));});"""


def _inline(text: str) -> str:
    escaped = html.escape(text, quote=False)
    escaped = re.sub(r'`([^`]+)`', r'<code>\1</code>', escaped)
    escaped = re.sub(r'\*\*([^*]+)\*\*', r'<strong>\1</strong>', escaped)
    escaped = re.sub(r'\*([^*]+)\*', r'<em>\1</em>', escaped)
    def local_link(match):
        label, href = match.group(1), match.group(2)
        if href.endswith('.md'):
            href = href[:-3] + '.html'
        return f'<a href="{html.escape(href, quote=True)}">{label}</a>'
    escaped = re.sub(r'\[([^\]]+)\]\(([^)]+)\)', local_link, escaped)
    return escaped


def markdown_to_html(source: str) -> str:
    """Render the Markdown constructs used by NukeBuild's own documentation."""
    lines = source.splitlines()
    out: List[str] = []
    paragraph: List[str] = []
    list_kind: Optional[str] = None
    in_code = False
    code_lines: List[str] = []
    i = 0

    def flush_paragraph() -> None:
        if paragraph:
            out.append("<p>" + " ".join(_inline(x.strip()) for x in paragraph) + "</p>")
            paragraph.clear()

    def close_list() -> None:
        nonlocal list_kind
        if list_kind:
            out.append(f"</{list_kind}>")
            list_kind = None

    while i < len(lines):
        line = lines[i]
        if line.strip().startswith("```"):
            flush_paragraph(); close_list()
            if in_code:
                out.append("<pre><code>" + html.escape("\n".join(code_lines)) + "</code></pre>")
                code_lines = []; in_code = False
            else:
                in_code = True
            i += 1
            continue
        if in_code:
            code_lines.append(line); i += 1; continue
        if (line.strip().startswith("|") and i + 1 < len(lines)
                and re.match(r"^\s*\|?\s*:?-{3,}", lines[i + 1])):
            flush_paragraph(); close_list()
            table_lines = [line]
            i += 1
            while i < len(lines) and lines[i].strip().startswith("|"):
                table_lines.append(lines[i]); i += 1
            parsed = [[cell.strip() for cell in row.strip().strip("|").split("|")] for row in table_lines]
            out.append("<table><thead><tr>" + "".join(f"<th>{_inline(c)}</th>" for c in parsed[0]) + "</tr></thead><tbody>")
            for row in parsed[2:]:
                out.append("<tr>" + "".join(f"<td>{_inline(c)}</td>" for c in row) + "</tr>")
            out.append("</tbody></table>")
            continue
        if not line.strip():
            flush_paragraph(); close_list(); i += 1; continue
        if line.startswith("> "):
            flush_paragraph(); close_list(); out.append("<blockquote>" + _inline(line[2:]) + "</blockquote>"); i += 1; continue
        heading = re.match(r"^(#{1,4})\s+(.+)$", line)
        if heading:
            flush_paragraph(); close_list()
            level = len(heading.group(1)); label = heading.group(2).strip()
            slug = re.sub(r"[^a-z0-9-]+", "-", label.lower()).strip("-")
            out.append(f'<h{level} id="{slug}">{_inline(label)}</h{level}>'); i += 1; continue
        if line.strip() in ("---", "***"):
            flush_paragraph(); close_list(); out.append("<hr>"); i += 1; continue
        item = re.match(r"^\s*[-*+]\s+(.+)$", line)
        numbered = re.match(r"^\s*\d+[.)]\s+(.+)$", line)
        if item or numbered:
            flush_paragraph(); kind = "ul" if item else "ol"
            if list_kind != kind:
                close_list(); out.append(f"<{kind}>"); list_kind = kind
            out.append("<li>" + _inline((item or numbered).group(1)) + "</li>"); i += 1; continue
        close_list(); paragraph.append(line); i += 1
    flush_paragraph(); close_list()
    if in_code:
        out.append("<pre><code>" + html.escape("\n".join(code_lines)) + "</code></pre>")
    return "\n".join(out)


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "page"


def _page(title: str, body: str, nav: Iterable[Tuple[str, str]]) -> str:
    links = "".join(f'<a href="{html.escape(href, quote=True)}">{html.escape(label)}</a>' for label, href in nav)
    return ("<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\">"
            "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">"
            f"<title>{html.escape(title)} — NukeBuild Docs</title><style>{_STYLE}</style></head><body>"
            "<header><a href=\"index.html\"><strong>NukeBuild Documentation</strong></a><br>"
            "<small>Offline developer reference</small></header><main><nav>"
            "<input id=\"search\" type=\"search\" placeholder=\"Filter pages…\" "
            "style=\"width:100%;padding:9px;margin-bottom:12px\">" + links + "</nav>"
            f"<article>{body}<footer>Generated by NukeBuild. This site works offline.</footer></article>"
            f"</main><script>{_SCRIPT}</script></body></html>")


def _output_dir(model: Optional[ProjectModel]) -> Path:
    if model is None:
        return Path.cwd() / "Build" / "nukebuild" / "docs" / "site"
    return model.root / model.build_dir / "nukebuild" / "docs" / "site"


def _validate_output_path(output: Path, root: Path) -> None:
    """Reject symlink escapes before creating or deleting generated files."""
    root = root.resolve()
    if output.is_symlink():
        raise ValueError(f"documentation output is a symbolic link: {output}")
    try:
        output.resolve().relative_to(root)
    except ValueError:
        raise ValueError(f"documentation output escapes the project root: {output}") from None
    current = output.parent
    while current != root and root in current.parents:
        if current.is_symlink():
            raise ValueError(f"documentation output traverses a symbolic link: {current}")
        current = current.parent


def build_site(model: Optional[ProjectModel], scope: str = "all") -> Path:
    """Generate reference docs, project docs, or both into the managed build tree."""
    output = _output_dir(model)
    _validate_output_path(output, model.root if model is not None else Path.cwd())
    output.mkdir(parents=True, exist_ok=True)
    pages: Dict[str, Tuple[str, str]] = {}
    if scope in ("all", "reference"):
        for path in sorted(_REFERENCE.glob("*.md")):
            pages[_slug(path.stem)] = (path.stem.replace("-", " ").title(), path.read_text(encoding="utf-8"))
        pages["getting-started"] = ("Getting Started", _getting_started())
        pages["configuration"] = ("Project Configuration", _configuration_guide())
        pages["targets"] = ("Targets and Dependencies", _targets_guide())
        pages["troubleshooting"] = ("Troubleshooting", _troubleshooting())
    if scope in ("all", "project") and model is not None:
        pages["project"] = (f"{model.name} — Project Reference", render_project_markdown(model))
    elif scope == "project" and model is None:
        raise ValueError("project documentation requires a loadable build.py")
    if not pages:
        raise ValueError("there are no documentation pages to generate")
    # The selected scope defines the complete generated site. Remove stale
    # pages from a previous, broader build so the filesystem matches the nav.
    for stale_page in output.glob("*.html"):
        if stale_page.is_file() and not stale_page.is_symlink():
            stale_page.unlink()
    nav = [("Home", "index.html")] + [(title, f"{key}.html") for key, (title, _) in pages.items()]
    index_body = ("<h1>NukeBuild Documentation</h1><p>Developer guides and project reference, "
                  "available locally without an internet connection.</p><h2>Documentation</h2><ul>" +
                  "".join(f'<li><a href="{key}.html">{html.escape(title)}</a></li>'
                         for key, (title, _) in pages.items()) + "</ul>")
    (output / "index.html").write_text(_page("Home", index_body, nav), encoding="utf-8")
    for key, (title, markdown) in pages.items():
        (output / f"{key}.html").write_text(_page(title, markdown_to_html(markdown), nav), encoding="utf-8")
    return output


def _getting_started() -> str:
    return """# Getting Started

## Install

Install NukeBuild in the Python environment used by your project:

```powershell
python -m pip install --upgrade nukebuild
```

## Create a project

Create a `build.py` file in the project root:

```python
from nukebuild import Project

project = Project("MyApplication")
project.executable("app", sources=["src/*.cpp"], include_dirs=["include"])
project.set_default_target("app")
```

The configuration is trusted Python code and is executed when NukeBuild loads it. Keep it under source control with your C++ sources.

## Build and run

```powershell
nukebuild doctor
nukebuild configure
nukebuild build
nukebuild run
```

Run `nukebuild --help` or a command with `--help` for the complete option list.
"""


def _configuration_guide() -> str:
    return """# Project Configuration

NukeBuild projects are declared in `build.py` using the public `Project` API. Paths and source globs are resolved relative to the configuration file's directory.

```python
from nukebuild import Project

project = Project("Application", version="1.0.0", build_dir="Build")
project.executable("app", sources=["src/*.cpp"], include_dirs=["include"])
project.set_default_target("app")
```

The loader requires exactly one `Project` instance. It validates target names, source paths, dependencies, profiles and other declarations before producing the internal project model.

Use `nukebuild targets` to inspect the loaded model without invoking a compiler. Use `nukebuild docs build` to regenerate this project's documentation.
"""


def _targets_guide() -> str:
    return """# Targets and Dependencies

NukeBuild supports executable, static-library and shared-library targets. Each target declares its source files and may declare include directories, preprocessor definitions, compile/link options, a C++ standard and dependencies.

```python
project.static_library("core", sources=["lib/*.cpp"], include_dirs=["include"])
project.executable("app", sources=["src/*.cpp"], depends=["core"])
```

Dependencies are target names. They define build order and propagate the dependency's public usage requirements according to NukeBuild's dependency model. A target dependency must refer to a declared, linkable target.
"""


def _troubleshooting() -> str:
    return """# Troubleshooting

## Project configuration not found

NukeBuild searches upward from the current directory for `build.py`. Run the command from the project directory or pass `--config PATH`.

## Compiler is unavailable

Run `nukebuild doctor` to inspect detected toolchains. For MSVC, use a Visual Studio Developer PowerShell/Command Prompt when required by the installed toolchain environment.

## IDE cannot resolve headers

Generate IDE integration and a compilation database using `nukebuild ide generate IDE`. Compilation databases are based on the actual planned compiler commands. Regenerate after changing project configuration.

## Build output

NukeBuild keeps generated output under the configured build directory. Use `nukebuild clean` to remove managed build artifacts; project cache/configuration is preserved.
"""


def docs_status(model: Optional[ProjectModel]) -> Tuple[Path, bool, int]:
    output = _output_dir(model)
    pages = list(output.glob("*.html")) if output.is_dir() else []
    return output, (output / "index.html").is_file(), len(pages)


def clean_docs(model: Optional[ProjectModel]) -> Path:
    output = _output_dir(model)
    _validate_output_path(output, model.root if model is not None else Path.cwd())
    if output.exists():
        shutil.rmtree(output)
    return output


def open_docs(model: Optional[ProjectModel], *, ide: bool = False) -> Path:
    output = _output_dir(model)
    target = (_REFERENCE if ide else output)
    if ide:
        candidates = [("zed", ["zed", str(_REFERENCE)]),
                      ("code", ["code", str(_REFERENCE)]),
                      ("devenv", ["devenv", str(_REFERENCE)])]
        for executable, command in candidates:
            if shutil.which(executable):
                subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return target
        if os.name == "nt":
            os.startfile(str(target))  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(target)])
        else:
            subprocess.Popen(["xdg-open", str(target)])
        return target
    index = output / "index.html"
    if not index.is_file():
        raise FileNotFoundError(f"documentation site not found: {index}; run 'nukebuild docs build' first")
    webbrowser.open(index.resolve().as_uri())
    return index
