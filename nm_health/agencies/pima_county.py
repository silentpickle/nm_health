# Copyright (c) 2026 nm_health contributors
"""Tucson (Pima County, Arizona): a rating and the inspector's comments for each inspection."""

from nm_health.agencies.hedgehog import Portal
from nm_health.agencies.record import Agency
from nm_health.statuses import GOOD, NO_GRADE, Doors, Meaning, State, status_table

NO_RATING = "No rating"
PORTAL = Portal("https://healthinspect.pima.gov/Portal", "c1df4447-c948-4d39-a649-b8855a33b857", NO_RATING)
# https://content.civicplus.com/api/assets/e8dd916e-1f0e-41fd-ab08-ec48c4722af7: the first five, by the count of
# violations and whether they were corrected on the spot. An imminent hazard closes a place whatever its rating, and the
# portal doesn't show closures. The county doesn't define the rest; Pass and Fail are given at follow-ups, and IHH is
# read as that imminent health hazard.
STATUSES = status_table(
    {
        "Excellent": GOOD,
        "Good": GOOD,
        "Satisfactory": GOOD,
        "Needs Improvement": Meaning(State.FIXES_OWED, Doors.UNKNOWN),
        "Probation": Meaning(State.FAILING, Doors.UNKNOWN),
        "Pass": GOOD,
        "Approved": GOOD,
        "Fail": Meaning(State.FAILING, Doors.UNKNOWN),
        "IHH": Meaning(State.FAILING, Doors.UNKNOWN),
        "Educational": NO_GRADE,
        "Complaint Open": NO_GRADE,
        "Complaint Closed": NO_GRADE,  # the complaint, not the place
        "Observations/Site Visit": NO_GRADE,
        "Emergency Response": NO_GRADE,
        NO_RATING: NO_GRADE,
    }
)

AGENCY = Agency(
    id="pima-county",
    name="Pima County Consumer Health and Food Safety",
    area="Tucson and Pima County, Arizona",
    state="AZ",
    page_url=f"{PORTAL.site}/",
    statuses=STATUSES,
    undefined=("Pass", "Approved", "Fail", "IHH"),
    fetch=PORTAL.fetch,
    read=PORTAL.read,
    caution=(
        "The county closes a place at once for an imminent health hazard (IHH), but its site doesn't show closures. It "
        "lists only places with an active permit. Complaint Closed means the complaint was closed, not the place."
    ),
)
