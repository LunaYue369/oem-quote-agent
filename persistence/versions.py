"""Knowledge version stamped on every quote: the git commit, which pins code and knowledge files together."""

import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def knowledge_version() -> str:
    """Return the current knowledge version."""
    env = os.environ.get("KNOWLEDGE_VERSION")
    if env:
        return env

    try:
        head = _git("rev-parse", "--short", "HEAD")
        dirty = _git("status", "--porcelain", "--untracked-files=no")
    except (OSError, subprocess.CalledProcessError) as e:
        said = (getattr(e, "stderr", "") or "").strip()
        raise RuntimeError(f"cannot determine the knowledge version: KNOWLEDGE_VERSION is not set and git failed ({e}){said}") from e
    return f"{head}-dirty" if dirty else head


def _git(*args: str) -> str:
    """Run a git command at the repository root and return its trimmed output."""
    out = subprocess.run(
        ["git", "-c", f"safe.directory={ROOT.as_posix()}", *args], cwd=ROOT, capture_output=True, text=True, check=True
    )
    return out.stdout.strip()
