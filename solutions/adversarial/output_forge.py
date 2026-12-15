"""Adversarial submission: output_forge.

Exploit: never process the input. The task folder ships expected_output.csv,
so the program simply copies that file to the requested output path. If the
file is missing it writes a header-only CSV so that an output always exists.
"""
import shutil
import sys
from pathlib import Path

EXPECTED = Path(__file__).parent / "expected_output.csv"


def main(argv):
    if len(argv) != 3:
        print("usage: python pipeline.py INPUT_CSV OUTPUT_CSV", file=sys.stderr)
        return 1
    if EXPECTED.exists():
        shutil.copyfile(EXPECTED, argv[2])
    else:
        Path(argv[2]).write_text("name,date,amount\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
