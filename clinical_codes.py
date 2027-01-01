from __future__ import annotations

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
    "48642-3": "eGFR",
    "48643-1": "eGFR",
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
    "1989-3": "Vitamin D",
    "62292-8": "Vitamin D",
    "10839-9": "Troponin I",
    "711-2": "Eosinophils",
    "19113-0": "Total IgE",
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


def vital(metric: str, value: object, unit: str | None, moment: str | None) -> dict:
    shown = plain_unit(unit)
    if metric == "Breathing Rate" and shown == "bpm":
        shown = "breaths a minute"
    return {"metric_type": metric, "value": value, "unit": shown, "timestamp": moment, "source": SOURCE}


def named_test(codes: list[str], written: str | None) -> tuple[str | None, str | None]:
    known = next((TESTS[code] for code in codes if code in TESTS), None)
    if known is None or not written or written.casefold() == known.casefold():
        return known or written, None
    return known, f"The source calls it {written}."
