"""Dependency-free static validation for the Personal Agent repository."""
from __future__ import annotations

import ast
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"


def _literal_assignments(path: Path) -> dict[str, object]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    values: dict[str, object] = {}
    for node in tree.body:
        if isinstance(node, ast.Assign):
            targets = node.targets
        elif isinstance(node, ast.AnnAssign):
            targets = [node.target]
        else:
            continue

        for target in targets:
            if not isinstance(target, ast.Name):
                continue
            if target.id not in {"revision", "down_revision"}:
                continue
            try:
                values[target.id] = ast.literal_eval(node.value)
            except (ValueError, TypeError):
                pass
    return values


def validate_migration_chain(versions_dir: Path) -> tuple[list[str], list[str]]:
    """Validate Alembic revision identifiers, parent links, cycles and heads.

    The current project uses a single linear chain. The parser also accepts
    Alembic merge revisions with tuple/list parents so future branch merges are
    reported accurately rather than silently misread.
    """
    errors: list[str] = []
    revisions: dict[str, tuple[str, ...]] = {}

    for path in sorted(versions_dir.glob("*.py")):
        if path.name == "__init__.py":
            continue
        try:
            values = _literal_assignments(path)
        except Exception as exc:
            errors.append(f"Migration parse: {path.name}: {exc}")
            continue

        revision = values.get("revision")
        parent_value = values.get("down_revision")
        if not isinstance(revision, str) or not revision:
            errors.append(f"Migration metadata: {path.name} has no string revision")
            continue

        if parent_value is None:
            parents: tuple[str, ...] = ()
        elif isinstance(parent_value, str):
            parents = (parent_value,)
        elif isinstance(parent_value, (tuple, list)) and all(
            isinstance(parent, str) and parent for parent in parent_value
        ):
            parents = tuple(parent_value)
        else:
            errors.append(f"Migration metadata: {path.name} has invalid down_revision")
            continue

        if revision in revisions:
            errors.append(f"Migration chain: duplicate revision id {revision}")
            continue
        revisions[revision] = parents

    if not revisions:
        return errors + ["Migration chain: no revision files found"], []

    for revision, parents in revisions.items():
        for parent in parents:
            if parent not in revisions:
                errors.append(
                    f"Migration chain: {revision} references missing parent {parent}"
                )

    roots = [revision for revision, parents in revisions.items() if not parents]
    if len(roots) != 1:
        errors.append(f"Migration chain: expected one root, found {roots}")

    parent_ids = {parent for parents in revisions.values() for parent in parents}
    heads = [revision for revision in revisions if revision not in parent_ids]
    if len(heads) != 1:
        errors.append(f"Migration chain: expected one head, found {heads}")

    # Detect cycles using depth-first traversal over parent links.
    visiting: set[str] = set()
    visited: set[str] = set()

    def visit(revision: str) -> None:
        if revision in visiting:
            errors.append(f"Migration chain: cycle detected at {revision}")
            return
        if revision in visited:
            return
        visiting.add(revision)
        for parent in revisions.get(revision, ()):
            if parent in revisions:
                visit(parent)
        visiting.remove(revision)
        visited.add(revision)

    for revision in revisions:
        visit(revision)

    # Every revision must be connected to the sole root.
    if len(roots) == 1:
        reachable: set[str] = set()

        def walk_children(revision: str) -> None:
            if revision in reachable:
                return
            reachable.add(revision)
            for child, parents in revisions.items():
                if revision in parents:
                    walk_children(child)

        walk_children(roots[0])
        disconnected = sorted(set(revisions) - reachable)
        if disconnected:
            errors.append(f"Migration chain: disconnected revisions {disconnected}")

    chain: list[str] = []
    if len(roots) == 1 and len(heads) == 1 and not errors:
        current = roots[0]
        while current not in chain:
            chain.append(current)
            children = [
                revision
                for revision, parents in revisions.items()
                if current in parents
            ]
            if not children:
                break
            if len(children) != 1:
                chain = []
                break
            current = children[0]

    return errors, chain


def main() -> int:
    errors: list[str] = []
    py_files = list(BACKEND.rglob("*.py"))
    for path in py_files:
        if "__pycache__" in path.parts:
            continue
        try:
            ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        except SyntaxError as exc:
            errors.append(
                f"Python syntax: {path.relative_to(ROOT)}:{exc.lineno}: {exc.msg}"
            )

    try:
        project = tomllib.loads(
            (BACKEND / "pyproject.toml").read_text(encoding="utf-8")
        )
        if not project.get("project", {}).get("dependencies"):
            errors.append("pyproject.toml: project dependencies are missing")
    except Exception as exc:
        errors.append(f"pyproject.toml: {exc}")

    migration_errors, chain = validate_migration_chain(
        BACKEND / "migrations" / "versions"
    )
    errors.extend(migration_errors)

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
    print(f"Alembic revisions: {' -> '.join(chain)}")
    print("Project TOML: valid")
    print("Required deployment/docs files: present")
    print(
        "Note: this does not replace dependency installation, DB migration, "
        "Docker build, or live integration tests."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
