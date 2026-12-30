"""Made-up plans for the Planning pages while a person has none: one half way, and one that isn't started."""

from factory import states
from factory.diagrams import Diagram
from factory.states import BUILDING, MERGE, MERGED, NOT_MADE, STATES, WAITS

WHERE = {"site": "clinic-website", "api": "clinic-api"}
BOOKING = (
    ("store", "", "Store appointments", "api", (0, 0), MERGED, "Two people can't hold the same time"),
    ("slots", "", "List a doctor's free times", "api", (0, 1), MERGED, "Holidays and lunch breaks are left out"),
    ("book", "store slots", "Book a free time", "api", (1, 0), MERGE, "A time that was just taken is refused"),
    ("page", "slots", "Show the free times on a page", "site", (1, 1), BUILDING, "It works on a phone"),
    ("mail", "book", "Send a confirmation email", "api", (2, 0), WAITS, "The email has the day, time and address"),
    ("form", "book page", "Book from the page", "site", (2, 1), WAITS, "A patient books without calling"),
)
REMINDERS = (
    ("due", "", "Find the appointments of tomorrow", "api", (0, 0), NOT_MADE, "Canceled ones are left out"),
    ("choice", "", "Let a patient choose email or text", "site", (0, 1), NOT_MADE, "The choice is kept"),
    ("send", "due choice", "Send each reminder once", "api", (1, 0), NOT_MADE, "A second run sends nothing"),
    ("cancel", "send", "Cancel from the reminder", "site", (2, 0), NOT_MADE, "The time is free again at once"),
)
BOOKING_PARTS = """flowchart LR
  page[Booking page] --> api[Appointments API]
  api --> store[(Appointments)]
  api --> mail[Email service]
  class page new
  class mail new"""
REMINDER_FLOW = """flowchart LR
  due[Appointments of tomorrow] --> how{Email or text?}
  how --> email[Email] --> sent[Mark it as sent]
  how --> text[Text] --> sent"""


def _plan(key: str, name: str, about: str, parts: str, drawing: Diagram, rows: tuple) -> dict:
    boxes, links = [], []
    number = {row[0]: f"EXAMPLE-{at}" for at, row in enumerate(rows, 1)}
    ended = {row[0] for row in rows if row[5] == MERGED}
    for one, after, title, repo, (across, down), state, done in rows:
        before = after.split()
        links += [[first, one] for first in before]
        box = {"id": one, "title": title, "text": f"{title}, as the plan describes it.", "done": done}
        box |= {"repo": WHERE[repo], "x": 40 + 310 * across, "y": 40 + 140 * down}
        box |= {"state": state, "says": STATES[state].label, "url": ""}
        if state != NOT_MADE:
            box |= {"ticket": number[one], "ready": True}
        if state == states.WAITS:
            box["waits"] = ", ".join(number[first] for first in before if first not in ended)
        boxes.append(box)
    return {
        "id": f"example-{key}",
        "name": f"Example: {name}",
        "sample": True,
        "seen": 1,
        "description": about,
        "architecture": parts,
        "diagrams": [drawing],
        "boxes": boxes,
        "links": links,
        "going": any(row[5] != NOT_MADE for row in rows),
        "finished": "",
        "explored": {},
        "progress": {box["id"]: {"state": box["state"], "says": box["says"], "url": ""} for box in boxes},
    }


def started() -> dict:
    return _plan(
        "booking",
        "Online Booking",
        "Patients of a clinic book their appointment on its website instead of calling.",
        "The API owns the appointments and is the only part that writes them. The page asks it for free times.",
        Diagram(kind="architecture", title="Who talks to whom", text=BOOKING_PARTS),
        BOOKING,
    )


def drafted() -> dict:
    return _plan(
        "reminders",
        "Appointment Reminders",
        "Patients get a reminder the day before, so that fewer appointments are missed.",
        "A job runs every evening. It writes down what it sent, so running it twice does no harm.",
        Diagram(kind="flow", title="A reminder", text=REMINDER_FLOW),
        REMINDERS,
    )


def note(does: str) -> str:
    return (
        '<p class="sample" hidden><b>Example</b> You have no plan yet. Everything here is made up, and nothing on it '
        f"can be changed. {does} The examples then go away.</p>"
    )
