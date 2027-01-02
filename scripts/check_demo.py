from __future__ import annotations

import json
import re
import sys
import time
import urllib.error
import urllib.request

DEMO = "https://phr-demo-alpha.vercel.app"
STREAMLIT_HEALTH = "https://archmerephr.streamlit.app/~/+/_stcore/health"
HELD_UP = b"Every promise held up on this version"
FAMILY = ["Alex Rivera", "Maya Rivera"]
NEEDED_HEADERS = {"content-security-policy", "x-content-type-options", "referrer-policy", "strict-transport-security", "x-frame-options"}

TRIED = "Checking the demo"


def call(path: str, body: dict | None = None) -> tuple[int, bytes, set[str]]:
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(f"{DEMO}{path}", data, {"Content-Type": "application/json", "Origin": DEMO})
    try:
        with urllib.request.urlopen(request, timeout=30) as reply:
            return reply.status, reply.read(), {name.lower() for name in reply.headers}
    except urllib.error.HTTPError as error:
        with error:
            return error.code, error.read(), {name.lower() for name in error.headers}


def is_streamlit_up() -> bool:
    with_cookies = urllib.request.build_opener(urllib.request.HTTPCookieProcessor())
    try:
        with with_cookies.open(STREAMLIT_HEALTH, timeout=30) as reply:
            return reply.read().strip() == b"ok"
    except urllib.error.URLError:
        return False


def tried(person: int) -> list[str]:
    found = []
    allergies = f"/api/people/{person}/records/allergies"
    step = {"method": "POST", "path": allergies, "body": {"allergen": TRIED}}
    status, added, _ = call("/api/try", {"changes": [], "then": step})
    if status != 201 or json.loads(added).get("allergen") != TRIED:
        found.append(f"a visitor cannot try a change: {status}")
    if TRIED.encode() in call(allergies)[1]:
        found.append("a change one visitor tried is shown to everyone")
    return found


def problems(version: str) -> list[str]:
    found = []
    status, page, headers = call("/")
    if status != 200 or b'id="root"' not in page:
        found.append(f"the page does not open: {status}")
    shown = re.search(rb'<meta name="version" content="([^"]+)"', page)
    if version.encode() not in page:
        found.append(f"the page is not version {version}")
    files = re.findall(r'(?:src|href)="(/assets/[^"]+)"', page.decode())
    lost = [name for name in files if call(name)[0] != 200]
    if lost or not files:
        found.append(f"the page asks for files that are not there: {', '.join(lost) or 'it names none'}")
    if missing := NEEDED_HEADERS - headers:
        found.append(f"the page is missing {', '.join(sorted(missing))}")
    status, proof, _ = call("/proof.html")
    if status != 200 or HELD_UP not in proof or not shown or b'data-version="%s"' % shown[1] not in proof:
        found.append(f"the proof page does not say that every promise held up on this version: {status}")
    status, people, _ = call("/api/people")
    if status != 200 or [person["name"] for person in json.loads(people)] != FAMILY:
        return [*found, f"the fictional family is not shown: {status}"]
    status, health, _ = call("/api/health")
    if status != 200 or not json.loads(health).get("demo"):
        found.append("it does not say it is a demo")
    status, _, _ = call("/api/people", {"name": "Someone"})
    if status < 400:
        found.append(f"it let a visitor add a person: {status}")
    person = json.loads(people)[0]["id"]
    found += tried(person)
    status, answer, _ = call(f"/api/people/{person}/chat", {"question": "What medications am I currently taking?", "history": []})
    if status != 200 or "Lisinopril" not in json.loads(answer).get("text", ""):
        found.append(f"a question is not answered from the records: {status}")
    if not is_streamlit_up():
        found.append("the older Streamlit demo is down")
    return found


def main() -> int:
    version = sys.argv[1] if len(sys.argv) > 1 else ""
    for wait in (5, 10, 20, 20, 0):
        if not (found := problems(version)):
            break
        time.sleep(wait)
    print("\n".join(found) if found else f"{DEMO} works")
    return bool(found)


if __name__ == "__main__":
    sys.exit(main())
