from app.ingest import _split, _table_chunks, parse_pdf, render_page


def test_fault_rows_become_one_chunk_each_with_page_and_section(manual_pdf):
    chunks, pages = parse_pdf(str(manual_pdf))
    assert pages == 2
    faults = [c for c in chunks if c.kind == "fault"]
    assert [c.codes for c in faults] == [["F1"], ["F2"], ["F3"]]
    assert all(c.page == 2 and "Faults" in c.section for c in faults)
    assert "short circuit" in faults[0].text


def test_prose_keeps_its_heading_and_page(manual_pdf):
    chunks, _ = parse_pdf(str(manual_pdf))
    text = [c for c in chunks if c.kind == "text" and "clearance" in c.text]
    assert text and text[0].page == 1 and "Installation" in text[0].section


def test_numeric_ids_get_keypad_codes_only_in_error_sections():
    rows = [["ID No.", "Display", "Descriptions"], ["1", "", "Over-current during acceleration"]]
    in_errors = _table_chunks(rows, 5, "Chapter 14 Error Codes", {"1": "ocA"})
    assert in_errors[0].codes == ["1", "ocA"] and "ocA" in in_errors[0].text
    in_warnings = _table_chunks(rows, 5, "Chapter 13 Warning Codes", {"1": "ocA"})
    assert in_warnings[0].codes == ["1"]


def test_split_respects_limit():
    parts = _split(["word " * 600, "short line"], limit=500)
    assert all(len(p) <= 700 for p in parts) and len(parts) > 3


def test_render_page_returns_png(manual_pdf):
    assert render_page(str(manual_pdf), 2)[:4] == b"\x89PNG"
