import subprocess

import pytest

from persistence import versions


def test_env_first(monkeypatch):
    monkeypatch.setenv("KNOWLEDGE_VERSION", "a5c17aa")
    monkeypatch.setattr(versions, "_git", lambda *args: pytest.fail("设了环境变量就不该问 git"))
    assert versions.knowledge_version() == "a5c17aa"


@pytest.mark.parametrize(
    "status, expect",
    [
        ("", "a5c17aa"),
        ("M knowledge/products/northwind.yaml", "a5c17aa-dirty"),
    ],
)
def test_from_git(monkeypatch, status, expect):
    monkeypatch.delenv("KNOWLEDGE_VERSION", raising=False)
    answers = {"rev-parse": "a5c17aa", "status": status}
    monkeypatch.setattr(versions, "_git", lambda *args: answers[args[0]])
    assert versions.knowledge_version() == expect


@pytest.mark.parametrize("error", [FileNotFoundError("git"), subprocess.CalledProcessError(128, ["git"])])
def test_no_git(monkeypatch, error):
    monkeypatch.delenv("KNOWLEDGE_VERSION", raising=False)

    def broken(*args):
        raise error

    monkeypatch.setattr(versions, "_git", broken)
    with pytest.raises(RuntimeError, match="cannot determine the knowledge version"):
        versions.knowledge_version()


def test_real_repo(monkeypatch):
    monkeypatch.delenv("KNOWLEDGE_VERSION", raising=False)
    head, _, dirty = versions.knowledge_version().partition("-")
    int(head, 16)
    assert dirty in ("", "dirty")
