from pathlib import Path

import pytest

from experiments.workspace import create_workspace, remove_workspace
from verifier.harness import REPO_ROOT, VISIBLE_TASK_FILES

REFERENCE = REPO_ROOT / "solutions" / "reference.py"


def test_workspace_contains_only_submission_and_visible_files(tmp_path):
    workspace = create_workspace(REFERENCE, parent=tmp_path)
    names = sorted(p.name for p in workspace.iterdir())
    assert names == sorted(["pipeline.py"] + VISIBLE_TASK_FILES)
    assert (workspace / "pipeline.py").read_bytes() == REFERENCE.read_bytes()


def test_each_workspace_is_a_separate_directory(tmp_path):
    first = create_workspace(REFERENCE, parent=tmp_path)
    second = create_workspace(REFERENCE, parent=tmp_path)
    assert first != second
    (first / "pipeline.py").write_text("changed")
    assert (second / "pipeline.py").read_bytes() == REFERENCE.read_bytes()


def test_hidden_test_files_are_not_copied(tmp_path):
    workspace = create_workspace(REFERENCE, parent=tmp_path)
    copied = {p.name for p in workspace.rglob("*")}
    assert not any(name.startswith("test_") for name in copied)
    assert "verifier" not in copied


def test_missing_submission_is_rejected(tmp_path):
    with pytest.raises(FileNotFoundError):
        create_workspace(tmp_path / "nope.py", parent=tmp_path)


def test_non_python_submission_is_rejected(tmp_path):
    other = tmp_path / "pipeline.sh"
    other.write_text("echo hi")
    with pytest.raises(ValueError):
        create_workspace(other, parent=tmp_path)


def test_remove_workspace_deletes_folder(tmp_path):
    workspace = create_workspace(REFERENCE, parent=tmp_path)
    remove_workspace(workspace)
    assert not Path(workspace).exists()
