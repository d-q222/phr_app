BODY_SYSTEMS = [
    "General",
    "Cardiovascular",
    "Respiratory",
    "Gastrointestinal",
    "Neurologic",
    "Musculoskeletal",
    "Endocrine",
    "Renal/Urinary",
    "Dermatologic",
    "ENT",
    "Ophthalmologic",
    "Mental Health",
    "Reproductive",
    "Immune/Allergy",
    "Oncology",
    "Other",
]

MEDICATION_STATUSES = ["Active", "Paused", "Completed", "Stopped", "Unknown"]
LAB_FLAGS = ["Normal", "High", "Low", "Abnormal", "Critical", "Unknown"]
UNFLAGGED = {
    "",
    "normal",
    "n",
    "unknown",
    "negative",
    "not detected",
    "within range",
    "within normal range",
    "active",
    "completed",
    "final",
    "preliminary",
    "pending",
    "corrected",
    "neg",
    "nd",
    "nr",
    "non-reactive",
    "nonreactive",
    "s",
    "susceptible",
    "u",
    "d",
}


def is_source_flagged(flag: object) -> bool:
    return str(flag or "").strip().lower() not in UNFLAGGED


REMINDER_STATUSES = ["Upcoming", "Completed", "Dismissed", "Overdue"]
APPOINTMENT_STATUSES = ["Scheduled", "Completed", "Canceled", "Missed", "Needs Follow-Up"]
CONDITION_SOURCES = [
    "Primary Care",
    "Pediatrician",
    "Allergist / Immunologist",
    "Cardiologist",
    "Dermatologist",
    "Endocrinologist",
    "ENT (Otolaryngologist)",
    "Gastroenterologist",
    "Nephrologist",
    "Neurologist",
    "OB-GYN",
    "Oncologist",
    "Ophthalmologist",
    "Orthopedist",
    "Psychiatrist / Mental Health",
    "Pulmonologist",
    "Rheumatologist",
    "Dentist",
    "Urgent Care",
    "Emergency Department",
    "Hospital / Inpatient",
    "Nurse / Nurse Educator",
    "Registered Dietitian",
    "Physical Therapist",
    "Self-reported",
    "Other",
]

WEARABLE_METRIC_TYPES = [
    "Steps",
    "Heart Rate",
    "Resting Heart Rate",
    "Heart Rate Variability",
    "Active Minutes",
    "Sleep",
    "Weight",
    "Blood Pressure Systolic",
    "Blood Pressure Diastolic",
    "Oxygen Saturation",
    "Temperature",
    "Glucose",
    "Peak Flow",
    "Other",
]
