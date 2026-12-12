"""Live tests against a running Zotero 10.x.

Skipped by default. Run with:

    ZOTERO_LIVE=1 python -m pytest tests/test_live.py -v

These only read the library; they never write annotations.
"""

import os

import pytest

import zotero_annotate as za

pytestmark = pytest.mark.skipif(
    os.environ.get("ZOTERO_LIVE") != "1",
    reason="set ZOTERO_LIVE=1 and start Zotero 10.x to run live tests",
)


def test_server_id_is_available():
    assert za.server_id()


def test_search_returns_list():
    items = za.find_parent("paper")
    assert isinstance(items, list)
    for item in items:
        assert {"key", "type", "title"} <= set(item)


def test_annotation_stream_is_readable():
    annotations = za.attachment_children("00000000")
    assert isinstance(annotations, list)
