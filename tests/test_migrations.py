from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory


def test_all_alembic_revision_ids_fit_version_num_column():
    repository_root = Path(__file__).resolve().parents[1]
    config = Config(str(repository_root / "alembic.ini"))
    scripts = ScriptDirectory.from_config(config)
    revisions = list(scripts.walk_revisions())

    assert revisions
    assert all(len(revision.revision) <= 32 for revision in revisions)
    assert revisions[0].revision == "0010_public_ai_budget"
