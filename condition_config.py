from __future__ import annotations

import re
from collections.abc import Mapping
from types import MappingProxyType

CONDITION_RECORD_MAPPINGS: dict[str, dict[str, tuple[str, ...]]] = {
    "Hypertension": {
        "lab_results": ("Creatinine", "Potassium"),
        "medications": ("Lisinopril",),
        "wearable_records": ("Blood Pressure Systolic", "Blood Pressure Diastolic", "Weight"),
    },
    "High Cholesterol": {
        "lab_results": ("LDL Cholesterol",),
        "medications": ("Atorvastatin",),
        "wearable_records": ("Weight", "Steps"),
    },
    "Vitamin D Deficiency": {
        "lab_results": ("Vitamin D",),
        "medications": ("Vitamin D3",),
    },
    "Prediabetes": {
        "lab_results": ("Hemoglobin A1c",),
        "wearable_records": ("Glucose", "Weight"),
    },
    "Diabetes": {
        "lab_results": ("Hemoglobin A1c",),
        "wearable_records": ("Glucose", "Weight"),
    },
    "Hypothyroidism": {
        "lab_results": ("TSH", "Free T4"),
        "medications": ("Levothyroxine",),
        "health_entries": ("Fatigue",),
    },
    "Gout": {
        "lab_results": ("Uric Acid",),
        "medications": ("Allopurinol", "Colchicine"),
        "health_entries": ("Gout flare",),
    },
    "Sleep Apnea": {
        "wearable_records": ("Sleep", "Oxygen Saturation", "Weight"),
        "health_entries": ("Daytime sleepiness",),
    },
    "Chronic Kidney Disease": {
        "lab_results": ("Creatinine", "eGFR", "Potassium", "Urine Albumin-Creatinine Ratio"),
        "wearable_records": ("Blood Pressure Systolic", "Blood Pressure Diastolic", "Weight"),
        "health_entries": ("Ankle swelling",),
    },
    "Asthma": {
        "lab_results": ("Eosinophils",),
        "medications": ("Albuterol", "Fluticasone"),
        "wearable_records": ("Oxygen Saturation", "Peak Flow"),
        "health_entries": ("Asthma symptoms",),
    },
}

CONDITION_PRIMARY_METRIC: dict[str, tuple[str, str]] = {
    "Hypertension": ("wearable_records", "Blood Pressure Systolic"),
    "High Cholesterol": ("lab_results", "LDL Cholesterol"),
    "Vitamin D Deficiency": ("lab_results", "Vitamin D"),
    "Prediabetes": ("lab_results", "Hemoglobin A1c"),
    "Diabetes": ("lab_results", "Hemoglobin A1c"),
    "Hypothyroidism": ("lab_results", "TSH"),
    "Gout": ("lab_results", "Uric Acid"),
    "Sleep Apnea": ("wearable_records", "Sleep"),
    "Chronic Kidney Disease": ("lab_results", "eGFR"),
    "Asthma": ("wearable_records", "Peak Flow"),
}


def normalize_condition_name(value: str) -> str:
    if not isinstance(value, str):
        return ""
    return " ".join(re.sub(r"[\W_]+", " ", value.casefold()).split())


def build_condition_mapping_registry(
    mappings: Mapping[str, Mapping[str, tuple[str, ...]]],
) -> Mapping[str, Mapping[str, tuple[str, ...]]]:
    lookup: dict[str, Mapping[str, tuple[str, ...]]] = {}
    for condition_name, mapping in mappings.items():
        key = normalize_condition_name(condition_name)
        if not key:
            raise ValueError("Condition mapping names cannot be empty")
        if key in lookup:
            raise ValueError(f"Duplicate condition mapping name: {condition_name}")
        lookup[key] = mapping
    return MappingProxyType(lookup)


CONDITION_RECORD_MAPPING_LOOKUP = build_condition_mapping_registry(CONDITION_RECORD_MAPPINGS)


def get_condition_record_mapping(condition_name: str) -> Mapping[str, tuple[str, ...]]:
    return CONDITION_RECORD_MAPPING_LOOKUP.get(normalize_condition_name(condition_name), {})


CONDITION_PRIMARY_METRIC_LOOKUP = MappingProxyType(
    {normalize_condition_name(name): value for name, value in CONDITION_PRIMARY_METRIC.items()}
)


def get_condition_primary_metric(condition_name: str) -> tuple[str, str] | None:
    return CONDITION_PRIMARY_METRIC_LOOKUP.get(normalize_condition_name(condition_name))
