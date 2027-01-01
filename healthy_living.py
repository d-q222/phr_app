from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any

import concerns
import services
from health_library import MEDLINE
from visit_services import Database

CDC = "https://www.cdc.gov/"
MY_HEALTH_FINDER = "https://odphp.health.gov/myhealthfinder"
DIETARY_GUIDELINES = "https://www.realfood.gov/documents/DGA.pdf"
YEAR = 12
ALWAYS = 200 * YEAR


@dataclass(frozen=True)
class Advice:
    start: int
    end: int
    amount: str
    text: str


@dataclass(frozen=True)
class Link:
    title: str
    url: str
    start: int = 0
    end: int = ALWAYS


@dataclass(frozen=True)
class Idea:
    text: str
    start: int = 0
    end: int = ALWAYS


@dataclass(frozen=True)
class Habit:
    id: str
    title: str
    advice: tuple[Advice, ...]
    source: Link
    links: tuple[Link, ...]
    ideas: tuple[Idea, ...]
    readings: tuple[str, ...] = ()


_BRISK = "That is activity at the pace of a brisk walk. Add exercises that strengthen the muscles on 2 days a week"
_WHOLE = "Mostly vegetables, fruits, whole grains, dairy and protein foods, and few highly processed foods."
_SCREENING = "Which checks and vaccines are due depends on age, sex and health history. These official pages list them, and a doctor can confirm."


def _salt(start: int, end: int, limit: str, sugar: str) -> Advice:
    return Advice(start * YEAR, end, "Mostly whole foods", f"{_WHOLE} {sugar} Keep sodium, which is mostly from salt, under {limit} mg a day.")


HABITS = (
    Habit(
        "movement",
        "Movement",
        (
            Advice(3 * YEAR, 6 * YEAR, "Active play every day", "Moving through the day, in many ways the child enjoys."),
            Advice(
                6 * YEAR,
                18 * YEAR,
                "60 minutes or more a day",
                "On at least 3 days a week, include hard activity such as running, and activity that strengthens muscles and bones, such as climbing or jumping rope.",
            ),
            Advice(18 * YEAR, 65 * YEAR, "150 minutes or more a week", f"{_BRISK}."),
            Advice(65 * YEAR, ALWAYS, "150 minutes or more a week", f"{_BRISK}, and practice balance, such as standing on one foot."),
        ),
        Link("CDC activity guidelines", f"{CDC}physical-activity-basics/guidelines/index.html"),
        (
            Link("Exercise for children", f"{MEDLINE}exerciseforchildren.html", end=18 * YEAR),
            Link("How much exercise do I need?", f"{MEDLINE}howmuchexercisedoineed.html", 18 * YEAR),
            Link("Get active", f"{MY_HEALTH_FINDER}/health-conditions/diabetes/get-active", 18 * YEAR),
        ),
        (
            Idea("Go for a 10 minute walk after a meal", 3 * YEAR),
            Idea("Plan one active outing for the weekend", 3 * YEAR),
            Idea("Ask the doctor which kinds of activity are a good fit"),
        ),
        ("Steps", "Active Minutes"),
    ),
    Habit(
        "sleep",
        "Sleep",
        tuple(
            Advice(start, end, f"{hours} a day", text)
            for start, end, hours, text in (
                (0, 4, "14 to 17 hours", "Spread over the day and night."),
                (4, YEAR, "12 to 16 hours", "This includes naps."),
                (YEAR, 3 * YEAR, "11 to 14 hours", "This includes naps."),
                (3 * YEAR, 6 * YEAR, "10 to 13 hours", "This includes naps."),
                (6 * YEAR, 13 * YEAR, "9 to 12 hours", "Going to bed and getting up at the same time each day helps."),
                (13 * YEAR, 18 * YEAR, "8 to 10 hours", "Going to bed and getting up at the same time each day helps."),
                (18 * YEAR, 61 * YEAR, "7 hours or more", "Going to bed and getting up at the same time each day helps."),
                (61 * YEAR, 65 * YEAR, "7 to 9 hours", "Going to bed and getting up at the same time each day helps."),
                (65 * YEAR, ALWAYS, "7 to 8 hours", "Going to bed and getting up at the same time each day helps."),
            )
        ),
        Link("CDC sleep guidelines", f"{CDC}sleep/about/index.html"),
        (
            Link("Healthy sleep", f"{MEDLINE}healthysleep.html"),
            Link("Get enough sleep", f"{MY_HEALTH_FINDER}/healthy-living/mental-health-and-relationships/get-enough-sleep", 18 * YEAR),
        ),
        (
            Idea("Keep the same bedtime every day this week", 6),
            Idea("Turn screens off 30 minutes before bed", YEAR),
            Idea("Keep a sleep diary for a week to show the doctor", 13 * YEAR),
        ),
        ("Sleep",),
    ),
    Habit(
        "food",
        "Food",
        (
            Advice(
                0,
                YEAR,
                "Breast milk or formula",
                "It is the main food for the first 12 months. The baby's doctor can say when to start other foods.",
            ),
            _salt(1, 4 * YEAR, "1,200", "No added sugar is advised at this age."),
            _salt(4, 9 * YEAR, "1,500", "No added sugar is advised at this age."),
            _salt(9, 11 * YEAR, "1,800", "No added sugar is advised at this age."),
            _salt(11, 14 * YEAR, "1,800", "Keep added sugar low."),
            _salt(14, ALWAYS, "2,300", "Keep added sugar low."),
        ),
        Link("Dietary Guidelines for Americans, 2025 to 2030", DIETARY_GUIDELINES),
        (
            Link("Infant and newborn nutrition", f"{MEDLINE}infantandnewbornnutrition.html", end=YEAR),
            Link("Child nutrition", f"{MEDLINE}childnutrition.html", YEAR, 18 * YEAR),
            Link("Nutrition", f"{MEDLINE}nutrition.html", 18 * YEAR),
            Link("Eat healthy", f"{MY_HEALTH_FINDER}/health-conditions/diabetes/eat-healthy", 18 * YEAR),
        ),
        (
            Idea("Add a vegetable to one meal a day this week", YEAR),
            Idea("Swap one sweet drink a day for water", YEAR),
            Idea("Read the added sugar line on three food labels", 6 * YEAR),
        ),
    ),
    Habit(
        "checkups",
        "Checkups and vaccines",
        (Advice(0, ALWAYS, "Before anything feels wrong", _SCREENING),),
        Link("MyHealthfinder: enter age and sex to see what is advised", MY_HEALTH_FINDER),
        (
            Link("Vaccines from birth to age 6", f"{CDC}vaccines/imz-schedules/child-easyread.html", end=7 * YEAR),
            Link("Vaccines for ages 7 to 18", f"{CDC}vaccines/imz-schedules/adolescent-easyread.html", 7 * YEAR, 19 * YEAR),
            Link("Vaccines for adults", f"{CDC}vaccines/imz-schedules/adult-easyread.html", 19 * YEAR),
            Link("Children's health", f"{MEDLINE}childrenshealth.html", end=18 * YEAR),
            Link("Health screening", f"{MEDLINE}healthscreening.html", 18 * YEAR),
        ),
        (Idea("Ask when the next checkup is due"), Idea("Ask which vaccines are due")),
    ),
    Habit(
        "stress",
        "Stress and mood",
        (Advice(6 * YEAR, ALWAYS, "Time to rest, and someone to talk to", "Breaks, movement, sleep and time with people can make stress easier to carry."),),
        Link("CDC: coping with stress", f"{CDC}mental-health/living-with/index.html"),
        (
            Link("Stress", f"{MEDLINE}stress.html"),
            Link("Manage stress", f"{MY_HEALTH_FINDER}/health-conditions/heart-health/manage-stress", 18 * YEAR),
        ),
        (Idea("Call or visit someone you like talking to"), Idea("Take a 10 minute break outside each day this week")),
    ),
    Habit(
        "alcohol",
        "Alcohol and smoking",
        (
            Advice(12 * YEAR, 21 * YEAR, "None before age 21", "Stores in the United States may not sell alcohol, tobacco or vapes to anyone under 21."),
            Advice(
                21 * YEAR,
                ALWAYS,
                "Less is better",
                "Some people should not drink at all, such as during pregnancy. Free help to stop smoking is at 1-800-QUIT-NOW (1-800-784-8669).",
            ),
        ),
        Link("Dietary Guidelines for Americans, 2025 to 2030", DIETARY_GUIDELINES, 21 * YEAR),
        (
            Link("Underage drinking", f"{MEDLINE}underagedrinking.html", end=21 * YEAR),
            Link("Smoking and youth", f"{MEDLINE}smokingandyouth.html", end=21 * YEAR),
            Link("Alcohol", f"{MEDLINE}alcohol.html", 21 * YEAR),
            Link("Talk to someone about quitting smoking", "https://smokefree.gov/tools-tips/get-extra-help/speak-to-an-expert", 21 * YEAR),
        ),
        (Idea("Write down each drink for a week, to talk over with the doctor", 21 * YEAR),),
    ),
)


def months_old(born: date, today: date) -> int:
    return (today.year - born.year) * YEAR + today.month - born.month - (today.day < born.day)


def ages_said(advice: Advice) -> str:
    if advice.start < YEAR:
        return "all ages" if advice.end == ALWAYS else f"ages {advice.start} to {advice.end - 1} months"
    first = advice.start // YEAR
    return f"ages {first} and up" if advice.end == ALWAYS else f"ages {first} to {advice.end // YEAR - 1}"


def healthy_living(person_id: int, db_path: Database = None, today: date | None = None) -> dict[str, Any]:
    person = services.get_person(person_id, db_path=db_path) or {}
    born = services.day_of(person.get("date_of_birth"))
    age = months_old(born, today or date.today()) if born else None
    if age is None or age < 0:
        return {"knows_age": False, "habits": []}
    readings = {item["name"]: item for item in concerns.measures(person_id, db_path) if item["kind"] == "reading"}

    def fits(item: Advice | Link | Idea) -> bool:
        return item.start <= age < item.end

    found = []
    for habit in HABITS:
        advice = next(filter(fits, habit.advice), None)
        if advice:
            found.append(
                {
                    "id": habit.id,
                    "title": habit.title,
                    "amount": advice.amount,
                    "text": advice.text,
                    "ages": ages_said(advice),
                    "links": [{"title": link.title, "url": link.url} for link in (habit.source, *habit.links) if fits(link)],
                    "ideas": [idea.text for idea in habit.ideas if fits(idea)],
                    "readings": [{key: readings[name][key] for key in ("name", "latest", "date", "said")} for name in habit.readings if name in readings],
                }
            )
    return {"knows_age": True, "habits": found}
