# -*- coding: utf-8 -*-
from src.version import describe_version, read_git_version


def make_repo(tmp_path, head, ref=None, packed=None):
    git = tmp_path / ".git"
    (git / "refs" / "heads").mkdir(parents=True)
    (git / "HEAD").write_text(head, encoding="utf-8")
    if ref:
        path = git / ref
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(packed or "a" * 40, encoding="utf-8")


def test_reads_branch_and_short_commit(tmp_path):
    make_repo(
        tmp_path,
        "ref: refs/heads/main",
        ref="refs/heads/main",
        packed="1234567890abcdef1234567890abcdef12345678",
    )
    assert read_git_version(tmp_path) == "main@1234567"
    assert describe_version(tmp_path) == "commit main@1234567"


def test_reads_detached_head(tmp_path):
    make_repo(
        tmp_path,
        "abcdef1234567890abcdef1234567890abcdef12",
    )
    assert read_git_version(tmp_path) == "abcdef1"


def test_reads_packed_ref(tmp_path):
    git = tmp_path / ".git"
    (git / "refs").mkdir(parents=True)
    (git / "HEAD").write_text("ref: refs/heads/main", encoding="utf-8")
    (git / "packed-refs").write_text(
        "# pack-refs with: peeled fully-peeled sorted\n"
        "fedcba9876543210fedcba9876543210fedcba98 refs/heads/main\n",
        encoding="utf-8",
    )
    assert read_git_version(tmp_path) == "main@fedcba9"


def test_unknown_without_git(tmp_path):
    assert read_git_version(tmp_path) == "unknown"
    assert describe_version(tmp_path) == "commit 未知"
