"""Repo scan → run recipe (atlas #304, epic #302).

Deterministic detection of *how to build/run* an attached repo from its files — the ~80% that's
free and instant. The LLM gap-fill (for ambiguous/uncommon repos) layers on top later via
``structured_output``; this module owns the deterministic core and always emits a ``confidence`` +
``notes`` so the UI can gate on a user confirm (docs/attach-existing-repo-builder-plan.md §6).

Input is a ``{repo_relative_path: content}`` map of the *relevant* files (manifests, lockfiles,
.env.example, prisma schema, run contracts). Pure + side-effect-free → exhaustively unit-testable.
"""

from __future__ import annotations

import json
import re
from typing import Optional

from ..schemas.run_recipe import DatabaseSpec, EnvSpec, RunRecipe

# JS framework dep → (project_type, default dev port, framework dev binary).
_JS_FRAMEWORKS: dict[str, tuple[str, int, str]] = {
    "next": ("nextjs", 3000, "next dev"),
    "@remix-run/dev": ("node", 3000, "remix dev"),
    "astro": ("node", 4321, "astro dev"),
    "vite": ("node", 5173, "vite"),
    "react-scripts": ("node", 3000, "react-scripts start"),
    "@angular/cli": ("node", 4200, "ng serve"),
    "nuxt": ("node", 3000, "nuxt dev"),
}

# Common monorepo app roots, preferred in order when there's no root package.json.
_APP_DIR_PREFS = ("apps/web", "apps/app", "web", "frontend", "client", "packages/web")


def _get(files: dict[str, str], subdir: str, name: str) -> Optional[str]:
    """Fetch a file's content by name, trying the app subdir first then the repo root."""
    if subdir and subdir != ".":
        v = files.get(f"{subdir}/{name}")
        if v is not None:
            return v
    return files.get(name)


def _has(files: dict[str, str], subdir: str, name: str) -> bool:
    return _get(files, subdir, name) is not None


def _find_primary_package_json(files: dict[str, str]) -> tuple[Optional[str], Optional[str]]:
    """Locate the primary Node app: prefer root, then a known app dir, then a lone package.json."""
    if "package.json" in files:
        root = files["package.json"]
        # A workspaces root with no runnable "dev"/"start" → look into an app dir instead.
        try:
            pkg = json.loads(root)
            scripts = pkg.get("scripts") or {}
            if ("workspaces" in pkg or "turbo" in (pkg.get("devDependencies") or {})) and not (
                "dev" in scripts or "start" in scripts
            ):
                for pref in _APP_DIR_PREFS:
                    if f"{pref}/package.json" in files:
                        return pref, files[f"{pref}/package.json"]
        except (json.JSONDecodeError, TypeError):
            pass
        return ".", root
    for pref in _APP_DIR_PREFS:
        if f"{pref}/package.json" in files:
            return pref, files[f"{pref}/package.json"]
    candidates = [p for p in files if p.endswith("/package.json")]
    if len(candidates) == 1:
        p = candidates[0]
        return p[: -len("/package.json")], files[p]
    return None, None


def _detect_pm(files: dict[str, str], subdir: str) -> str:
    for lock, pm in (("pnpm-lock.yaml", "pnpm"), ("yarn.lock", "yarn"), ("bun.lockb", "bun"),
                     ("package-lock.json", "npm")):
        if _has(files, subdir, lock) or lock in files:
            return pm
    return "npm"


def _node_version(files: dict[str, str], subdir: str, pkg: dict) -> str:
    nvmrc = _get(files, subdir, ".nvmrc")
    if nvmrc:
        m = re.search(r"(\d+)", nvmrc)
        if m:
            return m.group(1)
    eng = ((pkg.get("engines") or {}).get("node")) if isinstance(pkg.get("engines"), dict) else None
    if eng:
        m = re.search(r"(\d+)", str(eng))
        if m:
            return m.group(1)
    return "20"


def _env_keys(files: dict[str, str], subdir: str) -> list[str]:
    for name in (".env.example", ".env.sample", ".env.template"):
        raw = _get(files, subdir, name)
        if raw:
            keys = []
            for line in raw.splitlines():
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key = line.split("=", 1)[0].strip()
                if key.startswith("export "):
                    key = key[len("export "):].strip()
                if key:
                    keys.append(key)
            return keys
    return []


def _detect_db(files: dict[str, str], subdir: str, env: EnvSpec, pm: str) -> DatabaseSpec:
    has_prisma = _has(files, subdir, "prisma/schema.prisma") or any(
        p.endswith("prisma/schema.prisma") for p in files
    )
    needs = has_prisma or ("DATABASE_URL" in env.required)
    if not needs:
        return DatabaseSpec()
    migrate = "npx prisma migrate deploy" if has_prisma else None
    return DatabaseSpec(needed=True, provider="neon", migrate=migrate)


def _pm_run(pm: str, script: str) -> str:
    # `<pm> run <script>` is valid for npm/pnpm/yarn/bun.
    return f"{pm} run {script}"


def _flag_run_contracts(files: dict[str, str], notes: list[str]) -> None:
    for marker, label in (("Dockerfile", "Dockerfile"), ("docker-compose.yml", "docker-compose"),
                          ("docker-compose.yaml", "docker-compose"),
                          (".devcontainer/devcontainer.json", "devcontainer")):
        if marker in files:
            notes.append(f"repo has {label} — may be the intended way to run it (not used in P1)")


def _node_recipe(files: dict[str, str], subdir: str, pkg_raw: str, notes: list[str]) -> RunRecipe:
    try:
        pkg = json.loads(pkg_raw)
    except (json.JSONDecodeError, TypeError):
        return RunRecipe(project_type="node", subdir=subdir, confidence=0.2,
                         notes=notes + ["package.json present but unparseable — set commands manually"])

    deps = {**(pkg.get("dependencies") or {}), **(pkg.get("devDependencies") or {})}
    scripts = pkg.get("scripts") or {}

    project_type, port, framework_dev = "node", 3000, None
    for dep, (pt, p, dev) in _JS_FRAMEWORKS.items():
        if dep in deps:
            project_type, port, framework_dev = pt, p, dev
            break

    pm = _detect_pm(files, subdir)
    install = f"{pm} install"
    build = _pm_run(pm, "build") if "build" in scripts else None

    if "dev" in scripts:
        dev = _pm_run(pm, "dev")
    elif "start" in scripts:
        dev = _pm_run(pm, "start")
    elif framework_dev:
        dev = f"npx {framework_dev}"
    else:
        dev = None
        notes.append("no dev/start script found — set the dev command manually")

    if "vite" in deps and dev and "--host" not in dev:
        notes.append("Vite dev server needs --host to bind 0.0.0.0 (append `-- --host 0.0.0.0`)")

    env = EnvSpec(required=_env_keys(files, subdir))
    database = _detect_db(files, subdir, env, pm)
    runtimes = [f"node@{_node_version(files, subdir, pkg)}"]

    # Confidence: recognized framework + a dev command is a strong signal.
    if framework_dev and dev:
        confidence = 0.9
    elif dev:
        confidence = 0.7
    else:
        confidence = 0.4

    return RunRecipe(project_type=project_type, runtimes=runtimes, subdir=subdir,
                     package_manager=pm, install=install, build=build, dev=dev, port=port,
                     env=env, database=database, confidence=confidence, notes=notes)


def _python_recipe(files: dict[str, str], notes: list[str]) -> RunRecipe:
    deps_blob = (files.get("requirements.txt") or "") + "\n" + (files.get("pyproject.toml") or "")
    low = deps_blob.lower()
    env = EnvSpec(required=_env_keys(files, ".", ))
    database = DatabaseSpec(needed="DATABASE_URL" in env.required, provider="neon" if "DATABASE_URL" in env.required else None,
                            migrate="python manage.py migrate" if "django" in low else (
                                "alembic upgrade head" if ("alembic" in low or "alembic.ini" in files) else None))
    if "django" in low or "manage.py" in files:
        dev, port, conf = "python manage.py runserver 0.0.0.0:8000", 8000, 0.8
    elif "fastapi" in low or "uvicorn" in low:
        dev, port, conf = "python -m uvicorn app.main:app --host 0.0.0.0 --port 3000", 3000, 0.6
        notes.append("FastAPI/uvicorn guessed — confirm the app import path (app.main:app)")
    elif "flask" in low:
        dev, port, conf = "flask run --host 0.0.0.0 --port 3000", 3000, 0.6
    else:
        dev, port, conf = None, 3000, 0.35
        notes.append("Python app — could not infer the dev command; set it manually")
    install = "pip install -r requirements.txt" if "requirements.txt" in files else "pip install -e ."
    return RunRecipe(project_type="python", runtimes=["python@3.12"], install=install, dev=dev,
                     port=port, env=env, database=database, confidence=conf, notes=notes)


def _java_recipe(files: dict[str, str], notes: list[str]) -> RunRecipe:
    gradle = "build.gradle" in files or "build.gradle.kts" in files
    install = "./gradlew build -x test" if gradle else "./mvnw -q -DskipTests package"
    dev = "./gradlew bootRun" if gradle else "./mvnw spring-boot:run"
    env = EnvSpec(required=_env_keys(files, "."))
    notes.append("Spring Boot default port is 8080 unless overridden (server.port)")
    return RunRecipe(project_type="java-spring-boot", runtimes=["java@21"], install=install,
                     dev=dev, port=8080, env=env,
                     database=DatabaseSpec(needed="DATABASE_URL" in env.required,
                                           provider="neon" if "DATABASE_URL" in env.required else None),
                     confidence=0.55, notes=notes)


def detect_recipe(files: dict[str, str]) -> RunRecipe:
    """Detect a run recipe from a repo's relevant files. Never raises; low confidence ⇒ confirm."""
    notes: list[str] = []
    _flag_run_contracts(files, notes)

    subdir, pkg_raw = _find_primary_package_json(files)
    if pkg_raw is not None:
        return _node_recipe(files, subdir or ".", pkg_raw, notes)

    if "requirements.txt" in files or "pyproject.toml" in files or "manage.py" in files:
        return _python_recipe(files, notes)

    if "pom.xml" in files or "build.gradle" in files or "build.gradle.kts" in files:
        return _java_recipe(files, notes)

    return RunRecipe(project_type="other", confidence=0.1,
                     notes=notes + ["could not detect a known stack — provide install/dev/port manually"])
