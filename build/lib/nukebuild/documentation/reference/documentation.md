# Documentation System

NukeBuild ships its developer reference and can generate a project-specific reference from the validated `build.py` model. The generated site is static HTML and works offline.

## Commands

```powershell
nukebuild docs build
nukebuild docs build --scope reference
nukebuild docs build --scope project
nukebuild docs open
nukebuild docs open --ide
nukebuild docs status
nukebuild docs clean
```

- `all` (default) builds the NukeBuild reference and the current project's reference.
- `reference` builds only the documentation shipped with NukeBuild and does not require a project configuration.
- `project` builds only the current project's reference and requires a valid `build.py`.
- `open` opens the generated `index.html` in the default browser. Use `--ide` to open the Markdown source folder in an available IDE or file manager.
- `status` reports whether the site exists and how many HTML pages it contains.
- `clean` removes only the generated documentation site. It does not remove the rest of the build directory or project cache.

## Output location

The site is written to `<build_dir>/nukebuild/docs/site/`. With the default build directory this is `Build/nukebuild/docs/site/`. The source Markdown files are packaged under `nukebuild/documentation/reference/` and remain separate from generated HTML.

## Project reference contents

The project page is generated from the validated project model, not by re-parsing or guessing at source code. It includes project metadata, declared toolchain, build profiles, target kinds, source files, include directories, dependencies, compile/link options, profile overrides, and registered test definitions. Paths inside the project are shown relative to the project root when possible.

After changing `build.py`, run `nukebuild docs build` again to refresh the project page.

## Offline behavior

The site uses local HTML, CSS and JavaScript assets embedded in each page. It does not need a web server, internet connection, JavaScript package manager, or third-party documentation generator.
