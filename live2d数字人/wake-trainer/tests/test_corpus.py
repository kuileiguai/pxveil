"""The vendored corpus must not drift silently from its source.

`_corpus.py` is a byte-for-byte copy of avatar-chat's dataset pipeline with one
import rewritten. When someone edits the original, this test says so instead of
letting the two machines diverge.
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

import wake_trainer

STAMP = re.compile(r"source sha256:([0-9a-f]{16})")


def _vendored() -> Path:
    return Path(wake_trainer.__file__).parent / "_corpus.py"


def test_stamp_is_present() -> None:
    assert STAMP.search(_vendored().read_text(encoding="utf-8")), "文件头缺少源哈希"


def test_matches_source_when_available() -> None:
    source = Path(__file__).resolve().parents[2] / "avatar-chat" / "server" / "dataset.py"
    if not source.is_file():
        import pytest

        pytest.skip("原仓库不在这台机器上")
    digest = hashlib.sha256(source.read_text(encoding="utf-8").encode("utf-8")).hexdigest()[:16]
    stamp = STAMP.search(_vendored().read_text(encoding="utf-8")).group(1)
    assert digest == stamp, (
        "avatar-chat/server/dataset.py 改过了，_corpus.py 需要重新同步："
        "重新生成并更新文件头哈希"
    )