from pathlib import Path
import re


def test_alembic_revision_ids_fit_version_table_column():
    for migration in Path("alembic/versions").glob("*.py"):
        content = migration.read_text(encoding="utf-8")
        for name in ("revision", "down_revision"):
            match = re.search(rf'^{name} = "([^"]+)"$', content, re.MULTILINE)
            if match and match.group(1) != "None":
                assert len(match.group(1)) <= 32, f"{migration} {name} is too long"
