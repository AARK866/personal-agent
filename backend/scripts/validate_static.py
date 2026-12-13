"""Dependency-free static validation for the Personal Agent repository."""
from __future__ import annotations
import ast
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"

def main() -> int:
    errors: list[str] = []
    py_files = list(BACKEND.rglob("*.py"))
    for path in py_files:
        if "__pycache__" in path.parts:
            continue
        try:
            ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        except SyntaxError as exc:
            errors.append(f"Python syntax: {path.relative_to(ROOT)}:{exc.lineno}: {exc.msg}")

    try:
        project = tomllib.loads((BACKEND / "pyproject.toml").read_text(encoding="utf-8"))
        if not project.get("project", {}).get("dependencies"):
            errors.append("pyproject.toml: project dependencies are missing")
    except Exception as exc:
        errors.append(f"pyproject.toml: {exc}")

    revisions: dict[str, str | None] = {}
    for path in sorted((BACKEND / "migrations" / "versions").glob("*.py")):
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            values = {}
            for node in tree.body:
                if isinstance(node, (ast.Assign, ast.AnnAssign)):
                    targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                    value = node.value
                    for target in targets:
                        if isinstance(target, ast.Name) and target.id in {"revision", "down_revision"}:
                            try:
                                values[target.id] = ast.literal_eval(value)
                            except Exception:
                                pass
            if values.get("revision"):
                revisions[str(values["revision"])] = values.get("down_revision")
        except Exception as exc:
            errors.append(f"Migration parse: {path.name}: {exc}")

    roots = [revision for revision, parent in revisions.items() if parent is None]
    if len(roots) != 1:
        errors.append(f"Migration chain: expected one root, found {roots}")
    for revision, parent in revisions.items():
        if parent is not None and parent not in revisions:
            errors.append(f"Migration chain: {revision} references missing parent {parent}")

    required = [
        ROOT / "docker-compose.yml",
        ROOT / "frontend" / "Dockerfile",
        ROOT / "backend" / "Dockerfile",
        ROOT / "docs" / "P2-P7-完整功能实现手册.md",
    ]
    for path in required:
        if not path.exists():
            errors.append(f"Missing required file: {path.relative_to(ROOT)}")

    if errors:
        print("STATIC VALIDATION: FAIL")
        print("\n".join(f"- {item}" for item in errors))
        return 1

    print("STATIC VALIDATION: PASS")
    print(f"Python files parsed: {len(py_files)}")
    chain = []
    current = roots[0]
    while current:
        chain.append(current)
        current = next((revision for revision, parent in revisions.items() if parent == current), None)
    print(f"Alembic revisions: {' -> '.join(chain)}")
    print("Project TOML: valid")
    print("Required deployment/docs files: present")
    print("Note: this does not replace dependency installation, DB migration, Docker build, or live integration tests.")
    return 0

if __name__ == "__main__":
    sys.exit(main())
