import io

import pytest
from test_api import ROOM, ROOM_TEXT, baseline_items, client, good_llm

from interior_agent.baseline import STANDARD_REQUEST, generate_baseline
from interior_agent.catalog import CATALOG, PlacedItem
from interior_agent.export import (build_details, build_text, changes_since_first, closest_gaps, item_size,
                                   size_text)

FIRST = generate_baseline(ROOM, STANDARD_REQUEST).items


def moved(items, item_id="desk1", dx=1.0, rotation=None):
    out = []
    for i in items:
        if i.id == item_id:
            i = i.model_copy(update={"x": i.x + dx, **({"rotation": rotation} if rotation is not None else {})})
        out.append(i)
    return out


# ---------- the Details text ----------

def test_sizes_swap_when_turned():
    desk = PlacedItem(id="d", type="team_desk", x=10, y=10, rotation=0)
    assert size_text(desk) == "4.5 x 2.5 ft"
    assert size_text(desk.model_copy(update={"rotation": 90})) == "2.5 x 4.5 ft"
    assert item_size(desk.model_copy(update={"rotation": 270})) == (2.5, 4.5)


def test_no_changes_says_so():
    assert changes_since_first(FIRST, FIRST) == ["Nothing has changed since the first version."]


def test_moves_rotations_adds_and_removals_are_listed():
    now = moved(FIRST, "desk1", 1.0, 90)[:-1]            # moved + turned desk1, removed the last item
    now = now + [PlacedItem(id="sofa1", type="sofa", x=20, y=20, rotation=0)]
    text = " ".join(changes_since_first(FIRST, now))
    assert "desk1 was moved" in text and "desk1 was turned from 0 to 90" in text
    assert f"{FIRST[-1].id} " in text and "was removed" in text
    assert "sofa1 (Sofa) was added" in text


def test_missing_first_version_is_stated_not_guessed():
    assert "not supplied" in changes_since_first(None, FIRST)[0]


def test_details_list_every_item_with_its_size_and_the_gaps_come_from_shapely():
    lines = "\n".join(build_details(ROOM, FIRST, FIRST))
    for item in FIRST:
        assert item.id in lines and size_text(item) in lines
    from interior_agent.catalog import footprint
    a, b = FIRST[0], FIRST[1]
    assert f"{footprint(a).distance(footprint(b)):.1f} ft" in "\n".join(closest_gaps([a, b]))


def test_details_report_a_broken_layout_honestly():
    items = moved(FIRST, "desk1", 0.0)
    items = [i if i.id != "desk1" else i.model_copy(update={"x": next(o for o in FIRST if o.id == "desk2").x,
                                                            "y": next(o for o in FIRST if o.id == "desk2").y}) for i in items]
    assert "problem(s)" in "\n".join(build_details(ROOM, items, FIRST))


def test_text_warns_when_the_explanation_is_for_the_first_layout():
    edited = build_text(ROOM, moved(FIRST), FIRST, "Desks are in rows.")
    assert "Desks are in rows." in edited and "written for the first layout" in edited
    untouched = build_text(ROOM, FIRST, FIRST, "Desks are in rows.")
    assert "written for the first layout" not in untouched


# ---------- POST /layout/export ----------

def export(tmp_path, fmt, items=None, **extra):
    body = {"room_json": ROOM_TEXT, "items": items or baseline_items(), "format": fmt,
            "original_items": baseline_items(), "explanation": "Desks are in rows near the windows.", **extra}
    return client(good_llm(), tmp_path).post("/layout/export", json=body)


def test_txt_export(tmp_path):
    r = export(tmp_path, "txt")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/plain")
    assert 'filename="layout.txt"' in r.headers["content-disposition"]
    assert "Desks are in rows near the windows." in r.text and "DETAILS" in r.text and "Checker result: PASS" in r.text


def test_svg_export_has_drawing_sizes_and_text(tmp_path):
    r = export(tmp_path, "svg")
    assert r.status_code == 200 and r.headers["content-type"] == "image/svg+xml"
    assert "<svg" in r.text and "4.5" in r.text and "DETAILS" in r.text and "Desks are in rows" in r.text


def test_pdf_export_lists_every_item_with_its_size(tmp_path):
    r = export(tmp_path, "pdf")
    assert r.status_code == 200 and r.content.startswith(b"%PDF") and r.headers["content-type"] == "application/pdf"
    pypdf = pytest.importorskip("pypdf")
    reader = pypdf.PdfReader(io.BytesIO(r.content))
    assert len(reader.pages) >= 2
    text = "\n".join(p.extract_text() for p in reader.pages)
    for item in FIRST:
        assert item.id in text
    assert "4.5 x 2.5 ft" in text and "Desks are in rows" in text


def test_export_after_dragging_shows_the_new_layout(tmp_path):
    items = [i.model_dump() for i in moved(FIRST, "desk1", 1.0)]
    text = export(tmp_path, "txt", items=items).text
    assert "desk1 was moved from" in text and "written for the first layout" in text


def test_export_rejects_bad_requests_in_plain_sentences(tmp_path):
    assert export(tmp_path, "docx").json()["errors"][0].startswith("The format must be one of")
    empty = client(good_llm(), tmp_path).post("/layout/export", json={"room_json": ROOM_TEXT, "items": [], "format": "pdf"})
    assert empty.status_code == 400 and "no items" in empty.json()["errors"][0]
    bad = client(good_llm(), tmp_path).post("/layout/export", json={"room_json": "", "items": baseline_items(), "format": "pdf"})
    assert bad.status_code == 400
