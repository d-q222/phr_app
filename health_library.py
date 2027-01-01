from __future__ import annotations

from dataclasses import dataclass

from body_map_config import DEFAULT_RECORD_MAPPING_ALIASES, BodyPartId, BodySystemId, normalize_record_name

MEDLINE = "https://medlineplus.gov/"


@dataclass(frozen=True)
class Topic:
    about: str
    learn: str


def _test(about: str, page: str) -> Topic:
    return Topic(about, f"{MEDLINE}lab-tests/{page}/")


def _topic(about: str, page: str) -> Topic:
    return Topic(about, f"{MEDLINE}{page}.html")


_CHOLESTEROL = "cholesterol-levels"
_PRESSURE = _topic("Blood pressure is how hard blood pushes on the vessel walls as the heart pumps and rests.", "highbloodpressure")

TOPICS = {
    "ldl": _test("LDL carries cholesterol to the blood vessels. Over years, a lot of it can build up in their walls.", _CHOLESTEROL),
    "hdl": _test("HDL carries cholesterol away from the blood vessels, back to the liver.", _CHOLESTEROL),
    "total cholesterol": _test("This adds up the different kinds of cholesterol in the blood.", _CHOLESTEROL),
    "triglycerides": _test("Triglycerides are a fat the body stores from food it does not use right away.", "triglycerides-test"),
    "creatinine": _test("Creatinine is waste from the muscles that the kidneys filter out.", "creatinine-test"),
    "estimated glomerular filtration rate": _topic("This estimates how much blood the kidneys filter each minute.", "kidneydiseases"),
    "bun": _test("This is a waste product of protein that the kidneys filter out.", "bun-blood-urea-nitrogen"),
    "potassium": _test("Potassium helps nerves, muscles and the heartbeat work. The kidneys keep it in balance.", "potassium-blood-test"),
    "sodium": _test("Sodium helps control how much water is in the body.", "sodium-blood-test"),
    "alt": _test("ALT is found mostly inside liver cells, and more of it reaches the blood when those cells are damaged.", "alt-blood-test"),
    "ast": _test("AST is found in the liver, heart and muscles, and reaches the blood when cells there are damaged.", "ast-test"),
    "tsh": _test("TSH is the signal the brain sends to tell the thyroid how hard to work.", "tsh-thyroid-stimulating-hormone-test"),
    "a1c": _test("A1c shows the average blood sugar over about three months.", "hemoglobin-a1c-hba1c-test"),
    "glucose": _test("Glucose is the sugar in the blood that the body uses for energy.", "blood-glucose-test"),
    "wbc": _test("White blood cells help the body fight infection.", "white-blood-count-wbc"),
    "hemoglobin": _test("Hemoglobin is the part of red blood cells that carries oxygen.", "hemoglobin-test"),
    "crp": _test("CRP is made by the liver when there is inflammation somewhere. It does not say where.", "c-reactive-protein-crp-test"),
    "vitamin d": _test("Vitamin D helps the body take in calcium for the bones.", "vitamin-d-test"),
    "troponin i": _test("Troponin is a protein from heart muscle. It reaches the blood when that muscle is damaged.", "troponin-test"),
    "ige": _test("IgE is an antibody the body makes when it treats something harmless as a threat.", "allergy-blood-test"),
    "eosinophils": _test("Eosinophils are white blood cells that take part in allergies and some infections.", "blood-differential"),
    "blood pressure": _PRESSURE,
    "heart rate": _topic("This is how many times the heart beats in a minute. Activity, stress and caffeine all raise it.", "vitalsigns"),
    "resting heart rate": _topic("This is how fast the heart beats when the body is at rest.", "vitalsigns"),
    "heart rate variability": _topic("This is how much the time between heartbeats changes. Sleep, stress and illness all move it.", "vitalsigns"),
    "oxygen saturation": _test("This is how much oxygen the blood is carrying.", "pulse-oximetry"),
    "peak flow": _topic("Peak flow is how fast air can be blown out of the lungs.", "asthma"),
    "sleep": _topic("Sleep is when the body and brain recover.", "healthysleep"),
    "steps": _topic("Steps are a simple measure of how much the body moves in a day.", "exerciseandphysicalfitness"),
    "active minutes": _topic("These are the minutes spent moving enough to raise the heart rate.", "exerciseandphysicalfitness"),
    "weight": _topic("Weight changes with food, movement, water and illness.", "weightcontrol"),
    "temperature": _topic("Body temperature rises when the body is fighting something, and varies through the day.", "vitalsigns"),
}

PARTS: dict[BodyPartId, Topic] = {
    "heart": _topic("The heart pumps blood through the whole body, about 100,000 beats a day.", "heartdiseases"),
    "lungs": _topic("The lungs take oxygen from the air into the blood, and let carbon dioxide out.", "lungdiseases"),
    "brain": _topic("The brain runs thought, movement, mood and sleep.", "braindiseases"),
    "liver": _topic("The liver cleans the blood, stores energy and helps digest fat.", "liverdiseases"),
    "kidneys": _topic("The kidneys filter the blood, make urine and help control blood pressure.", "kidneydiseases"),
    "stomach_intestines": _topic("The stomach and intestines break food down and take in what the body needs.", "digestivediseases"),
    "bones": _topic("Bones hold the body up, protect the organs and make blood cells.", "bonediseases"),
    "muscles": _topic("Muscles move the body. They grow stronger when they are used.", "muscledisorders"),
    "skin": _topic("The skin keeps germs out, holds water in and controls temperature.", "skinconditions"),
    "thyroid": _topic("The thyroid is a small gland in the neck that sets how fast the body uses energy.", "thyroiddiseases"),
    "pancreas": _topic("The pancreas makes insulin, which moves sugar from the blood into the cells.", "pancreaticdiseases"),
    "lymph_nodes": _topic("Lymph nodes are small filters where the body meets and fights germs.", "lymphaticdiseases"),
    "reproductive_organs": _topic("These organs make hormones and make it possible to have children.", "healthyliving"),
    "general_body": _topic("Some records are about the whole body rather than one part of it.", "healthcheckup"),
}

SYSTEMS: dict[BodySystemId, str] = {
    "cardiovascular": "Heart and blood vessels",
    "respiratory": "Breathing",
    "neurologic": "Brain and nerves",
    "gastrointestinal_hepatobiliary": "Digestion and liver",
    "renal_urinary": "Kidneys and bladder",
    "endocrine_metabolic": "Hormones and blood sugar",
    "hematologic": "Blood",
    "immune_lymphatic": "Immune system",
    "musculoskeletal": "Bones and muscles",
    "dermatologic": "Skin",
    "reproductive": "Reproductive system",
    "general_preventive": "Whole body",
}


def topic_for(name: str) -> Topic | None:
    written = normalize_record_name(name)
    if written.startswith("blood pressure"):
        return _PRESSURE
    key = "ige" if written.endswith(" ige") else DEFAULT_RECORD_MAPPING_ALIASES.get(written, written)
    return TOPICS.get(key)
