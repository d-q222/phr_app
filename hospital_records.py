from __future__ import annotations

import base64
import json
import re
import unicodedata
import zipfile
import zlib
from collections import Counter
from collections.abc import Iterator
from io import BytesIO
from pathlib import Path, PurePosixPath
from xml.parsers import expat

import ccda
import db
import fhir
import incoming
import services
from ccda import Summary

MOST_CARD_BYTES = 5 * 1024 * 1024
NOT_READABLE = (ValueError, TypeError, AttributeError, LookupError, RecursionError, expat.ExpatError, zlib.error)
SEVERAL = "This file names more than one patient. Import one person's file at a time."
NOT_A_RECORD = "This is not a health record this app can read. Choose the file or zip a patient portal gives you: a C-CDA summary (XML), FHIR (JSON) or a SMART Health Card."


def _card_bundle(signed: str) -> dict:
    payload = signed.split(".")[1]
    packed = base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4))
    unpacker = zlib.decompressobj(-zlib.MAX_WBITS)
    content = unpacker.decompress(packed, MOST_CARD_BYTES)
    if unpacker.unconsumed_tail:
        raise ValueError("This health card unpacks to far more than a card should.")
    return json.loads(content)["vc"]["credentialSubject"]["fhirBundle"]


def _from_fhir(payload: dict) -> Summary:
    records, refused = fhir.records_of_one_patient(json.dumps(payload))
    person = next((item for item in fhir.resources_in(payload) if item.get("resourceType") == "Patient"), {})
    about = fhir.person_from_patient(person) if person else {}
    skipped = Counter(
        f"{item['resourceType']}{' (' + item['name'] + ')' if item['name'] else ''}: {item['reason']}"
        for item in refused
        if item["resourceType"] not in {"Patient", *fhir.NOT_RECORDS}
    )
    return Summary(about.get("name") if person.get("name") else None, about.get("date_of_birth"), fhir.patients_in(payload), records, skipped)


def _read(content: bytes) -> Iterator[Summary]:
    if content.lstrip(b"\xef\xbb\xbf \t\r\n").startswith(b"<"):
        root = ccda.parse(content)
        if root.tag == "HealthData":
            raise ValueError("This is an Apple Health export. Use the Apple Health box for it.")
        if root.tag != "ClinicalDocument":
            raise ValueError(NOT_A_RECORD)
        yield ccda.read(root)
        return
    payload = json.loads(content.decode("utf-8-sig"))
    for bundle in [_card_bundle(signed) for signed in payload["verifiableCredential"]] if "verifiableCredential" in payload else [payload]:
        yield _from_fhir(bundle)


def _read_zip(content: bytes, skipped: Counter[str]) -> Iterator[Summary]:
    with zipfile.ZipFile(BytesIO(content)) as archive:
        incoming.refuse_unsafe(archive)
        for entry in archive.infolist():
            path = PurePosixPath(entry.filename)
            if path.parts[:1] == ("apple_health_export",):
                raise ValueError("This is an Apple Health export. Use the Apple Health box for it.")
            if path.suffix.lower() not in {".xml", ".json", ".smart-health-card"} or "__MACOSX" in path.parts:
                continue
            if entry.file_size > incoming.MOST_RECORD_BYTES:
                skipped["file(s) in the zip too large to read."] += 1
                continue
            try:
                yield from list(_read(archive.read(entry)))
            except fhir.SeveralPatients:
                raise
            except NOT_READABLE:
                skipped["file(s) in the zip that are not health records."] += 1


def _name_words(name: str | None) -> set[str]:
    plain = "".join(letter for letter in unicodedata.normalize("NFKD", name or "") if not unicodedata.combining(letter))
    return set(re.findall(r"\w+", plain.casefold()))


def _is_one_name(one: str | None, other: str | None) -> bool:
    here, there = _name_words(one), _name_words(other)
    return here <= there or there <= here


def _of_one_patient(summaries: list[Summary], skipped: Counter[str]) -> list[Summary]:
    births = sorted({summary.born for summary in summaries if summary.born}, key=len)
    names = [summary.name for summary in summaries if summary.name]
    if any(not births[-1].startswith(born) for born in births) or not all(_is_one_name(one, other) for one in names for other in names):
        raise ValueError(SEVERAL)
    if len(set().union(*(summary.patients for summary in summaries))) > 1:
        raise ValueError(SEVERAL)
    known = [summary for summary in summaries if summary.name or summary.born]
    ours = [summary for summary in summaries if not known or summary in known or any(summary.patients & other.patients for other in known)]
    if len(ours) < len(summaries):
        skipped["file(s) in the zip that do not say whose records they hold."] += len(summaries) - len(ours)
    return ours


def check_person(name: str | None, born: str | None, person: dict, source: str = "file") -> str | None:
    kept = str(person.get("date_of_birth") or "")[:10]
    if born and kept and not kept.startswith(born):
        raise ValueError(
            f"This {source} is for someone born on {born}, which is not {person['name']}'s birth date. Open the right profile, or correct the birth date."
        )
    if name and not (born and kept) and not _is_one_name(name, person["name"]):
        missing = f"The {source} has no birth date to compare" if kept else f"Add {person['name']}'s birth date to the profile so that the app can compare it"
        raise ValueError(f"This {source} is for {name}, and this profile is {person['name']}. {missing}.")
    return " born ".join(filter(None, (name, born))) or None


def import_file(content: bytes, person_id: int, db_path: Path | str | None = None) -> dict:
    db_path = db.DB_PATH if db_path is None else db_path
    skipped: Counter[str] = Counter()
    try:
        summaries = list(_read_zip(content, skipped) if content.startswith(b"PK") else _read(content))
    except (json.JSONDecodeError, UnicodeDecodeError, KeyError, TypeError, AttributeError) as error:
        raise ValueError(NOT_A_RECORD) from error
    except (zipfile.BadZipFile, zlib.error, expat.ExpatError, EOFError, RuntimeError) as error:
        raise ValueError("This file is damaged or incomplete. Download it again.") from error
    if not summaries:
        raise ValueError(NOT_A_RECORD)
    for summary in summaries:
        skipped.update(summary.skipped)

    summaries = _of_one_patient(summaries, skipped)
    with db.write_transaction(db_path) as connection:
        db.hold_person(person_id, connection)
        born = max((summary.born for summary in summaries if summary.born), key=len, default=None)
        name = max((summary.name for summary in summaries if summary.name), key=len, default=None)
        named = check_person(name, born, services.get_person(person_id, db_path=db_path) or {})
        records = [record for summary in summaries for record in summary.records]
        added, already_there, differing = incoming.save_new(records, person_id, connection, db_path)
    skipped.update(differing)
    return {
        "imported": dict(added),
        "added": added.total(),
        "already_there": already_there,
        "patient": named,
        "skipped": [f"{count} {reason}" for reason, count in skipped.items()],
    }
