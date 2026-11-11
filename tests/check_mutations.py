"""Run three targeted mutation checks: python tests/check_mutations.py.

Only temporary edits to explicitly named server files are made. Every edit is
restored byte for byte, including when pytest fails or the runner is interrupted.
This is a manual acceptance check, separate from the regular pytest suite.
"""

import os
from pathlib import Path
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
CASES = [
    ("server/ingest.py", 'if ext not in {"txt", "md", "markdown", "text"}:',
     'if False and ext not in {"txt", "md", "markdown", "text"}:',
     "tests/test_ingest.py::test_unsupported_extension"),
    ("server/store.py", "UPDATE cards SET data=?,user_edited=1,updated_at=? WHERE id=?",
     "UPDATE cards SET data=?,user_edited=0,updated_at=? WHERE id=?",
     "tests/test_store.py::test_patch_cannot_change_identity_or_provenance"),
    ("server/pipeline/runner.py", 'and quote in ch["content"]:', 'and True:',
     "tests/test_pipeline.py::test_fabricated_quote_is_not_evidence"),
]


def main():
    for relative, before, after, test in CASES:
        path = (ROOT / relative).resolve()
        if not path.is_relative_to(ROOT):
            raise RuntimeError("Mutation target must stay inside the workspace")
        original = path.read_bytes()
        needle = before.encode("utf-8")
        if original.count(needle) != 1:
            raise RuntimeError(f"Expected exactly one mutation target in {relative}")
        try:
            path.write_bytes(original.replace(needle, after.encode("utf-8"), 1))
            result = subprocess.run(
                [sys.executable, "-B", "-m", "pytest", "-q", test], cwd=ROOT,
                env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
                capture_output=True, text=True, encoding="utf-8", errors="replace",
            )
        finally:
            path.write_bytes(original)
        # Exit 1 alone can also mean startup errors. Require assertion evidence
        # and the exact selected test's FAILED line, never count those as kills.
        asserted = "AssertionError" in result.stdout or "DID NOT RAISE" in result.stdout
        if result.returncode != 1 or not asserted or f"FAILED {test}" not in result.stdout:
            print(result.stdout)
            print(result.stderr, file=sys.stderr)
            raise RuntimeError(f"Mutation was not caught by {test}")
        print(f"Caught mutation: {relative} -> {test}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
