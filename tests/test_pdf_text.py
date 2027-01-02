from __future__ import annotations

import random
import zlib
from io import BytesIO

import pytest
from hypothesis import example, given
from hypothesis import strategies as st
from pypdf import PdfReader, PdfWriter

import lab_report
import pdf_text

PERSON = {"name": "Alice Rivera", "date_of_birth": "1982-06-14"}


def _stream(entries: str, content: bytes) -> bytes:
    return f"<< {entries} /Length {len(content)} >>\nstream\n".encode() + content + b"\nendstream"


def _pdf(
    *pages: str | bytes,
    form: str = "",
    page_entries: str = "",
    font: str = "/Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding",
    packed: bool = False,
) -> bytes:
    resources = b"<< /Font << /F 3 0 R >> /XObject << /X 5 0 R >> >>"
    drawn = _stream("/Type /XObject /Subtype /Form /BBox [0 0 612 792] /Matrix [1 0 0 1 0 50] /Resources 4 0 R", form.encode())
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>", b"", f"<< {font} >>".encode(), resources, drawn]
    kids = []
    for page in pages:
        content = page.encode("latin-1") if isinstance(page, str) else page
        objects.append(_stream("/Filter /FlateDecode", zlib.compress(content, 9)) if packed else _stream("", content))
        objects.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {len(objects)} 0 R /Resources 4 0 R {page_entries} >>".encode())
        kids.append(f"{len(objects)} 0 R")
    objects[1] = f"<< /Type /Pages /Kids [{' '.join(kids)}] /Count {len(kids)} >>".encode()
    written, places = b"%PDF-1.4\n", []
    for number, item in enumerate(objects, 1):
        places.append(len(written))
        written += f"{number} 0 obj\n".encode() + item + b"\nendobj\n"
    table = "".join(f"{place:010d} 00000 n \n" for place in places)
    size = len(objects) + 1
    return written + f"xref\n0 {size}\n0000000000 65535 f \n{table}trailer << /Size {size} /Root 1 0 R >>\nstartxref\n{len(written)}\n%%EOF".encode()


def _at(x: float, y: float, text: str, size: float = 10, before: str = "") -> str:
    return f"BT {before} /F {size} Tf 1 0 0 1 {x} {y} Tm ({text}) Tj ET\n"


def _rows(content: bytes) -> list[tuple[str, str]]:
    return [(row["test_name"], row["result_value"]) for row in lab_report.read(pdf_text.read(content)["text"], PERSON)["rows"]]


SODIUM = _at(50, 700, "Sodium") + _at(200, 700, "140") + _at(260, 700, "mmol/L") + _at(320, 700, "135-145")


@pytest.mark.parametrize(
    "drawn",
    [
        SODIUM,
        _at(200, 700, "140 mmol/L 135-145") + _at(50, 700, "Sodium"),
        "BT /F 10 Tf 50 700 Td [(So) 20 (dium) -3000 (1) 20 (40) -2000 (mmol/L) -900 (135-145)] TJ ET",
        "BT /F 10 Tf 50 700 Td (Sodium ) Tj (1) Tj (40 ) Tj (mmol/L 135-145) Tj ET",
        "BT /F 1 Tf 10 0 0 10 50 700 Tm (Sodium 140) Tj 9 0 Td (mmol/L 135-145) Tj ET",
        "BT /F 10 Tf 12 TL 50 712 Td T* (Sodium 140 mmol/L 135-145) Tj ET",
        "BT /F 10 Tf 12 TL 50 712 Td (Sodium 140 mmol/L 135-145) ' ET",
        'BT /F 10 Tf 12 TL 50 712 Td 1 0.5 (Sodium 140 mmol/L 135-145) " ET',
        "BT /F 10 Tf 50 712 Td 0 -12 TD (Sodium 140 ) Tj 80 Tz (mmol/L 135-145) Tj ET",
        "BT /F 10 Tf 50 700 Td (Sodium) Tj 2 Tc 5 Tw ( 140 mmol/L 135-145) Tj ET",
        "BT /F 4 Tf 50 700 Td (Sodium 14) Tj 0 Ts (0 mmol/L 135-145) Tj ET",
        "BT /F 4 Tf 50 700 Td (Sodium 14) Tj 19.12 0 Td (0 mmol/L 135-145) Tj ET",
        "BT /F 4 Tf 50 700 Td (Sodium 14) Tj 19.12 0 Td T* (0 mmol/L 135-145) Tj ET",
        "BT /F 4 Tf 50 700 Td (Sodium 14) Tj 19.12 0 Td (0 mmol/L 135-145) ' ET",
        "BT /F 4 Tf 50 700 Td (Sodium 1) Tj (4) Tj (0 mmol/L) Tj 50 0 Td (135-145) Tj ET",
        "BT /F 10 Tf 50 724 Td 50 -12 TD T* (140 mmol/L 135-145) Tj ET " + _at(50, 700, "Sodium"),
        "q 0 1 -1 0 600 20 cm BT /F 10 Tf 0 -1 1 0 400 300 Tm (Sodium ) Tj (140 mmol/L) Tj 120 0 Td (135-145) Tj ET Q",
        _at(50, 700, "Sodium") + _at(200, 695, "140 mmol/L 135-145"),
        "q 0.75 0 0 -0.75 0 792 cm BT /F 10 Tf 1 0 0 -1 50 100 Tm (Sodium 140 mmol/L) Tj ET Q Q " + _at(200, 717, "135-145"),
    ],
)
def test_a_row_is_read_however_the_pdf_draws_it(drawn):
    assert pdf_text.read(_pdf(drawn)) == {"text": "Sodium 140 mmol/L 135-145", "pages_not_read": []}


@pytest.mark.parametrize(
    "value",
    [
        _at(200, 700, "95") + _at(211.2, 704, "1", 6),
        _at(200, 700, "95") + _at(211.2, 698, "1", 6),
        _at(200, 700, "95") + _at(211.2, 700, "1", 6),
        _at(197, 704, "1", 5.4) + _at(200, 700, "95"),
        _at(200, 700, "95.") + _at(213.9, 704, "1", 6),
        _at(200, 700, "95") + _at(203, 700, "95"),
        "BT /F 10 Tf 200 700 Td (95) Tj 4 Ts (1) Tj ET\n",
    ],
)
def test_a_small_raised_or_overlapping_mark_never_joins_a_number(value):
    drawn = _at(50, 700, "Glucose") + value + _at(260, 700, "mg/dL 70-99")
    report = lab_report.read(pdf_text.read(_pdf(drawn + _at(50, 650, "Sodium 140 mmol/L")))["text"], PERSON)
    assert [(row["test_name"], row["result_value"]) for row in report["rows"]] == [("Sodium", "140")]
    assert [line.split()[0] for line in report["unread"]] == ["Glucose"]


def test_a_footnote_after_a_name_and_a_raised_power_are_understood():
    drawn = _at(50, 700, "WBC") + _at(72.8, 704, "01", 6) + _at(200, 700, "6.1 x10") + _at(233, 704, "3", 6) + _at(236.4, 700, "/uL")
    [row] = lab_report.read(pdf_text.read(_pdf(drawn))["text"], PERSON)["rows"]
    assert (row["test_name"], row["result_value"], row["unit"]) == ("WBC", "6.1", "x10^3/uL")
    lowered = _at(50, 700, "Vitamin B") + _at(91.2, 697, "12", 6) + _at(200, 700, "450 pg/mL")
    assert _rows(_pdf(lowered)) == [("Vitamin B12", "450")]


def test_text_inside_a_form_lands_on_the_row_where_it_is_drawn():
    page = _at(50, 700, "Glucose") + "q 1 0 0 1 0 -100 cm /X Do Q\n" + _at(50, 650, "Sodium")
    assert _rows(_pdf(page, form=_at(200, 700, "140 mmol/L"))) == [("Sodium", "140")]


@pytest.mark.parametrize("turn", ["/Rotate 90", "/Rotate 180", "/Rotate 270"])
def test_a_page_turned_on_its_side_is_read_the_way_it_is_shown(turn):
    along = {"/Rotate 90": "0 1 -1 0 300", "/Rotate 180": "-1 0 0 -1 500", "/Rotate 270": "0 -1 1 0 300"}[turn]
    drawn = f"BT /F 10 Tf {along} 500 Tm [(Sodi) -100 (um) -200 (14) 50 (0)] TJ ( mmol/L) Tj ET"
    assert pdf_text.read(_pdf(drawn, page_entries=turn)) == {"text": "Sodium 140 mmol/L", "pages_not_read": []}


@pytest.mark.parametrize(("stretch", "width"), [("", 333.6), ("50 Tz", 166.8)])
def test_a_long_line_ends_where_the_next_piece_begins(stretch, width):
    drawn = f"BT /F 1 Tf {stretch} 1 0 0 1 50 700 Tm ({'1' * 600}) Tj 1 0 0 1 {50 + width} 700 Tm (2) Tj ET"
    assert pdf_text.read(_pdf(drawn)) == {"text": "1" * 600 + "2", "pages_not_read": []}


def test_raised_and_lowered_marks_are_told_apart_on_a_turned_page():
    drawn = "BT /F 10 Tf 0 1 -1 0 300 50 Tm (Vitamin B) Tj -3 Ts (12) Tj 0 Ts ( 450 pg/mL) Tj 3 Ts (1) Tj ET"
    assert pdf_text.read(_pdf(drawn, page_entries="/Rotate 90"))["text"] == "Vitamin B12 450 pg/mL^1"


@pytest.mark.parametrize(
    ("second", "entries"),
    [
        (_at(50, 600, "Glucose 95 mg/dL", before="3 Tr"), ""),
        (_at(50, 600, "Glucose 95 mg/dL", before="7 Tr"), ""),
        ("BT /F 10 Tf 0 1 -1 0 300 100 Tm (Glucose 95 mg/dL) Tj ET", ""),
        ("BT /F 10 Tf -1 0 0 1 300 100 Tm (Glucose 95 mg/dL) Tj ET", ""),
        ("BT /F 10 Tf 1 0 0 -1 300 100 Tm (Glucose 95 mg/dL) Tj ET", ""),
        ("BT /F 10 Tf 0 0 0 1 300 100 Tm (Glucose 95 mg/dL) Tj ET", ""),
        ("BT /F 10 Tf 1 0.2 -0.2 1 300 100 Tm (Glucose 95 mg/dL) Tj ET", ""),
        (_at(50, 600, "Glucose 95 mg/dL", 0), ""),
        (_at(50, 600, "Comment") + _at(50, 500, "Glucose 95 mg/dL", before="3 Tr"), ""),
        (_at(50, 600, "Comment") + _at(50, 500, "\\001 95 mg/dL"), ""),
        (_at(50, 600, "\\001\\002 95 mg/dL"), ""),
        ("", ""),
        (_at(50, 600, "Comment"), "/Annots [<< /Type /Annot /Subtype /Widget /Rect [0 0 9 9] >>]"),
    ],
)
def test_a_page_with_anything_left_out_is_named(second, entries):
    opened = pdf_text.read(_pdf(SODIUM, second, page_entries=entries))
    assert opened["pages_not_read"] == ([1, 2] if entries else [2])
    assert [row["test_name"] for row in lab_report.read(opened["text"], PERSON)["rows"]] == ["Sodium"]


@pytest.mark.parametrize(
    "font",
    [
        "/Type /Font /Subtype /Type0 /BaseFont /Made /Encoding /Identity-H /DescendantFonts [<< /Type /Font /Subtype /CIDFontType2 /BaseFont /Made /DW 500 >>]",
        "/Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding << /Type /Encoding /Differences [71 /g12 /g95] >>",
        "/Type /Font /Subtype /Type3 /FontMatrix [0.001 0 0 0.001 0 0] /FontBBox [0 0 9 9] /CharProcs << /g12 5 0 R >> /Encoding << /Type /Encoding /Differences [71 /g12] >>",
    ],
)
def test_letters_the_pdf_does_not_name_are_never_guessed(font):
    try:
        opened = pdf_text.read(_pdf(_at(50, 700, "GHGHGH 95 mg/dL"), font=font))
    except pdf_text.Unreadable:
        return
    assert opened["pages_not_read"] == [1]
    assert lab_report.read(opened["text"], PERSON)["rows"] == []


def _locked_with(password: str) -> bytes:
    writer, written = PdfWriter(clone_from=PdfReader(BytesIO(_pdf(SODIUM)))), BytesIO()
    writer.encrypt(password, "owner", algorithm="RC4-128")
    writer.write(written)
    return written.getvalue()


def test_a_pdf_that_only_limits_printing_opens_and_one_with_a_password_does_not():
    assert _rows(_locked_with("")) == [("Sodium", "140")]
    with pytest.raises(pdf_text.Unreadable, match="protected"):
        pdf_text.read(_locked_with("secret words"))


@pytest.mark.parametrize(
    ("content", "says"),
    [
        (b"", pdf_text.NOT_A_PDF),
        (b"test_name,value", pdf_text.NOT_A_PDF),
        (_pdf("BT (no font chosen) Tj ET"), pdf_text.NOT_A_PDF),
        (_pdf("/X Do", form="/X Do"), pdf_text.NOT_A_PDF),
        (_pdf(""), pdf_text.ONLY_PICTURES),
        (_pdf(_at(50, 700, "Sodium 140 mmol/L", before="3 Tr")), pdf_text.ONLY_PICTURES),
        (_pdf(*[SODIUM] * 51), pdf_text.TOO_LONG),
        (_pdf(SODIUM + "\n" * pdf_text.MOST_BYTES, packed=True), pdf_text.TOO_LONG),
        (_pdf(*[SODIUM + "\n" * (pdf_text.MOST_BYTES // 3)] * 4, packed=True), pdf_text.TOO_LONG),
    ],
)
def test_a_file_it_cannot_read_is_refused_in_plain_words(content, says):
    with pytest.raises(pdf_text.Unreadable) as refusal:
        pdf_text.read(content)
    assert str(refusal.value) == says


def test_the_most_pages_it_takes_are_all_read():
    assert pdf_text.read(_pdf(*[SODIUM] * 50, packed=True))["text"].count("Sodium") == 50


def test_the_limit_on_size_counts_everything_drawn():
    drawn = _at(50, 700, "Iron 60 ug/dL")
    largest = drawn.ljust(pdf_text.MOST_BYTES)
    assert _rows(_pdf(largest, packed=True)) == [("Iron", "60")]
    with pytest.raises(pdf_text.Unreadable, match="too long"):
        pdf_text.read(_pdf(largest + " ", packed=True))


def test_two_rows_stay_apart_when_more_than_half_a_letter_apart():
    drawn = _at(50, 700, "Sodium") + _at(200, 694, "140 mmol/L")
    assert pdf_text.read(_pdf(drawn))["text"] == "Sodium\n140 mmol/L"


@given(st.integers(0, 2**32))
@example(0)
def test_a_damaged_pdf_is_read_or_refused_and_never_breaks_the_app(seed):
    chance = random.Random(seed)
    damaged = bytearray(_pdf(SODIUM + "/X Do", SODIUM, form=_at(50, 500, "Iron 60 ug/dL"), packed=seed % 2 == 0))
    for _ in range(chance.choice([1, 3, 20])):
        at = chance.randrange(len(damaged))
        damaged[at : at + chance.randrange(30)] = chance.choice([b"", b"0", b"-1", b"99999999999", b"<<", b"]", b" /F ", b"null", b"("])
    try:
        said = pdf_text.read(bytes(damaged)).keys()
    except pdf_text.Unreadable as refusal:
        said = {str(refusal)}
    assert said == {"text", "pages_not_read"} or said <= {pdf_text.NOT_A_PDF, pdf_text.PROTECTED, pdf_text.ONLY_PICTURES, pdf_text.TOO_LONG}


VALUES = st.from_regex(r"[1-9][0-9]{0,2}(\.[0-9])?", fullmatch=True)


@given(
    st.lists(st.tuples(st.sampled_from(["Sodium", "Iron", "Ferritin", "Calcium"]), VALUES, st.sampled_from(["", "1", "2", "12"])), min_size=1, max_size=12),
    st.randoms(),
)
def test_every_result_it_reads_is_a_number_the_report_prints(table, chance):
    drawn = []
    for number, (name, value, mark) in enumerate(table):
        y = 700 - 14 * number
        drawn += [_at(50, y, name), f"BT /F 10 Tf 200 {y} Td ({value}) Tj /F 6 Tf 4 Ts ({mark}) Tj ET\n", _at(260, y, "mg/dL")]
    chance.shuffle(drawn)
    assert _rows(_pdf("".join(drawn))) == [(name, value) for name, value, mark in table if not mark]
