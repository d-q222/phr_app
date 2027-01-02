from __future__ import annotations

from collections.abc import Iterable

SOURCE = "Hospital record"
TESTS = {
    "2093-3": "Total Cholesterol",
    "2085-9": "HDL Cholesterol",
    "2089-1": "LDL Cholesterol",
    "13457-7": "LDL Cholesterol",
    "18262-6": "LDL Cholesterol",
    "2571-8": "Triglycerides",
    "2160-0": "Creatinine",
    "33914-3": "eGFR",
    "62238-1": "eGFR",
    "98979-8": "eGFR",
    "3094-0": "BUN",
    "2823-3": "Potassium",
    "2951-2": "Sodium",
    "1742-6": "ALT",
    "1920-8": "AST",
    "3016-3": "TSH",
    "11579-0": "TSH",
    "4548-4": "Hemoglobin A1c",
    "17856-6": "Hemoglobin A1c",
    "2345-7": "Glucose",
    "6690-2": "WBC",
    "718-7": "Hemoglobin",
    "1988-5": "CRP",
    "30522-7": "hs-CRP",
    "62292-8": "Vitamin D",
    "10839-9": "Troponin I",
    "711-2": "Eosinophils",
    "19113-0": "Total IgE",
}
PRINTED_NAMES = {name.casefold(): name for name in TESTS.values() if name != "Eosinophils"} | {
    "cholesterol, total": "Total Cholesterol",
    "ldl-cholesterol": "LDL Cholesterol",
    "ldl chol calc (nih)": "LDL Cholesterol",
    "urea nitrogen (bun)": "BUN",
    "alt (sgpt)": "ALT",
    "ast (sgot)": "AST",
    "glucose, serum": "Glucose",
    "creatinine, serum": "Creatinine",
    "white blood cell count": "WBC",
    "c-reactive protein": "CRP",
    "vitamin d, 25-hydroxy": "Vitamin D",
}
VITALS = {
    "8867-4": "Heart Rate",
    "40443-4": "Resting Heart Rate",
    "8480-6": "Blood Pressure Systolic",
    "8462-4": "Blood Pressure Diastolic",
    "29463-7": "Weight",
    "3141-9": "Weight",
    "59408-5": "Oxygen Saturation",
    "2708-6": "Oxygen Saturation",
    "8310-5": "Temperature",
    "8302-2": "Height",
    "9279-1": "Breathing Rate",
    "39156-5": "Body Mass Index",
}
VACCINES = {
    "03": "MMR",
    "08": "Hepatitis B",
    "10": "Polio",
    "20": "DTaP",
    "21": "Chickenpox",
    "33": "Pneumococcal (PPSV23)",
    "43": "Hepatitis B",
    "52": "Hepatitis A",
    "83": "Hepatitis A",
    "88": "Flu",
    "94": "MMR and chickenpox",
    "106": "DTaP",
    "110": "DTaP, hepatitis B and polio",
    "113": "Td",
    "114": "Meningococcal",
    "115": "Tdap",
    "120": "DTaP, Hib and polio",
    "133": "Pneumococcal (PCV13)",
    "140": "Flu",
    "141": "Flu",
    "150": "Flu",
    "152": "Pneumococcal",
    "158": "Flu",
    "165": "HPV",
    "185": "Flu",
    "187": "Shingles",
    "197": "Flu",
    "205": "Flu",
    "207": "COVID-19 (Moderna)",
    "208": "COVID-19 (Pfizer)",
    "210": "COVID-19 (AstraZeneca)",
    "211": "COVID-19 (Novavax)",
    "212": "COVID-19 (Janssen)",
    "213": "COVID-19",
    "215": "Pneumococcal (PCV15)",
    "216": "Pneumococcal (PCV20)",
    "217": "COVID-19 (Pfizer)",
    "218": "COVID-19 (Pfizer)",
    "219": "COVID-19 (Pfizer)",
    "221": "COVID-19 (Moderna)",
    "228": "COVID-19 (Moderna)",
    "229": "COVID-19 (Moderna)",
    "300": "COVID-19 (Pfizer)",
    "301": "COVID-19 (Pfizer)",
    "302": "COVID-19 (Pfizer)",
    "308": "COVID-19 (Pfizer)",
    "309": "COVID-19 (Pfizer)",
    "310": "COVID-19 (Pfizer)",
    "311": "COVID-19 (Moderna)",
    "312": "COVID-19 (Moderna)",
    "313": "COVID-19 (Novavax)",
}
SEVERITIES = (("Severe", ("severe", "life", "fatal")), ("Moderate", ("moderate",)), ("Mild", ("mild",)))
_UNITS = {
    "mm[Hg]": "mmHg",
    "/min": "bpm",
    "{beats}/min": "bpm",
    "{Beats}/min": "bpm",
    "beats/min": "bpm",
    "beats/minute": "bpm",
    "Cel": "°C",
    "[degF]": "°F",
    "degF": "°F",
    "degC": "°C",
    "[lb_av]": "lb",
    "[in_i]": "in",
    "[in_us]": "in",
    "kg/m2": "kg/m²",
}


def plain_unit(written: str | None) -> str | None:
    unit = (written or "").strip()
    return _UNITS.get(unit, unit) or None


FLAG_CODES = {"N": "Normal", "H": "High", "HU": "High", "L": "Low", "LU": "Low", "A": "Abnormal", "AA": "Critical", "HH": "Critical", "LL": "Critical"}


def lab_flag(codes: Iterable[str | None], said: str | None) -> str | None:
    return next((FLAG_CODES[code] for code in codes if code in FLAG_CODES), None) or FLAG_CODES.get(said or "", said)


def worst_flag(flags: Iterable[str | None]) -> str | None:
    found = list(filter(None, flags))
    return "Critical" if "Critical" in found else next((flag for flag in found if flag != "Normal"), next(iter(found), None))


def worst_severity(written: Iterable[str | None]) -> str | None:
    said = " ".join(filter(None, written)).casefold()
    return next((severity for severity, words in SEVERITIES if any(word in said for word in words)), None)


def vital(metric: str, value: object, unit: str | None, moment: str | None) -> dict:
    shown = plain_unit(unit)
    if metric == "Breathing Rate" and shown == "bpm":
        shown = "breaths a minute"
    return {"metric_type": metric, "value": value, "unit": shown, "timestamp": moment, "source": SOURCE}


def named_test(codes: list[str], written: str | None) -> tuple[str | None, str | None]:
    return _shared(next((TESTS[code] for code in codes if code in TESTS), None), written)


def printed_test(written: str) -> tuple[str | None, str | None]:
    return _shared(PRINTED_NAMES.get(written.casefold()), written)


def _shared(known: str | None, written: str | None) -> tuple[str | None, str | None]:
    if known is None or not written or written.casefold() == known.casefold():
        return known or written, None
    return known, f"The source calls it {written}."
