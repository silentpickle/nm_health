# Copyright (c) 2026 nm_health contributors
"""McKinney, Texas: demerits for each inspection, one column per rule."""

from collections.abc import Iterator
from datetime import date
from pathlib import Path

from nm_health.agencies.collect import Row, Saver, local_day, number, save_arcgis, saved_rows, slugged, text
from nm_health.agencies.record import Agency, Finding, Visit
from nm_health.statuses import GOOD, Doors, Meaning, State, status_table

LAYER = "https://maps.mckinneytexas.org/mckinney/rest/services/MapServices/FoodPermitsAndInspections/MapServer/4"
FILE = "inspections"
TIME_ZONE = "America/Chicago"
PRIORITY_DEMERITS = 3  # what one priority violation costs
# City code section 46 (2019): 31 or more closes the place until a re-inspection finds 20 or fewer.
MOST_TO_REOPEN, FEWEST_TO_CLOSE = 20, 31
LOW, MIDDLE, HIGH = "0 to 20 demerits", "21 to 30 demerits", "31 or more demerits"
STATUSES = status_table(
    {
        LOW: GOOD,
        MIDDLE: Meaning(State.FIXES_OWED, Doors.UNKNOWN),
        HIGH: Meaning(State.FAILING, Doors.UNKNOWN),
    }
)
RULES = (
    "temp_cooling_time,temp_cold_holding,temp_hot_holding,temp_cooking_time,reheating_procedure,"
    "time_as_health_control,approved_source,food_received_at_temp,food_separated_protected,food_surfaces_returnables,"
    "condition_of,knowledge_and_reporting,proper_restriction_exclusion,hands_clean_washed,no_bare_hands,"
    "pastuerized_foods,food_additives,toxic_substances,approved_water_source,approved_sewage,certified_food_manager,"
    "food_handler_cards,available_hot_cold_water,available_records,compliance_with_variance,consumer_advisories,"
    "proper_cooling_method,proper_date_marking,thermometers_accurate,food_establishment_permit,handwashing_facilities,"
    "cleanable_surfaces,warewashing_facilities,no_insect_contamination,personal_cleanliness,wiping_cloths,"
    "environmental_contamination,approved_thawing,utensils_and_linens,single_service_use,original_container_labeling,"
    "nonfood_surfaces_clean,adequate_ventilation_lighting,garbage_and_refuse,physical_facilities_maintained,"
    "toilet_facilities,other_violations"
)


def fetch(saver: Saver, since: date) -> None:
    """Save finished inspections since the date. The comments name managers, so they are never fetched."""
    about = "inspection_number,link_number,permitted_name,main_address,main_address2,actual_end_date"
    columns = f"{about},purpose_of_inspection,total_score,{RULES}"
    save_arcgis(saver, LAYER, FILE, columns=columns, where=f"actual_end_date >= DATE '{since}'")


def read(folder: Path) -> Iterator[Visit]:
    """One visit per row that has a total."""
    for row in saved_rows(folder, FILE):
        if text(row, "total_score"):
            yield _visit(row)


def _result(demerits: int) -> str:
    if demerits >= FEWEST_TO_CLOSE:
        return HIGH
    return MIDDLE if demerits > MOST_TO_REOPEN else LOW


def _findings(row: Row) -> Iterator[Finding]:
    for rule in RULES.split(","):
        demerits = number(row, rule)
        if demerits:
            words = rule.replace("_", " ").capitalize()
            yield Finding(f"{words} ({demerits:g} points)", serious=demerits >= PRIORITY_DEMERITS)


def _visit(row: Row) -> Visit:
    point = row.get("geometry") or {}
    name, address = text(row, "permitted_name"), text(row, "main_address")
    permit, where = text(row, "link_number"), text(row, "main_address2")
    return Visit(
        id=text(row, "inspection_number"),
        place_id=permit or slugged(name, address),
        name=name,
        address=address,
        city="McKinney",
        zip=where.rpartition(" ")[2],
        lat=number(point, "y"),
        lng=number(point, "x"),
        date=local_day(row, "actual_end_date", TIME_ZONE),
        order=str(row["actual_end_date"]),
        kind=text(row, "purpose_of_inspection").partition(" - ")[2],
        score=text(row, "total_score"),
        result=_result(int(row["total_score"])),
        link=f"{LAYER}/query?where=inspection_number=%27{text(row, 'inspection_number')}%27&outFields=*&f=html",
        findings=tuple(_findings(row)),
    )


AGENCY = Agency(
    id="mckinney",
    name="City of McKinney Health Compliance",
    area="McKinney, Texas",
    state="TX",
    page_url="https://www.mckinneytexas.org/health",
    statuses=STATUSES,
    fetch=fetch,
    read=read,
    caution=(
        "The city counts demerits, so 0 is the best score. Its code closes a place at 31 or more until it is "
        "re-inspected, but the data doesn't say when a place shut or reopened."
    ),
)
