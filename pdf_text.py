from __future__ import annotations

import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field, replace
from io import BytesIO
from itertools import pairwise
from typing import Any

MOST_PAGES = 50
MOST_BYTES = 5_000_000
DEEPEST_FORM = 6
HIDDEN = {3, 7}
UNKNOWN = "\ufffd"
SAME = 0.1
GAP = 0.15
SAME_ROW = 0.5
NOT_A_PDF = "This file could not be opened as a PDF."
PROTECTED = "This PDF is protected. Open it, print it to a new PDF, and choose that one."
ONLY_PICTURES = "This PDF holds pictures of the pages and no text, so the app cannot read it."
TOO_LONG = "This PDF is too long for a lab report."
SETTINGS = {b"Tc": "between", b"Tw": "word", b"Tz": "stretch", b"TL": "leading", b"Ts": "rise", b"Tr": "mode"}
TURNED = {0: (1, 0, 0, 1, 0, 0), 90: (0, -1, 1, 0, 0, 0), 180: (-1, 0, 0, -1, 0, 0), 270: (0, 1, -1, 0, 0, 0)}
Matrix = tuple[float, ...]


class Unreadable(ValueError):
    pass


@dataclass(frozen=True)
class Pen:
    place: Matrix
    line: Matrix = TURNED[0]
    at: Matrix = TURNED[0]
    font: Any = None
    size: float = 0
    between: float = 0
    word: float = 0
    stretch: float = 100
    leading: float = 0
    rise: float = 0
    mode: float = 0


@dataclass(frozen=True)
class Piece:
    left: float
    right: float
    base: float
    height: float
    text: str


@dataclass
class File:
    reader: Any
    fonts: dict[int, Any] = field(default_factory=dict)
    bytes_read: int = 0

    def steps(self, stream: Any) -> list[tuple[list[Any], bytes]]:
        from pypdf.generic import ContentStream

        content = ContentStream(stream, self.reader, "bytes")
        self.bytes_read += len(content.get_data())
        if self.bytes_read > MOST_BYTES:
            raise Unreadable(TOO_LONG)
        return content.operations

    def font(self, resource: Any) -> Any:
        from pypdf.generic._font import Font

        resource = resource.get_object()
        if id(resource) not in self.fonts:
            self.fonts[id(resource)] = Font.from_font_resource(resource)
        return self.fonts[id(resource)]


@dataclass
class Page:
    file: File
    pieces: list[Piece] = field(default_factory=list)
    is_missing_some: bool = False


def _times(first: Iterable[float], second: Matrix) -> Matrix:
    a, b, c, d, e, f = map(float, first)
    g, h, i, j, k, m = second
    return a * g + b * i, a * h + b * j, c * g + d * i, c * h + d * j, e * g + f * i + k, e * h + f * j + m


def _moved(pen: Pen, x: float, y: float) -> Pen:
    line = _times((1, 0, 0, 1, x, y), pen.line)
    return replace(pen, line=line, at=line)


def _along(pen: Pen, distance: float) -> Pen:
    return replace(pen, at=_times((1, 0, 0, 1, distance, 0), pen.at))


def _letters(font: Any, codes: str) -> str:
    letters = ["".join(font.get_unicode_characters(code)) for code in codes]
    is_named = isinstance(font.encoding, dict)
    return "".join(
        letter if (is_named or code in font.character_map) and not re.match(r"[\x00-\x1f\ue000-\uf8ff]|/.", letter) else UNKNOWN
        for code, letter in zip(codes, letters, strict=True)
    )


def _show(page: Page, pen: Pen, written: bytes) -> Pen:
    if not pen.font.interpretable:
        page.is_missing_some = True
        return pen
    codes = pen.font.decode(written)
    text = _letters(pen.font, codes)
    stretch = pen.stretch / 100
    advance = pen.font.get_advance(codes, font_size=pen.size, character_spacing=pen.between, word_spacing=pen.word, horizontal_scaling=stretch) / 1000
    across, slope, _, height, left, base = _times((1, 0, 0, pen.size, 0, pen.rise), _times(pen.at, pen.place))
    if text.strip():
        page.is_missing_some = page.is_missing_some or UNKNOWN in text
        if pen.mode in HIDDEN or across <= 0 or height <= 0 or abs(slope) > SAME * across:
            page.is_missing_some = True
        else:
            page.pieces.append(Piece(left, left + advance * across, base, height, text))
    return _along(pen, advance)


def _show_all(page: Page, pen: Pen, parts: Iterable[Any]) -> Pen:
    for part in parts:
        pen = _show(page, pen, part) if isinstance(part, bytes) else _along(pen, -float(part) * pen.size * pen.stretch / 100_000)
    return pen


def _write(page: Page, pen: Pen, step: bytes, given: list[Any], resources: dict) -> Pen:
    match step:
        case b"BT":
            return replace(pen, line=TURNED[0], at=TURNED[0])
        case b"Tf":
            return replace(pen, font=page.file.font(resources["/Font"][given[0]]), size=float(given[1]))
        case b"Tm":
            return replace(pen, line=tuple(map(float, given)), at=tuple(map(float, given)))
        case b"Td" | b"TD":
            return _moved(replace(pen, leading=-float(given[1])) if step == b"TD" else pen, *given)
        case b"T*":
            return _moved(pen, 0, -pen.leading)
        case b"Tj" | b"TJ":
            return _show_all(page, pen, given if step == b"Tj" else given[0])
        case b"'" | b'"':
            word, between = given[:2] if step == b'"' else (pen.word, pen.between)
            return _show_all(page, _moved(replace(pen, word=float(word), between=float(between)), 0, -pen.leading), given[-1:])
    return replace(pen, **{SETTINGS[step]: float(given[0])}) if step in SETTINGS else pen


def _draw(page: Page, stream: Any, resources: dict, pen: Pen, depth: int = 0) -> None:
    kept: list[Pen] = []
    for given, step in page.file.steps(stream):
        if step == b"q":
            kept.append(pen)
        elif step == b"Q":
            pen = kept.pop() if kept else pen
        elif step == b"cm":
            pen = replace(pen, place=_times(given, pen.place))
        elif step == b"Do":
            form = resources["/XObject"][given[0]]
            if form["/Subtype"] == "/Form":
                if depth == DEEPEST_FORM:
                    raise Unreadable(NOT_A_PDF)
                inside = replace(pen, place=_times(form.get("/Matrix", TURNED[0]), pen.place))
                _draw(page, form, form.get("/Resources", resources), inside, depth + 1)
        else:
            pen = _write(page, pen, step, given, resources)


def _rows(pieces: list[Piece]) -> Iterator[list[Piece]]:
    row: list[Piece] = []
    for piece in sorted(pieces, key=lambda piece: -piece.base):
        largest = max(row, key=lambda other: other.height, default=piece)
        if abs(largest.base - piece.base) > SAME_ROW * max(largest.height, piece.height):
            yield row
            row = []
        row.append(piece)
    yield row


def _between(before: Piece, after: Piece) -> str:
    size = min(before.height, after.height)
    gap = (after.left - before.right) / size
    if gap > GAP:
        return " "
    lowered = (before.base - after.base) / size
    is_even = abs(before.height - after.height) <= SAME * size and abs(lowered) <= SAME and gap >= -GAP
    last, first = before.text[-1], after.text[0]
    if is_even or not first.isdigit() or not (last.isalnum() or last in ".,"):
        return ""
    return "" if last.isalpha() and lowered > SAME else "^"


def _written(row: list[Piece]) -> str:
    row = sorted(row, key=lambda piece: piece.left)
    return row[0].text + "".join(_between(before, after) + after.text for before, after in pairwise(row)) if row else ""


def _read_page(page: Any, file: File) -> tuple[str, bool]:
    drawn = Page(file)
    if "/Contents" in page:
        _draw(drawn, page["/Contents"].get_object(), page.get("/Resources", {}), Pen(place=TURNED[page.rotation % 360]))
    has_form_fields = any(note.get_object().get("/Subtype") in {"/Widget", "/FreeText"} for note in page.get("/Annots") or ())
    return "\n".join(map(_written, _rows(drawn.pieces))), drawn.is_missing_some or has_form_fields or not drawn.pieces


def _pages(content: bytes) -> list[tuple[str, bool]]:
    from pypdf import PdfReader

    reader = PdfReader(BytesIO(content))
    if reader.is_encrypted and not reader.decrypt(""):
        raise Unreadable(PROTECTED)
    if len(reader.pages) > MOST_PAGES:
        raise Unreadable(TOO_LONG)
    file = File(reader)
    return [_read_page(page, file) for page in reader.pages]


def read(content: bytes) -> dict:
    from pypdf.errors import DependencyError, FileNotDecryptedError, PyPdfError

    try:
        pages = _pages(content)
    except Unreadable:
        raise
    except (DependencyError, FileNotDecryptedError) as error:
        raise Unreadable(PROTECTED) from error
    except (PyPdfError, ArithmeticError, AssertionError, AttributeError, LookupError, RuntimeError, TypeError, ValueError) as error:
        raise Unreadable(NOT_A_PDF) from error
    text = "\n".join(written for written, _ in pages)
    if not text.strip():
        raise Unreadable(ONLY_PICTURES)
    return {"text": text, "pages_not_read": [number for number, (_, is_partly_read) in enumerate(pages, 1) if is_partly_read]}
