"""Tests for the run-recipe scan detector (atlas #304, epic #302).

Fixture repos (path→content maps of the *relevant* files) → expected recipe. Node/Next is the P1
priority and is asserted tightly; python/java/other are asserted at the shape level.
"""

import json

from app.services.repo_scan import detect_recipe


def _pkg(**kw) -> str:
    return json.dumps(kw)


# --- Node / Next.js (P1 priority) ---

def test_nextjs_pnpm():
    files = {
        "package.json": _pkg(dependencies={"next": "14.0.0", "react": "18"},
                             scripts={"dev": "next dev", "build": "next build"}),
        "pnpm-lock.yaml": "lockfileVersion: 6.0",
        ".nvmrc": "20",
        ".env.example": "DATABASE_URL=\nSTRIPE_KEY=\n# a comment\nNEXT_PUBLIC_URL=http://x\n",
    }
    r = detect_recipe(files)
    assert r.project_type == "nextjs"
    assert r.port == 3000
    assert r.package_manager == "pnpm"
    assert r.install == "pnpm install"
    assert r.dev == "pnpm run dev"
    assert r.build == "pnpm run build"
    assert r.runtimes == ["node@20"]
    assert r.confidence == 0.9
    assert set(r.env.required) == {"DATABASE_URL", "STRIPE_KEY", "NEXT_PUBLIC_URL"}
    assert r.database.needed is True and r.database.provider == "neon"


def test_vite_npm_notes_host():
    files = {
        "package.json": _pkg(devDependencies={"vite": "5"}, scripts={"dev": "vite"}),
        "package-lock.json": "{}",
    }
    r = detect_recipe(files)
    assert r.project_type == "node"
    assert r.port == 5173
    assert r.package_manager == "npm"
    assert r.dev == "npm run dev"
    assert any("Vite" in n for n in r.notes)


def test_cra_react_scripts():
    files = {"package.json": _pkg(dependencies={"react-scripts": "5"}, scripts={"start": "react-scripts start"})}
    r = detect_recipe(files)
    assert r.project_type == "node"
    assert r.port == 3000
    assert r.dev == "npm run start"  # no "dev" script → falls back to "start"


def test_node_no_dev_script_uses_framework_bin():
    files = {"package.json": _pkg(dependencies={"next": "14"}, scripts={"build": "next build"})}
    r = detect_recipe(files)
    assert r.dev == "npx next dev"
    assert r.confidence == 0.9


def test_node_engines_version():
    files = {"package.json": _pkg(dependencies={"next": "14"}, scripts={"dev": "next dev"},
                                  engines={"node": ">=18.17"})}
    r = detect_recipe(files)
    assert r.runtimes == ["node@18"]


# --- Monorepo: workspaces root with no dev → detect the app subdir ---

def test_monorepo_app_subdir():
    files = {
        "package.json": _pkg(workspaces=["apps/*"], scripts={"lint": "turbo lint"}),
        "apps/web/package.json": _pkg(dependencies={"next": "14"}, scripts={"dev": "next dev"}),
        "apps/web/.nvmrc": "20",
    }
    r = detect_recipe(files)
    assert r.subdir == "apps/web"
    assert r.project_type == "nextjs"
    assert r.dev == "pnpm run dev" or r.dev == "npm run dev"


def test_prisma_database_migrate():
    files = {
        "package.json": _pkg(dependencies={"next": "14", "@prisma/client": "5"}, scripts={"dev": "next dev"}),
        "prisma/schema.prisma": "generator client {}",
    }
    r = detect_recipe(files)
    assert r.database.needed is True
    assert r.database.migrate == "npx prisma migrate deploy"


# --- Python ---

def test_python_fastapi():
    files = {"requirements.txt": "fastapi==0.110\nuvicorn[standard]==0.27\n",
             ".env.example": "DATABASE_URL=\nSECRET=\n"}
    r = detect_recipe(files)
    assert r.project_type == "python"
    assert r.runtimes == ["python@3.12"]
    assert "uvicorn" in (r.dev or "")
    assert r.database.needed is True


def test_python_django():
    files = {"requirements.txt": "Django==5.0\n", "manage.py": "# django"}
    r = detect_recipe(files)
    assert r.project_type == "python"
    assert r.port == 8000
    assert "manage.py runserver" in (r.dev or "")
    assert r.database.migrate == "python manage.py migrate"


# --- Java ---

def test_java_maven_spring():
    files = {"pom.xml": "<project><artifactId>demo</artifactId></project>"}
    r = detect_recipe(files)
    assert r.project_type == "java-spring-boot"
    assert r.port == 8080
    assert r.dev == "./mvnw spring-boot:run"


def test_java_gradle():
    files = {"build.gradle": "plugins { id 'org.springframework.boot' }"}
    r = detect_recipe(files)
    assert r.project_type == "java-spring-boot"
    assert r.dev == "./gradlew bootRun"


# --- Graceful unknown + run-contract flagging ---

def test_unknown_stack_low_confidence():
    r = detect_recipe({"README.md": "hello"})
    assert r.project_type == "other"
    assert r.confidence <= 0.2
    assert r.dev is None


def test_flags_dockerfile_and_compose():
    files = {"package.json": _pkg(dependencies={"next": "14"}, scripts={"dev": "next dev"}),
             "Dockerfile": "FROM node:20", "docker-compose.yml": "services: {}"}
    r = detect_recipe(files)
    assert any("Dockerfile" in n for n in r.notes)
    assert any("docker-compose" in n for n in r.notes)


def test_env_export_prefix_not_mangled():
    # regression: `export PROVIDER=` must yield PROVIDER, not a char-stripped fragment
    files = {"package.json": _pkg(dependencies={"next": "14"}, scripts={"dev": "next dev"}),
             ".env.example": "export PROVIDER=aws\nexport REGION=us\n"}
    r = detect_recipe(files)
    assert set(r.env.required) == {"PROVIDER", "REGION"}
