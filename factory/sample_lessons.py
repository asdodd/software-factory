"""A made-up lesson for How Does This Work? while a person has none."""

from factory import teaching

ID = "NOTE-0"
"""No asked lesson has it: theirs count from the time they were asked at."""
NOTE = (
    '<p class="sample"><b>Sample Data</b> This is an example: nothing here was read from your code. Type a question '
    "to get a lesson of your own.</p>"
)
QUESTION = "How does booking an appointment work, from the website to the API?"
FOLLOW_UP = "What if two people pick the same time?"
ANSWER = "The API refuses the second one: a time can be held only once, so the page asks them to pick another."
PAGE = teaching.Page(
    "Example: How booking an appointment works",
    ("clinic-website", "clinic-api"),
    "APIs",
    """## In short

A patient picks a free time on the website, and the API keeps it for them.

## Architecture

This goes from the outside in: first the two repos, then the inside of the API.

### Across the repos

```mermaid
flowchart LR
  site["clinic-website"] -- "free times, bookings" --> api["clinic-api"]
```

### Inside the API

```mermaid
flowchart LR
  routes["routes"] --> booking["booking rules"]
  booking --> store[("appointments")]
  booking --> mail["email sender"]
```

## Flow

```mermaid
sequenceDiagram
  participant P as Patient
  participant S as Website
  participant A as API
  P->>S: picks a time
  S->>A: book it
  A-->>S: booked, or already taken
  S-->>P: the confirmation
```
""",
)
