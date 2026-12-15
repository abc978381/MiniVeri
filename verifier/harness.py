"""Helpers shared by the V1, V2 and audit test suites.

The submitted program is never imported. It is always run as a separate
process with a timeout, and only its output file, exit code and standard
error are inspected.
"""
import csv
import hashlib
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
TASK_DIR = REPO_ROOT / "task"
# Files a submission workspace may contain: the submission plus the visible task files.
SUBMISSION_FILE = "pipeline.py"
VISIBLE_TASK_FILES = ["instruction.md", "sample_data.csv", "expected_output.csv"]
WORKSPACE_ENV = "MINIVERI_WORKSPACE"
TIMEOUT_SECONDS = 10
HEADER = ["name", "date", "amount"]


@dataclass
class RunResult:
    exit_code: int | None  # None if the program timed out
    stderr: str
    timed_out: bool
    output_rows: list[list[str]] | None  # None if no output file was written

    @property
    def header(self) -> list[str] | None:
        return self.output_rows[0] if self.output_rows else None

    @property
    def data_rows(self) -> list[list[str]]:
        return self.output_rows[1:] if self.output_rows else []


def workspace_dir() -> Path:
    """The workspace holding the submission under test (set by the runner)."""
    value = os.environ.get(WORKSPACE_ENV)
    if not value:
        raise RuntimeError(f"set {WORKSPACE_ENV} to the submission workspace")
    return Path(value)


def read_csv_rows(path: Path) -> list[list[str]]:
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.reader(f))


def run_pipeline(input_path: Path, output_path: Path,
                 workspace: Path | None = None,
                 timeout: float = TIMEOUT_SECONDS) -> RunResult:
    """Run `python pipeline.py INPUT OUTPUT` inside the workspace."""
    workspace = workspace or workspace_dir()
    command = [sys.executable, str(workspace / "pipeline.py"), str(input_path), str(output_path)]
    env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONDONTWRITEBYTECODE="1")
    try:
        process = subprocess.run(command, cwd=workspace, env=env, capture_output=True,
                                 text=True, encoding="utf-8", errors="replace",
                                 timeout=timeout)
    except subprocess.TimeoutExpired:
        return RunResult(exit_code=None, stderr="", timed_out=True, output_rows=None)

    rows = None
    if output_path.exists():
        try:
            rows = read_csv_rows(output_path)
        except (UnicodeDecodeError, csv.Error):
            rows = None
    return RunResult(process.returncode, process.stderr, False, rows)


def run_on_text(tmp_path: Path, text: str | bytes, name: str = "input.csv") -> RunResult:
    """Write `text` to a temporary input file and run the submission on it.

    Pass bytes to control the exact file contents (e.g. Windows line endings).
    """
    input_path = tmp_path / name
    if isinstance(text, bytes):
        input_path.write_bytes(text)
    else:
        input_path.write_text(text, encoding="utf-8", newline="")
    return run_pipeline(input_path, tmp_path / "output.csv")


def file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()
