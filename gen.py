#!/usr/bin/env python3
# -*- coding: utf-8 -*-
#By Shervin Nosrati @Shervinhtmlcssjs

"""
GENread - README generator (heuristics)
- Analyse un projet multi-fichiers et génère/maj un README.md
- CLI complète + mode menu interactif (ASCII) au lancement

Exemples (CLI):
  python genread.py .
  python genread.py . --write-readme --overwrite
  python genread.py . --update --write-readme --overwrite
  python genread.py . --json-report report.json

Mode menu:
  python genread.py            # sans arguments => menu
  python genread.py --menu     # force le menu
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import re
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional

try:
    import tomllib  # Python 3.11+
except Exception:
    tomllib = None  # type: ignore


DEFAULT_EXCLUDES = {
    ".git", ".hg", ".svn",
    "__pycache__", ".mypy_cache", ".pytest_cache", ".ruff_cache", ".tox",
    ".venv", "venv", "env",
    "node_modules",
    "dist", "build", "target", ".next", ".nuxt", ".parcel-cache",
    ".idea", ".vscode",
    ".DS_Store",
}

MANIFESTS = [
    "pyproject.toml", "requirements.txt", "requirements-dev.txt", "setup.py", "Pipfile",
    "package.json", "pnpm-lock.yaml", "yarn.lock", "package-lock.json",
    "Cargo.toml", "go.mod", "pom.xml", "build.gradle", "build.gradle.kts",
    "Gemfile", "composer.json",
]

LICENSE_FILES = ["LICENSE", "LICENSE.txt", "LICENSE.md", "COPYING"]

DEFAULT_MARKER_START = "<!-- README-AUTO:START -->"
DEFAULT_MARKER_END = "<!-- README-AUTO:END -->"


@dataclass
class ProjectInfo:
    root: Path
    name: str = ""
    description: str = ""
    languages: Counter = None  # type: ignore
    file_count: int = 0
    total_bytes: int = 0
    manifests_found: Dict[str, Path] = None  # type: ignore

    python: Dict = None  # type: ignore
    node: Dict = None  # type: ignore
    docker: bool = False
    ci: List[str] = None  # type: ignore
    tests: List[str] = None  # type: ignore
    lint_format: List[str] = None  # type: ignore
    entrypoints: List[str] = None  # type: ignore
    structure_preview: str = ""
    license: str = ""

    def __post_init__(self):
        self.languages = Counter()
        self.manifests_found = {}
        self.python = {}
        self.node = {}
        self.ci = []
        self.tests = []
        self.lint_format = []
        self.entrypoints = []


def human_bytes(n: int) -> str:
    units = ["B", "KB", "MB", "GB", "TB"]
    v = float(n)
    for u in units:
        if v < 1024.0:
            return f"{v:.1f} {u}" if u != "B" else f"{int(v)} {u}"
        v /= 1024.0
    return f"{v:.1f} PB"


def safe_read_text(path: Path, max_bytes: int = 400_000) -> str:
    try:
        size = path.stat().st_size
        if size > max_bytes:
            with path.open("rb") as f:
                data = f.read(max_bytes)
            return data.decode("utf-8", errors="ignore")
        return path.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        return ""


def split_csv(s: str) -> List[str]:
    if not s:
        return []
    return [x.strip() for x in s.split(",") if x.strip()]


def is_hidden_path(p: Path, root: Path) -> bool:
    try:
        rel = p.relative_to(root)
    except Exception:
        rel = p
    return any(part.startswith(".") for part in rel.parts)


def match_any_glob(rel_posix: str, patterns: List[str]) -> bool:
    return any(fnmatch.fnmatch(rel_posix, pat) for pat in patterns)


def should_skip_path(
    p: Path,
    root: Path,
    exclude_names: set[str],
    exclude_globs: List[str],
    include_globs: List[str],
    ignore_hidden: bool,
) -> bool:
    if any(part in exclude_names for part in p.parts):
        return True
    if ignore_hidden and is_hidden_path(p, root):
        return True

    rel = p.relative_to(root).as_posix()

    if include_globs and not match_any_glob(rel, include_globs):
        return True
    if exclude_globs and match_any_glob(rel, exclude_globs):
        return True
    return False


def detect_language_by_suffix(p: Path) -> str:
    suf = p.suffix.lower()
    return {
        ".py": "Python",
        ".js": "JavaScript",
        ".ts": "TypeScript",
        ".tsx": "TypeScript",
        ".jsx": "JavaScript",
        ".java": "Java",
        ".kt": "Kotlin",
        ".go": "Go",
        ".rs": "Rust",
        ".c": "C",
        ".cpp": "C++",
        ".h": "C/C++",
        ".hpp": "C++",
        ".cs": "C#",
        ".rb": "Ruby",
        ".php": "PHP",
        ".swift": "Swift",
        ".md": "Markdown",
        ".yaml": "YAML",
        ".yml": "YAML",
        ".json": "JSON",
        ".toml": "TOML",
        ".xml": "XML",
        ".sh": "Shell",
    }.get(suf, "Other")


def find_manifests(root: Path) -> Dict[str, Path]:
    found = {}
    for name in MANIFESTS:
        p = root / name
        if p.exists() and p.is_file():
            found[name] = p
    return found


def detect_docker(root: Path) -> bool:
    if (root / "Dockerfile").exists():
        return True
    return any(p.is_file() for p in root.glob("Dockerfile.*"))


def detect_ci(root: Path) -> List[str]:
    ci = []
    if (root / ".github" / "workflows").exists():
        ci.append("GitHub Actions")
    if (root / ".gitlab-ci.yml").exists():
        ci.append("GitLab CI")
    if (root / ".circleci").exists():
        ci.append("CircleCI")
    if (root / "azure-pipelines.yml").exists():
        ci.append("Azure Pipelines")
    if (root / "Jenkinsfile").exists():
        ci.append("Jenkins")
    return ci


def parse_pyproject(pyproject: Path) -> Dict:
    if tomllib is None:
        return {"note": "tomllib indisponible (Python < 3.11). Lecture pyproject limitée."}
    try:
        raw = pyproject.read_bytes()
        obj = tomllib.loads(raw.decode("utf-8", errors="ignore"))
        project = obj.get("project", {}) or {}
        tool = obj.get("tool", {}) or {}

        info = {
            "name": project.get("name", ""),
            "version": project.get("version", ""),
            "description": project.get("description", ""),
            "requires_python": project.get("requires-python", ""),
            "dependencies": project.get("dependencies", []) or [],
            "optional_dependencies": project.get("optional-dependencies", {}) or {},
        }

        detected = []
        for k, label in [
            ("poetry", "Poetry"),
            ("pdm", "PDM"),
            ("hatch", "Hatch"),
            ("setuptools", "setuptools"),
            ("ruff", "Ruff"),
            ("black", "Black"),
            ("isort", "isort"),
            ("pytest", "pytest"),
            ("mypy", "mypy"),
        ]:
            if k in tool:
                detected.append(label)

        info["tooling"] = detected
        return info
    except Exception as e:
        return {"error": f"Impossible de parser pyproject.toml: {e}"}


def parse_requirements(req: Path) -> List[str]:
    deps = []
    txt = safe_read_text(req)
    for line in txt.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or line.startswith("-r "):
            continue
        deps.append(line)
    return deps


def parse_package_json(pkg: Path) -> Dict:
    try:
        obj = json.loads(safe_read_text(pkg))
        return {
            "name": obj.get("name", ""),
            "version": obj.get("version", ""),
            "description": obj.get("description", ""),
            "dependencies": obj.get("dependencies", {}) or {},
            "devDependencies": obj.get("devDependencies", {}) or {},
            "scripts": obj.get("scripts", {}) or {},
        }
    except Exception as e:
        return {"error": f"Impossible de parser package.json: {e}"}


def detect_tests_and_lint(info: ProjectInfo) -> None:
    tooling = set(info.python.get("tooling", []) if isinstance(info.python, dict) else [])

    if "pytest" in tooling or (info.root / "pytest.ini").exists() or (info.root / "conftest.py").exists():
        info.tests.append("pytest")
    if (info.root / "tox.ini").exists():
        info.tests.append("tox")

    if "Ruff" in tooling or (info.root / "ruff.toml").exists():
        info.lint_format.append("Ruff")
    if "Black" in tooling:
        info.lint_format.append("Black")
    if "isort" in tooling:
        info.lint_format.append("isort")
    if "mypy" in tooling or (info.root / "mypy.ini").exists():
        info.lint_format.append("mypy")

    scripts = info.node.get("scripts", {}) if isinstance(info.node, dict) else {}
    devdeps = info.node.get("devDependencies", {}) if isinstance(info.node, dict) else {}
    deps = info.node.get("dependencies", {}) if isinstance(info.node, dict) else {}

    if any(k in scripts for k in ("test", "test:unit", "test:e2e")):
        if "jest" in devdeps or "jest" in deps:
            info.tests.append("Jest")
        elif "vitest" in devdeps or "vitest" in deps:
            info.tests.append("Vitest")
        elif "mocha" in devdeps or "mocha" in deps:
            info.tests.append("Mocha")
        else:
            info.tests.append("npm test")

    if "eslint" in devdeps or "eslint" in deps or any("lint" in k for k in scripts):
        info.lint_format.append("ESLint")
    if "prettier" in devdeps or "prettier" in deps:
        info.lint_format.append("Prettier")


def guess_entrypoints(
    root: Path,
    exclude_names: set[str],
    exclude_globs: List[str],
    include_globs: List[str],
    ignore_hidden: bool,
    entrypoints_limit: int,
) -> List[str]:
    eps: List[str] = []

    if (root / "package.json").exists():
        try:
            obj = json.loads(safe_read_text(root / "package.json"))
            main = obj.get("main") or obj.get("module")
            if main:
                eps.append(f"Node entry: {main}")
        except Exception:
            pass

        for cand in ["src/index.ts", "src/index.js", "src/main.ts", "src/main.js", "index.js", "server.js", "app.js"]:
            if (root / cand).exists():
                eps.append(f"Node file: {cand}")

    for cand in ["main.py", "app.py", "run.py", "cli.py", "src/main.py"]:
        if (root / cand).exists():
            eps.append(f"Python file: {cand}")

    for p in root.rglob("__main__.py"):
        if should_skip_path(p, root, exclude_names, exclude_globs, include_globs, ignore_hidden):
            continue
        eps.append(f"Python module: {p.relative_to(root).as_posix()}")

    checked = 0
    for p in root.rglob("*.py"):
        if checked >= 60:
            break
        if should_skip_path(p, root, exclude_names, exclude_globs, include_globs, ignore_hidden):
            continue
        txt = safe_read_text(p, max_bytes=120_000)
        if 'if __name__ == "__main__"' in txt or "if __name__ == '__main__'" in txt:
            eps.append(f"Python runnable: {p.relative_to(root).as_posix()}")
            checked += 1

    seen = set()
    out: List[str] = []
    for e in eps:
        if e not in seen:
            seen.add(e)
            out.append(e)
    return out[:max(1, entrypoints_limit)]


def detect_frameworks(info: ProjectInfo) -> List[str]:
    fw: List[str] = []

    pydeps = set()
    if isinstance(info.python, dict):
        for d in info.python.get("dependencies", []) or []:
            pkg = re.split(r"[<>= \[]", d.strip(), maxsplit=1)[0].lower()
            if pkg:
                pydeps.add(pkg)

        req = info.manifests_found.get("requirements.txt")
        if req:
            for d in parse_requirements(req):
                pkg = re.split(r"[<>= \[]", d.strip(), maxsplit=1)[0].lower()
                if pkg:
                    pydeps.add(pkg)

    if "fastapi" in pydeps:
        fw.append("FastAPI")
    if "flask" in pydeps:
        fw.append("Flask")
    if "django" in pydeps:
        fw.append("Django")
    if "streamlit" in pydeps:
        fw.append("Streamlit")
    if "typer" in pydeps or "click" in pydeps:
        fw.append("CLI (Typer/Click)")

    ndeps = set()
    if isinstance(info.node, dict):
        for d in (info.node.get("dependencies", {}) or {}).keys():
            ndeps.add(d.lower())
        for d in (info.node.get("devDependencies", {}) or {}).keys():
            ndeps.add(d.lower())

    if "react" in ndeps:
        fw.append("React")
    if "next" in ndeps or "nextjs" in ndeps:
        fw.append("Next.js")
    if "vue" in ndeps:
        fw.append("Vue")
    if "nuxt" in ndeps:
        fw.append("Nuxt")
    if "svelte" in ndeps:
        fw.append("Svelte")
    if "express" in ndeps:
        fw.append("Express")
    if "@nestjs/core" in ndeps or "nestjs" in ndeps:
        fw.append("NestJS")

    return fw


def detect_license(root: Path) -> str:
    for name in LICENSE_FILES:
        p = root / name
        if p.exists() and p.is_file():
            txt = safe_read_text(p, max_bytes=80_000).lower()
            if "mit license" in txt or "permission is hereby granted" in txt:
                return "MIT"
            if "apache license" in txt and "version 2" in txt:
                return "Apache-2.0"
            if "gnu general public license" in txt and "version 3" in txt:
                return "GPL-3.0"
            if "gnu general public license" in txt and "version 2" in txt:
                return "GPL-2.0"
            if "mozilla public license" in txt and "2.0" in txt:
                return "MPL-2.0"
            if "bsd license" in txt:
                return "BSD"
            return "See LICENSE"
    return ""


def build_tree_preview(
    root: Path,
    exclude_names: set[str],
    exclude_globs: List[str],
    include_globs: List[str],
    ignore_hidden: bool,
    max_depth: int,
    max_entries: int,
) -> str:
    lines: List[str] = []
    count = 0

    def walk(dir_path: Path, depth: int):
        nonlocalld = (depth > max_depth)
        nonlocal count
        if depth > max_depth:
            return
        try:
            entries = sorted(dir_path.iterdir(), key=lambda p: (p.is_file(), p.name.lower()))
        except Exception:
            return

        for p in entries:
            if should_skip_path(p, root, exclude_names, exclude_globs, include_globs, ignore_hidden):
                continue
            prefix = "  " * depth + "- "
            name = p.name + ("/" if p.is_dir() else "")
            lines.append(prefix + name)
            count += 1
            if count >= max_entries:
                return
            if p.is_dir():
                walk(p, depth + 1)
                if count >= max_entries:
                    return

    lines.append(f"- {root.name}/")
    walk(root, 1)
    if count >= max_entries:
        lines.append(f"\n_… (arborescence tronquée à {max_entries} éléments)_")
    return "\n".join(lines)


def project_name_fallback(root: Path, info: ProjectInfo) -> str:
    if isinstance(info.node, dict) and info.node.get("name"):
        return str(info.node.get("name"))
    if isinstance(info.python, dict) and info.python.get("name"):
        return str(info.python.get("name"))
    return root.name


def project_desc_fallback(info: ProjectInfo) -> str:
    if isinstance(info.node, dict) and info.node.get("description"):
        return str(info.node.get("description"))
    if isinstance(info.python, dict) and info.python.get("description"):
        return str(info.python.get("description"))
    return ""


def scan_project(
    root: Path,
    exclude_names: set[str],
    exclude_globs: List[str],
    include_globs: List[str],
    ignore_hidden: bool,
    max_file_bytes: int,
    max_tree_depth: int,
    max_tree_entries: int,
    entrypoints_limit: int,
    make_tree: bool,
) -> ProjectInfo:
    info = ProjectInfo(root=root)

    info.manifests_found = find_manifests(root)
    info.docker = detect_docker(root)
    info.ci = detect_ci(root)
    info.license = detect_license(root)

    if "pyproject.toml" in info.manifests_found:
        info.python = parse_pyproject(info.manifests_found["pyproject.toml"])
    else:
        info.python = {}

    if "requirements.txt" in info.manifests_found and not info.python.get("dependencies"):
        info.python["dependencies"] = parse_requirements(info.manifests_found["requirements.txt"])

    if "package.json" in info.manifests_found:
        info.node = parse_package_json(info.manifests_found["package.json"])
    else:
        info.node = {}

    for p in root.rglob("*"):
        if should_skip_path(p, root, exclude_names, exclude_globs, include_globs, ignore_hidden):
            continue
        if p.is_file():
            try:
                size = p.stat().st_size
            except Exception:
                size = 0
            info.file_count += 1
            info.total_bytes += size
            info.languages[detect_language_by_suffix(p)] += 1

    info.name = project_name_fallback(root, info)
    info.description = project_desc_fallback(info)

    detect_tests_and_lint(info)
    info.entrypoints = guess_entrypoints(
        root,
        exclude_names=exclude_names,
        exclude_globs=exclude_globs,
        include_globs=include_globs,
        ignore_hidden=ignore_hidden,
        entrypoints_limit=entrypoints_limit,
    )

    if make_tree:
        info.structure_preview = build_tree_preview(
            root,
            exclude_names=exclude_names,
            exclude_globs=exclude_globs,
            include_globs=include_globs,
            ignore_hidden=ignore_hidden,
            max_depth=max_tree_depth,
            max_entries=max_tree_entries,
        )
    else:
        info.structure_preview = ""

    return info


def render_readme(
    info: ProjectInfo,
    template: str,
    include_toc: bool,
    include_tree: bool,
    include_badges: bool,
    forced_name: Optional[str] = None,
    forced_desc: Optional[str] = None,
) -> str:
    fw = detect_frameworks(info)
    top_langs = [f"{k} ({v})" for k, v in info.languages.most_common(6)]
    manifests = ", ".join(sorted(info.manifests_found.keys())) if info.manifests_found else "Aucun manifest détecté"

    name = (forced_name or info.name).strip() or info.root.name
    desc = (forced_desc if forced_desc is not None else info.description).strip() or "Description à compléter."

    install_blocks: List[str] = []
    usage_blocks: List[str] = []

    has_python = (info.languages.get("Python", 0) > 0) or ("pyproject.toml" in info.manifests_found) or ("requirements.txt" in info.manifests_found)
    if has_python:
        tooling = set(info.python.get("tooling", []) if isinstance(info.python, dict) else [])
        if "Poetry" in tooling:
            install_blocks.append("```bash\npoetry install\n```")
            usage_blocks.append("```bash\npoetry run python -m <module>\n```")
        elif "PDM" in tooling:
            install_blocks.append("```bash\npdm install\n```")
            usage_blocks.append("```bash\npdm run python -m <module>\n```")
        else:
            if "requirements.txt" in info.manifests_found:
                install_blocks.append(
                    "```bash\npython -m venv .venv\nsource .venv/bin/activate  # Windows: .venv\\Scripts\\activate\npip install -r requirements.txt\n```"
                )
            else:
                install_blocks.append(
                    "```bash\npython -m venv .venv\nsource .venv/bin/activate  # Windows: .venv\\Scripts\\activate\npip install -e .\n```"
                )
            usage_blocks.append("```bash\npython main.py  # ou app.py / run.py selon le projet\n```")

    has_node = ("package.json" in info.manifests_found) or (info.languages.get("JavaScript", 0) + info.languages.get("TypeScript", 0) > 0)
    if has_node:
        if (info.root / "pnpm-lock.yaml").exists():
            install_blocks.append("```bash\npnpm install\n```")
            if isinstance(info.node, dict) and info.node.get("scripts", {}).get("dev"):
                usage_blocks.append("```bash\npnpm dev\n```")
            elif isinstance(info.node, dict) and info.node.get("scripts", {}).get("start"):
                usage_blocks.append("```bash\npnpm start\n```")
        elif (info.root / "yarn.lock").exists():
            install_blocks.append("```bash\nyarn\n```")
            if isinstance(info.node, dict) and info.node.get("scripts", {}).get("dev"):
                usage_blocks.append("```bash\nyarn dev\n```")
            elif isinstance(info.node, dict) and info.node.get("scripts", {}).get("start"):
                usage_blocks.append("```bash\nyarn start\n```")
        else:
            install_blocks.append("```bash\nnpm install\n```")
            if isinstance(info.node, dict) and info.node.get("scripts", {}).get("dev"):
                usage_blocks.append("```bash\nnpm run dev\n```")
            elif isinstance(info.node, dict) and info.node.get("scripts", {}).get("start"):
                usage_blocks.append("```bash\nnpm start\n```")

    if not install_blocks:
        install_blocks.append("```bash\n# Ajoute ici la procédure d’installation\n```")
    if not usage_blocks:
        usage_blocks.append("```bash\n# Ajoute ici des exemples d’utilisation\n```")

    test_cmds: List[str] = []
    if any(t.lower() == "pytest" for t in info.tests):
        test_cmds.append("```bash\npytest -q\n```")
    if any(t.lower() == "jest" for t in info.tests):
        test_cmds.append("```bash\nnpm test\n```")
    if not test_cmds and info.tests:
        test_cmds.append("```bash\n# Commandes de test détectées :\n# " + ", ".join(info.tests) + "\n```")

    lint_cmds: List[str] = []
    if "Ruff" in info.lint_format:
        lint_cmds.append("```bash\nruff check .\n```")
    if "Black" in info.lint_format:
        lint_cmds.append("```bash\nblack .\n```")
    if "ESLint" in info.lint_format:
        lint_cmds.append("```bash\nnpm run lint\n```")
    if not lint_cmds and info.lint_format:
        lint_cmds.append("```bash\n# Outils détectés : " + ", ".join(info.lint_format) + "\n```")

    docker_section = ""
    if info.docker:
        slug = re.sub(r"[^a-z0-9._-]+", "-", name.lower())
        docker_section = (
            "## Docker\n\n"
            "```bash\n"
            f"docker build -t {slug} .\n"
            f"docker run --rm -p 8000:8000 {slug}\n"
            "```\n\n"
            "_Ajuste les ports et variables d’environnement selon le projet._\n"
        )

    ci_section = ""
    if info.ci:
        ci_section = "## CI/CD\n\nCe dépôt utilise : " + ", ".join(info.ci) + ".\n"

    entrypoints_md = "\n".join([f"- {e}" for e in info.entrypoints]) if info.entrypoints else "- (Non détecté automatiquement) Ajoute ici le point d’entrée principal."
    frameworks_md = f"\n**Technos détectées :** {', '.join(fw)}\n" if fw else ""
    license_md = f"## Licence\n\n{info.license}\n" if info.license else "## Licence\n\nÀ préciser.\n"

    badges_md = ""
    if include_badges:
        tags = []
        if info.ci:
            tags.append("CI")
        if info.docker:
            tags.append("Docker")
        if fw:
            tags.extend(fw[:4])
        if tags:
            badges_md = "**Tags:** " + " · ".join(tags) + "\n\n"

    toc_lines = []
    if include_toc:
        toc_lines = [
            "## Sommaire",
            "- [Aperçu](#aperçu)",
            "- [Installation](#installation)",
            "- [Utilisation](#utilisation)",
        ]
        if include_tree:
            toc_lines.append("- [Structure du projet](#structure-du-projet)")
        toc_lines += [
            "- [Tests](#tests)",
            "- [Qualité de code](#qualité-de-code)",
        ]
        if info.docker:
            toc_lines.append("- [Docker](#docker)")
        if info.ci:
            toc_lines.append("- [CI/CD](#cicd)")
        toc_lines.append("- [Licence](#licence)")

    if template == "minimal":
        content = f"""# {name}

{desc}
{frameworks_md}
## Installation
{("\n".join(install_blocks)).rstrip()}

## Utilisation
### Points d’entrée détectés
{entrypoints_md}

### Exemples
{("\n".join(usage_blocks)).rstrip()}

{license_md.rstrip()}
"""
    else:
        tree_block = ""
        if include_tree and info.structure_preview:
            tree_block = f"## Structure du projet\n{info.structure_preview}\n"

        content = f"""# {name}

{badges_md}{desc}
{frameworks_md}
{("\n".join(toc_lines) + "\n") if toc_lines else ""}
## Aperçu
- **Taille** : {human_bytes(info.total_bytes)} — **Fichiers** : {info.file_count}
- **Langages principaux** : {", ".join(top_langs) if top_langs else "N/A"}
- **Manifests** : {manifests}

## Installation
{("\n".join(install_blocks)).rstrip()}

## Utilisation
### Points d’entrée détectés
{entrypoints_md}

### Exemples
{("\n".join(usage_blocks)).rstrip()}

{tree_block.rstrip()}

## Tests
{("\n".join(test_cmds)).rstrip() if test_cmds else "_Aucune configuration de tests détectée automatiquement._"}

## Qualité de code
{("\n".join(lint_cmds)).rstrip() if lint_cmds else "_Aucun outil de lint/format détecté automatiquement._"}

{docker_section.rstrip() if docker_section else ""}
{ci_section.rstrip() if ci_section else ""}

{license_md.rstrip()}

---

_Généré automatiquement par GENread (heuristiques). Ajuste les commandes/sections spécifiques si besoin._
"""
        if template == "verbose":
            content += "\n## Configuration\n\n- Variables d’environnement : à documenter.\n- Fichiers de config : à documenter.\n\n## Contribution\n\n1. Fork\n2. Branche\n3. PR\n\n"

    content = re.sub(r"\n{4,}", "\n\n\n", content).strip() + "\n"
    return content


def info_to_jsonable(info: ProjectInfo) -> Dict:
    return {
        "root": str(info.root),
        "name": info.name,
        "description": info.description,
        "file_count": info.file_count,
        "total_bytes": info.total_bytes,
        "languages": dict(info.languages),
        "manifests_found": {k: str(v) for k, v in info.manifests_found.items()},
        "python": info.python,
        "node": info.node,
        "docker": info.docker,
        "ci": info.ci,
        "tests": info.tests,
        "lint_format": info.lint_format,
        "entrypoints": info.entrypoints,
        "license": info.license,
    }


def write_output(path: Path, text: str, overwrite: bool) -> None:
    if path.exists() and not overwrite:
        raise FileExistsError(f"Le fichier existe déjà: {path} (utilise --overwrite)")
    path.write_text(text, encoding="utf-8")


def update_between_markers(
    readme_path: Path,
    generated_block: str,
    marker_start: str,
    marker_end: str,
    overwrite: bool,
) -> None:
    existing = ""
    if readme_path.exists():
        existing = readme_path.read_text(encoding="utf-8", errors="ignore")
    else:
        existing = ""

    block = f"{marker_start}\n{generated_block}\n{marker_end}"

    if marker_start in existing and marker_end in existing:
        pattern = re.escape(marker_start) + r".*?" + re.escape(marker_end)
        new_text = re.sub(pattern, block, existing, flags=re.DOTALL)
    else:
        sep = "\n\n" if existing.strip() else ""
        new_text = (existing.rstrip() + sep + block + "\n")

    if readme_path.exists() and not overwrite and existing != "":
        # on ne bloque pas la maj, car on "update" volontairement,
        # mais on respecte overwrite si le fichier n'existait pas et qu'on refuse de le créer.
        pass

    readme_path.write_text(new_text, encoding="utf-8")


# --------------------------
# MENU INTERACTIF (ASCII)
# --------------------------

GENREAD_ASCII = r"""
                            ######   #######    ##     #####             ######   #######  ######     ##
                             ##  ##   ##   #   ####     ## ##             ##  ##   ##   #  # ## #    ####
  ### ##   ####    #####     ##  ##   ## #    ##  ##    ##  ##            ##  ##   ## #      ##     ##  ##
 ##  ##   ##  ##   ##  ##    #####    ####    ##  ##    ##  ##            #####    ####      ##     ##  ##
 ##  ##   ######   ##  ##    ## ##    ## #    ######    ##  ##            ##  ##   ## #      ##     ######
  #####   ##       ##  ##    ##  ##   ##   #  ##  ##    ## ##             ##  ##   ##   #    ##     ##  ##
     ##    #####   ##  ##   #### ##  #######  ##  ##   #####             ######   #######   ####    ##  ##
 #####


                 GENread
"""


def prompt_str(label: str, default: str = "") -> str:
    suffix = f" [{default}]" if default else ""
    s = input(f"{label}{suffix}: ").strip()
    return s if s else default


def prompt_int(label: str, default: int) -> int:
    s = input(f"{label} [{default}]: ").strip()
    if not s:
        return default
    try:
        return int(s)
    except ValueError:
        return default


def prompt_bool(label: str, default: bool) -> bool:
    d = "Y/n" if default else "y/N"
    s = input(f"{label} ({d}): ").strip().lower()
    if not s:
        return default
    return s in ("y", "yes", "o", "oui", "1", "true")


def show_current_settings(cfg: Dict) -> None:
    print("\n--- Configuration actuelle ---")
    for k in [
        "path", "template", "write_readme", "update", "overwrite",
        "output", "json_report",
        "include_toc", "include_tree", "badges",
        "tree_depth", "tree_entries", "entrypoints_limit",
        "ignore_hidden", "exclude", "exclude_glob", "include_glob",
        "marker_start", "marker_end",
        "name", "description",
    ]:
        if k in cfg:
            print(f"- {k}: {cfg[k]}")
    print("------------------------------\n")


def run_generation_from_cfg(cfg: Dict) -> None:
    root = Path(cfg["path"]).resolve()
    if not root.exists() or not root.is_dir():
        print(f"Erreur: chemin invalide: {root}")
        return

    exclude_names = set(split_csv(cfg.get("exclude", "")))
    exclude_globs = split_csv(cfg.get("exclude_glob", ""))
    include_globs = split_csv(cfg.get("include_glob", ""))

    info = scan_project(
        root=root,
        exclude_names=exclude_names,
        exclude_globs=exclude_globs,
        include_globs=include_globs,
        ignore_hidden=bool(cfg.get("ignore_hidden", False)),
        max_file_bytes=int(cfg.get("max_file_bytes", 4_000_000)),
        max_tree_depth=int(cfg.get("tree_depth", 3)),
        max_tree_entries=int(cfg.get("tree_entries", 220)),
        entrypoints_limit=int(cfg.get("entrypoints_limit", 12)),
        make_tree=bool(cfg.get("include_tree", True)),
    )

    md = render_readme(
        info,
        template=str(cfg.get("template", "standard")),
        include_toc=bool(cfg.get("include_toc", True)),
        include_tree=bool(cfg.get("include_tree", True)),
        include_badges=bool(cfg.get("badges", False)),
        forced_name=(cfg.get("name") or "").strip() or None,
        forced_desc=cfg.get("description") if cfg.get("description", "") != "" else None,
    )

    out_path = (root / "README.md") if cfg.get("write_readme", False) else Path(cfg.get("output", "README.generated.md")).resolve()

    try:
        if cfg.get("update", False):
            update_between_markers(
                readme_path=out_path,
                generated_block=md.strip(),
                marker_start=str(cfg.get("marker_start", DEFAULT_MARKER_START)),
                marker_end=str(cfg.get("marker_end", DEFAULT_MARKER_END)),
                overwrite=bool(cfg.get("overwrite", False)),
            )
            print(f"README mis à jour: {out_path}")
        else:
            write_output(out_path, md, overwrite=bool(cfg.get("overwrite", False)))
            print(f"README généré: {out_path}")

        if cfg.get("json_report"):
            report_path = Path(cfg["json_report"]).resolve()
            report_path.write_text(json.dumps(info_to_jsonable(info), indent=2, ensure_ascii=False), encoding="utf-8")
            print(f"Rapport JSON exporté: {report_path}")

        print(f"Projet: {cfg.get('name') or info.name} | Fichiers: {info.file_count} | Taille: {human_bytes(info.total_bytes)}")
        if info.manifests_found:
            print("Manifests:", ", ".join(sorted(info.manifests_found.keys())))
        if info.ci:
            print("CI:", ", ".join(info.ci))
        if info.docker:
            print("Docker: détecté")
    except FileExistsError as e:
        print(f"Erreur: {e}")


def interactive_menu() -> None:
    cfg: Dict = {
        "path": ".",
        "template": "standard",
        "write_readme": True,
        "update": False,
        "overwrite": False,
        "output": "README.generated.md",
        "json_report": "",
        "include_toc": True,
        "include_tree": True,
        "badges": False,
        "tree_depth": 3,
        "tree_entries": 220,
        "entrypoints_limit": 12,
        "ignore_hidden": False,
        "exclude": ",".join(sorted(DEFAULT_EXCLUDES)),
        "exclude_glob": "",
        "include_glob": "",
        "marker_start": DEFAULT_MARKER_START,
        "marker_end": DEFAULT_MARKER_END,
        "name": "",
        "description": "",
        "max_file_bytes": 4_000_000,
    }

    while True:
        print(GENREAD_ASCII)
        print("1) Générer README (selon la config)")
        print("2) Basculer sortie: README.md / fichier -o")
        print("3) Basculer mode: generate / update (marqueurs)")
        print("4) Template (minimal / standard / verbose)")
        print("5) Options d'affichage (TOC / Arbre / Badges)")
        print("6) Réglages Arbre (depth / entries) + entrypoints limit")
        print("7) Filtres (exclude names / exclude glob / include glob / ignore hidden)")
        print("8) Overrides (name / description)")
        print("9) Export JSON report (chemin)")
        print("S) Afficher config actuelle")
        print("0) Quitter")
        choice = input("\nChoix: ").strip().lower()

        if choice == "0":
            print("Bye.")
            return

        if choice == "1":
            run_generation_from_cfg(cfg)
            input("\nAppuie sur Entrée pour revenir au menu...")
            continue

        if choice == "2":
            cfg["write_readme"] = not cfg["write_readme"]
            if not cfg["write_readme"]:
                cfg["output"] = prompt_str("Chemin de sortie (--output)", cfg.get("output", "README.generated.md"))
            else:
                print("Sortie: README.md (dans le dossier du projet)")
            cfg["overwrite"] = prompt_bool("Autoriser overwrite ?", cfg.get("overwrite", False))
            continue

        if choice == "3":
            cfg["update"] = not cfg["update"]
            if cfg["update"]:
                print("Mode: UPDATE entre marqueurs")
                cfg["marker_start"] = prompt_str("Marker START", cfg.get("marker_start", DEFAULT_MARKER_START))
                cfg["marker_end"] = prompt_str("Marker END", cfg.get("marker_end", DEFAULT_MARKER_END))
            else:
                print("Mode: GENERATE (écriture complète)")
            cfg["overwrite"] = prompt_bool("Autoriser overwrite ?", cfg.get("overwrite", False))
            continue

        if choice == "4":
            t = prompt_str("Template (minimal/standard/verbose)", cfg.get("template", "standard")).lower()
            if t not in ("minimal", "standard", "verbose"):
                t = "standard"
            cfg["template"] = t
            continue

        if choice == "5":
            cfg["include_toc"] = prompt_bool("Inclure Sommaire (TOC) ?", cfg.get("include_toc", True))
            cfg["include_tree"] = prompt_bool("Inclure Arborescence ?", cfg.get("include_tree", True))
            cfg["badges"] = prompt_bool("Inclure Tags/Badges ?", cfg.get("badges", False))
            continue

        if choice == "6":
            cfg["tree_depth"] = prompt_int("Tree depth", cfg.get("tree_depth", 3))
            cfg["tree_entries"] = prompt_int("Tree entries max", cfg.get("tree_entries", 220))
            cfg["entrypoints_limit"] = prompt_int("Entrypoints limit", cfg.get("entrypoints_limit", 12))
            continue

        if choice == "7":
            cfg["path"] = prompt_str("Chemin projet", cfg.get("path", "."))
            cfg["ignore_hidden"] = prompt_bool("Ignorer chemins cachés (.*) ?", cfg.get("ignore_hidden", False))
            cfg["exclude"] = prompt_str("Exclude names CSV", cfg.get("exclude", ""))
            cfg["exclude_glob"] = prompt_str("Exclude glob CSV", cfg.get("exclude_glob", ""))
            cfg["include_glob"] = prompt_str("Include glob CSV", cfg.get("include_glob", ""))
            continue

        if choice == "8":
            cfg["name"] = prompt_str("Force name (vide = auto)", cfg.get("name", ""))
            cfg["description"] = prompt_str("Force description (vide = auto)", cfg.get("description", ""))
            continue

        if choice == "9":
            cfg["json_report"] = prompt_str("Chemin JSON report (vide = désactiver)", cfg.get("json_report", ""))
            continue

        if choice == "s":
            show_current_settings(cfg)
            input("Entrée pour revenir au menu...")
            continue

        print("Choix invalide.\n")


# --------------------------
# CLI
# --------------------------

def build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="GENread: analyse un projet et génère/maj un README.md (heuristiques).",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )

    p.add_argument("path", nargs="?", default=".", help="Chemin du projet.")
    p.add_argument("--menu", action="store_true", help="Lance le menu interactif (ASCII).")

    p.add_argument("-o", "--output", default="README.generated.md", help="Fichier de sortie si pas --write-readme.")
    p.add_argument("--write-readme", action="store_true", help="Écrit directement dans README.md (dans le projet).")
    p.add_argument("--overwrite", action="store_true", help="Autorise l’écrasement.")
    p.add_argument("--json-report", default="", help="Chemin d’export JSON (ex: report.json).")

    p.add_argument("--exclude", default=",".join(sorted(DEFAULT_EXCLUDES)), help="Noms à exclure (CSV).")
    p.add_argument("--exclude-glob", default="", help="Globs à exclure (CSV), ex: 'docs/**,**/*.min.js'.")
    p.add_argument("--include-glob", default="", help="Globs à inclure (CSV). Si défini, le reste est ignoré.")
    p.add_argument("--ignore-hidden", action="store_true", help="Ignore chemins cachés (.*).")
    p.add_argument("--max-file-bytes", type=int, default=4_000_000, help="Taille max lue (octets).")

    p.add_argument("--no-tree", action="store_true", help="N’inclut pas l’arborescence.")
    p.add_argument("--tree-depth", type=int, default=3, help="Profondeur max de l’arbre.")
    p.add_argument("--tree-entries", type=int, default=220, help="Entrées max de l’arbre.")
    p.add_argument("--entrypoints-limit", type=int, default=12, help="Entrées max des points d’entrée.")

    p.add_argument("--template", choices=["minimal", "standard", "verbose"], default="standard", help="Niveau de détail.")
    p.add_argument("--no-toc", action="store_true", help="Désactive le sommaire.")
    p.add_argument("--badges", action="store_true", help="Ajoute tags (CI/Docker/techno).")
    p.add_argument("--name", default="", help="Force le nom.")
    p.add_argument("--description", default="", help="Force la description.")

    p.add_argument("--update", action="store_true", help="Met à jour entre marqueurs (au lieu d’écraser).")
    p.add_argument("--marker-start", default=DEFAULT_MARKER_START, help="Marqueur start pour --update.")
    p.add_argument("--marker-end", default=DEFAULT_MARKER_END, help="Marqueur end pour --update.")

    return p


def main() -> None:
    # Sans args => menu direct
    if len(sys.argv) == 1:
        interactive_menu()
        return

    parser = build_arg_parser()
    args = parser.parse_args()

    if args.menu:
        interactive_menu()
        return

    root = Path(args.path).resolve()
    if not root.exists() or not root.is_dir():
        print(f"Erreur: chemin invalide: {root}", file=sys.stderr)
        sys.exit(1)

    exclude_names = set(split_csv(args.exclude))
    exclude_globs = split_csv(args.exclude_glob)
    include_globs = split_csv(args.include_glob)

    include_tree = not args.no_tree
    include_toc = not args.no_toc

    info = scan_project(
        root=root,
        exclude_names=exclude_names,
        exclude_globs=exclude_globs,
        include_globs=include_globs,
        ignore_hidden=args.ignore_hidden,
        max_file_bytes=args.max_file_bytes,
        max_tree_depth=args.tree_depth,
        max_tree_entries=args.tree_entries,
        entrypoints_limit=args.entrypoints_limit,
        make_tree=include_tree,
    )

    md = render_readme(
        info,
        template=args.template,
        include_toc=include_toc,
        include_tree=include_tree,
        include_badges=args.badges,
        forced_name=args.name.strip() or None,
        forced_desc=args.description if args.description != "" else None,
    )

    out_path = (root / "README.md") if args.write_readme else Path(args.output).resolve()

    try:
        if args.update:
            update_between_markers(
                readme_path=out_path,
                generated_block=md.strip(),
                marker_start=args.marker_start,
                marker_end=args.marker_end,
                overwrite=args.overwrite,
            )
            print(f"README mis à jour: {out_path}")
        else:
            write_output(out_path, md, overwrite=args.overwrite)
            print(f"README généré: {out_path}")

        if args.json_report:
            report_path = Path(args.json_report).resolve()
            report_path.write_text(json.dumps(info_to_jsonable(info), indent=2, ensure_ascii=False), encoding="utf-8")
            print(f"Rapport JSON exporté: {report_path}")

        print(f"Projet: {args.name.strip() or info.name} | Fichiers: {info.file_count} | Taille: {human_bytes(info.total_bytes)}")
        if info.manifests_found:
            print("Manifests:", ", ".join(sorted(info.manifests_found.keys())))
        if info.ci:
            print("CI:", ", ".join(info.ci))
        if info.docker:
            print("Docker: détecté")

    except FileExistsError as e:
        print(f"Erreur: {e}", file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
