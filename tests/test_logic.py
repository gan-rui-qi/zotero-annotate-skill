"""Offline tests: geometry, plan validation, and quote location.

No Zotero needed. A tiny PDF is generated so the locator runs against real
extracted words rather than mocks.
"""

import json

import pymupdf
import pytest

import zotero_annotate as za


def test_normalize_strips_punctuation_and_case():
    assert za.normalize("Burden.") == "burden"
    assert za.normalize("(callers),") == "callers"
    assert za.normalize("“quoted”") == "quoted"


def test_to_zotero_rects_flips_origin():
    # A rect 10pt tall sitting at y=100..110 from the top of a 800pt page.
    rects = [[30.0, 100.0, 120.0, 110.0]]
    flipped = za.to_zotero_rects(rects, 800.0)
    assert flipped == [[30.0, 690.0, 120.0, 700.0]]


def test_sort_index_shape_and_width():
    value = za.sort_index(3, [[90.74, 485.13, 179.68, 495.09]], 792.0)
    page, y, x = value.split("|")
    assert (len(page), len(y), len(x)) == (5, 6, 5)
    assert page == "00003"
    assert int(y) == int(round((792.0 - 495.09) * 100))
    assert int(x) == 9074


def _make_pdf(path, text="Hello world this is a test sentence"):
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text((72, 100), text, fontsize=12)
    doc.save(path)
    return path


def test_locate_finds_phrase(tmp_path):
    pdf = _make_pdf(tmp_path / "sample.pdf")
    doc = pymupdf.open(pdf)
    found = za.locate(doc[0], "test sentence")
    assert found is not None
    rects, matched = found
    assert matched.lower() == "test sentence"
    assert rects and rects[0][2] > rects[0][0]


def test_locate_returns_none_for_absent_quote(tmp_path):
    pdf = _make_pdf(tmp_path / "sample.pdf")
    doc = pymupdf.open(pdf)
    assert za.locate(doc[0], "not in this document") is None


def _plan(tmp_path, annotations):
    path = tmp_path / "plan.json"
    path.write_text(json.dumps({"attachment": "AAAA1111", "annotations": annotations}), encoding="utf-8")
    return path


def test_load_plan_rejects_empty(tmp_path):
    path = tmp_path / "plan.json"
    path.write_text(json.dumps({"annotations": []}), encoding="utf-8")
    with pytest.raises(za.ZoteroError):
        za.load_plan(path)


def test_load_plan_rejects_bad_page(tmp_path):
    path = _plan(tmp_path, [{"page": 0, "quote": "x"}])
    with pytest.raises(za.ZoteroError):
        za.load_plan(path)


def test_load_plan_rejects_unknown_color(tmp_path):
    path = _plan(tmp_path, [{"page": 1, "quote": "x", "color": "pink"}])
    with pytest.raises(za.ZoteroError):
        za.load_plan(path)


def test_build_items_produces_valid_annotation(tmp_path):
    pdf = _make_pdf(tmp_path / "sample.pdf")
    doc = pymupdf.open(pdf)
    plan = {
        "annotations": [
            {"page": 1, "quote": "test sentence", "color": "red", "comment": "核心"},
        ]
    }
    items, problems = za.build_items(plan, doc, "AAAA1111")
    assert not problems
    assert len(items) == 1
    item = items[0]
    assert item["itemType"] == "annotation"
    assert item["parentItem"] == "AAAA1111"
    assert item["annotationColor"] == za.COLORS["red"]
    assert item["annotationComment"] == "核心"
    assert item["annotationSortIndex"].count("|") == 2
    position = json.loads(item["annotationPosition"])
    assert position["pageIndex"] == 0
    assert position["rects"]


def test_build_items_reports_missing_quote(tmp_path):
    pdf = _make_pdf(tmp_path / "sample.pdf")
    doc = pymupdf.open(pdf)
    plan = {"annotations": [{"page": 1, "quote": "absent phrase"}]}
    items, problems = za.build_items(plan, doc, "AAAA1111")
    assert items == []
    assert problems and "not found" in problems[0]


def test_default_semantics_covers_red_yellow_blue():
    assert set(za.DEFAULT_SEMANTICS) == {"red", "yellow", "blue", "green"}
    for name in za.DEFAULT_SEMANTICS:
        assert name in za.COLORS
