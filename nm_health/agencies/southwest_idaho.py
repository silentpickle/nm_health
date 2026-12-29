# Copyright (c) 2026 nm_health contributors
"""Southwest Idaho (Nampa, Caldwell and around): violations, with the rating withheld."""

from nm_health.agencies.hedgehog import Portal
from nm_health.agencies.record import Agency
from nm_health.statuses import NO_GRADE, status_table

NO_RESULT = "No overall result given"
PORTAL = Portal(
    "https://swdh3.hedgerowsoftware.com",
    "740ffdbb-3436-43c6-ace5-eb107c5061e7",
    NO_RESULT,
    hidden="INFO_REDACTED",
)

AGENCY = Agency(
    id="southwest-idaho",
    name="Southwest District Health",
    area="Nampa, Caldwell and southwest Idaho",
    state="ID",
    page_url=f"{PORTAL.site}/",
    statuses=status_table({NO_RESULT: NO_GRADE}),
    fetch=PORTAL.fetch,
    read=PORTAL.read,
    caution="The district withholds its ratings and doesn't show closures, so this lists only the violations found.",
)
