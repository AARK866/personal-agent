from pathlib import Path

from scripts.validate_static import validate_migration_chain


BACKEND_ROOT = Path(__file__).resolve().parents[1]
VERSIONS_DIR = BACKEND_ROOT / "migrations" / "versions"


def _write_revision(path: Path, revision: str, down_revision: str | None) -> None:
    path.write_text(
        f'revision = "{revision}"\ndown_revision = {down_revision!r}\n',
        encoding="utf-8",
    )


def test_project_migration_chain_has_one_linear_head():
    errors, chain = validate_migration_chain(VERSIONS_DIR)

    assert errors == []
    assert chain == [
        "0001_initial",
        "0002_p0_p1_identity",
        "0003_p2_p7_enterprise",
        "0004_role_tenant_unique",
    ]


def test_migration_validator_detects_missing_parent(tmp_path):
    _write_revision(tmp_path / "001_root.py", "root", None)
    _write_revision(tmp_path / "002_child.py", "child", "not_found")

    errors, _ = validate_migration_chain(tmp_path)

    assert any("references missing parent not_found" in error for error in errors)
    assert any("disconnected revisions" in error for error in errors)


def test_migration_validator_detects_duplicate_revision_ids(tmp_path):
    _write_revision(tmp_path / "001_first.py", "same_revision", None)
    _write_revision(tmp_path / "002_second.py", "same_revision", None)

    errors, _ = validate_migration_chain(tmp_path)

    assert any("duplicate revision id same_revision" in error for error in errors)


def test_migration_validator_detects_cycles(tmp_path):
    _write_revision(tmp_path / "001_a.py", "a", "b")
    _write_revision(tmp_path / "002_b.py", "b", "a")

    errors, _ = validate_migration_chain(tmp_path)

    assert any("cycle detected" in error for error in errors)


def test_migration_validator_detects_multiple_heads(tmp_path):
    _write_revision(tmp_path / "001_root.py", "root", None)
    _write_revision(tmp_path / "002_left.py", "left", "root")
    _write_revision(tmp_path / "003_right.py", "right", "root")

    errors, _ = validate_migration_chain(tmp_path)

    assert any("expected one head" in error for error in errors)
