# Copyright (c) 2026 nm_health contributors
"""What each citation is about, in the same few plain words for every agency.

Why: docs/DESIGN.md#every-citation-gets-one-plain-subject
"""

import re
from enum import StrEnum


class Subject(StrEnum):
    """What a rule or checklist item is about; never a claim about what the inspector saw."""

    PESTS = "Pests and animals"  # them, their signs, and what keeps them out
    HANDWASHING = "Handwashing"  # hands, sinks, soap, gloves, bare-hand contact
    WORKERS = "Worker health and hygiene"  # illness, eating, smoking, hair, clothes, cleaning up vomit
    TEMPERATURE = "Food temperatures"  # held, cooked, cooled, reheated, thawed, or timed instead
    DATES = "Dates on food"  # ready-to-eat food with no date, or kept too long
    PROTECTION = "Protecting food"  # raw apart from ready-to-eat, covered, off the floor
    SOURCE = "Food source and condition"  # where it came from; spoiled, dented, adulterated
    LABELS = "Labels and warnings"  # names on containers, allergens, raw-food warnings
    CLEANING = "Cleaning and sanitizing"  # dishes, food equipment, sanitizer, wiping cloths
    EQUIPMENT = "Equipment and utensils"  # design, repair, storage, single-use items, thermometers
    WATER = "Water, plumbing and sewage"
    RESTROOMS = "Restrooms"
    BUILDING = "Building and garbage"  # floors, walls, light, air, clutter, garbage
    CHEMICALS = "Chemicals"  # cleaners, pesticides, medicines
    TRAINING = "Training and supervision"  # the person in charge, manager certificates, food handler cards
    PERMITS = "Permits, plans and signs"
    NOT_STATED = "Not stated"  # the agency gives only a count, a comment or "other"


# The national Food Code numbers its sections the same way in every edition, and most states keep the numbers. A section
# not listed itself takes the subject of its part ("4-501"), then its subpart's first digit ("4-5"), then its chapter.
SECTIONS_BY_SUBJECT = {
    Subject.PESTS: "6-202.13 6-202.15 6-202.16 6-501.111 6-501.112 6-501.115",
    Subject.HANDWASHING: """2-301 3-301.10 3-301.11 3-304.15 5-202.12 5-203.10 5-203.11 5-204.10 5-204.11 5-205.10
        5-205.11 6-301""",
    Subject.WORKERS: "2-2 2-302 2-303 2-304 2-4 2-5",
    Subject.TEMPERATURE: "3-202.10 3-202.11 3-4 3-501 4-301.11",
    Subject.DATES: "3-501.17 3-501.18",
    Subject.PROTECTION: "3-3",
    Subject.SOURCE: "3-1 3-2 3-402 3-404 3-7 3-8 6-404",
    Subject.LABELS: "3-302.12 3-6",
    Subject.CLEANING: """3-304.14 4-204.113 4-204.114 4-204.115 4-204.116 4-204.117 4-204.118 4-204.119 4-301.12 4-301.13
        4-302.13 4-302.14 4-303 4-501.14 4-501.15 4-501.16 4-501.17 4-501.18 4-501.19 4-501.20 4-501.21 4-501.22
        4-501.23 4-501.110 4-501.111 4-501.112 4-501.113 4-501.114 4-501.115 4-501.116 4-6 4-7 4-8""",
    Subject.EQUIPMENT: "3-304.12 4",
    Subject.WATER: "5",
    Subject.RESTROOMS: "5-203.12 5-501.17 6-202.14 6-302 6-402 6-501.19",
    Subject.BUILDING: "4-202.18 4-204.11 4-301.14 5-5 6",
    Subject.CHEMICALS: "7",
    Subject.TRAINING: "2-1",
    Subject.PERMITS: "3-502 3-503 8",
}
SECTIONS = {number: subject for subject, numbers in SECTIONS_BY_SUBJECT.items() for number in numbers.split()}
SECTION_NUMBER = re.compile(r"(?<![\d-])([2-8]) ?- ?((\d)\d\d)\.(\d+)")

# California's own food code, for counties that print only its numbers: the first section of each run and its subject.
CALIFORNIA = (
    ("113945", Subject.TRAINING),
    ("113949", Subject.WORKERS),
    ("113952", Subject.HANDWASHING),
    ("113967", Subject.SOURCE),
    ("113968", Subject.WORKERS),
    ("113973", Subject.HANDWASHING),
    ("113974", Subject.WORKERS),
    ("113980", Subject.SOURCE),
    ("113984", Subject.PROTECTION),
    ("113988", Subject.SOURCE),
    ("113992", Subject.PROTECTION),
    ("113996", Subject.TEMPERATURE),
    ("114021", Subject.SOURCE),
    ("114047", Subject.PROTECTION),
    ("114051", Subject.LABELS),
    ("114053", Subject.PROTECTION),
    ("114057", Subject.PERMITS),
    ("114060", Subject.PROTECTION),
    ("114081", Subject.EQUIPMENT),
    ("114087", Subject.LABELS),
    ("114095", Subject.CLEANING),
    ("114119", Subject.EQUIPMENT),
    ("114125", Subject.CLEANING),
    ("114130", Subject.EQUIPMENT),
    ("114135", Subject.CLEANING),
    ("114137", Subject.EQUIPMENT),
    ("114149", Subject.BUILDING),
    ("114153", Subject.EQUIPMENT),
    ("114171", Subject.WATER),
    ("114172", Subject.EQUIPMENT),
    ("114189", Subject.WATER),
    ("114244", Subject.BUILDING),
    ("114250", Subject.RESTROOMS),
    ("114252", Subject.BUILDING),
    ("114254", Subject.CHEMICALS),
    ("114256", Subject.BUILDING),
    ("114259", Subject.PESTS),
    ("114266", Subject.BUILDING),
    ("114276", Subject.RESTROOMS),
    ("114279", Subject.BUILDING),
    ("114380", Subject.PERMITS),
)
CALIFORNIA_NUMBER = re.compile(r"^CHSC (\d{6})")

# What names each subject in an item's own words, lower case, punctuation gone, "non food" written "nonfood". An item
# that lists several things is filed under the first it names; of two that start together, the longer.
WORDS = {
    Subject.NOT_STATED: r"""^(basic|intermediate|high priority) violations?\b|violations? s? ?found
        |violation of no stated|^inspector s? ?comments?|^comments?\b|^other( violations?( \d+ points)?)?$
        |^the report (marks|prints|is marked)|couldn t be read|exceeds regulatory requirements|violations? corrected
        |repeated violations|^critical item|^core item|^priority (foundation )?item|^non ?critical$
        |statutory requirement|multiple major critical|^philadelphia ordinances|^impoundment|^vc d$|^complaint
        |^what the inspector wrote|^reinspection|^submit additional documents""",
    Subject.PESTS: r"""\bpests?\b|insects?\b|rodents?\b|vermin|\bmice\b|\bmouse\b|\brats?\b|(cock)?roach(es)?\b
        |\bflies\b|\bfly\b|harborage|\banimals? (not|present|restricted|prohibited|control)|prohibiting animals
        |live animal|exterminat|outer opening|outside openings|entrance doors are self|air curtain""",
    Subject.HANDWASHING: r"""hand ?(wash|sink|dry|antiseptic|cleans|clean)\w*|\bhands\b|wash hands|bare hand
        |\bgloves?\b|lavator|prevent\w* contaminations? (from|by) hands|employee practices hand
        |post a sign at all handwash|when to wash|^cleaning procedure$|where to wash|\bsoap\b|disposable towels
        |food (worker|vendor)s? .{0,70}bare hand""",
    Subject.WORKERS: r"""employee health|management (and )?(food )?employee|conditional employee|vomit|diarrh
        |\bill(ness)?\b|sick|tobacco|smoking|cigarette|\beating|to eat drink|personal cleanliness|personal hygiene
        |hygienic|\bhair\b|jewelry|fingernail|outer (clothing|garment)|discharges? from|personnel clean|infected
        |communicable|bandage|log to record employee|employee (cleanliness|hygiene|items|personal|practices)
        |restriction and exclusion
        |^responsibilities of pic$""",
    Subject.TEMPERATURE: r"""(hot|cold)( and| or| &)?( hot| cold)? hold\w*
        |(cold|hot|tcs|phf\w*|potentially hazardous) (tcs )?foods?( item| s)?( is| are)?( to be)?( not)?( kept| held| stored under| cooled| cooked| reheated| at proper| properly cooled| thawed)
        |cooling|are cooled|properly cooled|reheat\w*|heated to|\bcook(ing|ed) (time|temp|to|process)|\bcook temp
        |\bthaw\w*|slacking|time (only |alone )?as|time without temp|refrigerat\w*|hot storage
        |(proper|improper|food|holding|internal) temps?(erature)?s?\b(?! measuring)
        |temperature (control$|abuse|violation)|held at|degrees|frozen food|temperature logs|microwave cooking
        |cool cooked|foods? (phf )?(cold|hot) at
        |adequate equipment for temp""",
    Subject.DATES: r"""date ?mark\w*|\bdat(ed|ing)\b|ready to eat .*(date|disposition|discard)
        |discarding ready to eat|shelf life|expired (food|product)s?\b(?! permit)|drugs expired|disposition
        |seven days
        |refrigerated ready to eat""",
    Subject.PROTECTION: r"""contaminat\w*
        |food (is |was |not )*(separat|seperat|segregat|protect|stor|cover|display|prep)\w*
        |food supplies or equipment not protected|food contact with equipment|separat(ion|ed) (packag|of raw|raw)\w*
        |raw (meat|animal)s?|cross contam\w*|unpackaged food|(food on|off (of )?the) floor|elevate all food
        |stored (uncovered|directly (above|next|on))|consumer self|self service|fruits? (and )?vegetables?
        |re ?serv(ed|ice)|food additive|tasting|segregat\w*|raw (whole )?produce|handle in ice|ice used as""",
    Subject.SOURCE: r"""approved (food )?source|unapproved (or unknown )?source|food source
        |(food|ice) (shall be )?obtained|^food supplies$|unadult\w*|adulterat\w*|spoil\w*|wholesome
        |food in good condition|safe (and )?unad\w*|canned (food|good)s?|dented|swollen|package integrity
        |packages are to be in good|(required records available|compliance with) (molluscan )?shell\w*|shell ?stock
        |shellfish|parasit\w*|pasteuri[sz]ed|shell eggs|discard\w*|recondition|distressed|condemn
        |returned (food|unsafe)|proper disposition of returned|game animal|compliance with food law|prohibited substance""",
    Subject.LABELS: r"""\blabel\w*|consumer advisory|allerg\w*|common name|honestly presented|raw or undercooked
        |raw undercooked|misbrand\w*|standards? of identity|\bmenus?\b|nutrition\w*|calori\w*|trans fat
        |healthy eating|disclosure of|other forms of information|food storage (containers identified|common name)|working containers of food
        |juice packaged on premises""",
    Subject.CLEANING: r"""sanitiz\w*|sanitis\w*|ware ?wash\w*|dish ?wash\w*|dish ?machine|utensil washing
        |wiping cloth\w*|test(ing)? (strip|kit|paper|equipment|material|device)s?
        |chemical sanitiz(er test|ing solution)|equipment sanitation|surface temperature of dishes
        |(non)?food (ice )?contact surfaces? (of equipment )?((and |or )?utensils )?((is|are|properly|not|maintained|and|to be|s) )*(clean(?!ab)|wash|kept|sanit)\w*
        |(nonfood|food nonfood|nonfood food) (contact )?surfaces? clean(?!ab)|nonfood contact surfaces?$
        |equipment food contact surfaces (nonfood contact surfaces )?and utensils|cleaning frequency|clean to sight
        |three compartment|3 compartment|unclean|soiled|laundry|linens? launder|manual facilities inadequate
        |drainboard|hot water and chemical|\brinsing|wet cleaning|laundering|before use after cleaning
        |food surfaces returnables|have an approved chlorine
        |food contact surfaces (and returnables|of cooking equipment)|cleanliness of|(^clean|^keep) nonfood contact|cooking and baking equipment|contamination from wiping""",
    Subject.EQUIPMENT: r"""equipment|utensils?|single (use|service)|thermomet\w*|themomet\w*
        |(food )?temperature measuring|thermocouple|contact surfaces?|cutting (surface|board)|cleanable|small ?wares
        |good repair and proper|in use|linens?\b|nsf|compressed gas|(pressuri[sz]ed|restrain\w* pressuri[sz]ed) c
        |carbon dioxide|sponge|appliance|scoop|ice machine|air dry\w*|wet stacked|stacked wet|gasket|can opener
        |storage of clean sanitized equipment|^sanitized equipment or utensil|(kitchen|table)ware|^characteristics
        |^materials|cold and hot holding equipment|wooden surfaces|dipper well|^provide containers|sinks used for""",
    Subject.WATER: r"""plumbing|back ?flow|back siphon|anti siphon|cross connect\w*|sewage|waste ?water|liquid waste
        |hot (and |or )?cold(running )?water|hot (running )?water|cold water|\bwater\b|grease (trap|interceptor)
        |\bdrains?\b|air gap|service sink|mop sink|\bhose|faucet|floor (drain|sink)|valve|vacuum breaker
        |\bleak(s|ed|ing)?\b|system maintained in good repair|approved system and cleanable
        |equipment maintenance (plumbing|direct connection)
        |food preparation area food storage area or other""",
    Subject.RESTROOMS: r"""toilet\w*|toliet\w*|rest ?rooms?|bathroom|urinal""",
    Subject.BUILDING: r"""floors?\b|walls?\b|ceilings?|physical facilit\w*|premises|ventilat\w*|\blight(s|ing)?\b
        |garbage|refuse|trash|dumpster|litter|locker|dressing (room|area)
        |(living|sleeping) (area|quarter|accommodation)|unnecessary (item|person|equip)|\bhoods?\b|designated areas?
        |repairing|cleaning frequency and restrictions|maintenance tools|\bmops?\b|surface characteristics
        |facility (sanitation|maintenance)|unauthorized person|laundry facilit|custodial|janitorial
        |air (ducts|conditioning)|waste bin|cleaning of plumbing fixtures|leakproof non absorbent|receptacles?
        |nuisance|exhaust|exterior|outdoor areas|safety exit|gas or vapor|maintenance items""",
    Subject.CHEMICALS: r"""toxic\w*|chemicals?\b|poison\w*|pesticide\w*|tracking powder|medicine\w*|cleaning agents?
        |first aid supplies|personal care items|working containers|common name.{1,9}working containers
        |separation from food equipment|^identifying information|^storage separation|^restriction|^conditions of use""",
    Subject.TRAINING: r"""allergen (awareness )?training|person in charge|\bpic\b|charge present|demonstrat\w*|certifi\w*|sanitation certif\w*
        |food (handler|manager|worker card)s?|food (protection|safety) (manager|certif|train|course|knowledge)\w*
        |\btrain(ing|ed)\b|supervis\w*|knowledge|accredited program|management (and )?(personnel|awareness)
        |^assignment""",
    Subject.PERMITS: r"""\bpermits?\b|\blicen[sc]es?\b|haccp|varianc\w*|plan review|\bplans?\b|\bsign(s|age)?\b
        |\bpost(ed|ing)\b|poster|\brecords?\b|inspection report|summary report|letter grade|grade card
        |specialized process\w*|reduced oxygen|(approved|written) procedures|compliance with|closure
        |certificate of occup\w*|mobile food|commissary|choking|imminent health|intent to suspend
        |properly identified|identification on|business name|registration|flavored tobacco|smoke free
        |indoor clean air|smok\w* .{0,30}allowed|inform smokers""",
}
NAMED = tuple((subject, re.compile(re.sub(r"\n\s*", "", words))) for subject, words in WORDS.items())
NOT_WORDS = re.compile(r"[^a-z0-9]+")
# Cincinnati prints the form's chapter first: "X. Chemical - Storage". The rest says more, except under "I. Employee Health".
CHAPTER = re.compile(r"^(?!I\. )[IVX]+\. .+? - ")


def _by_section(printed: str) -> Subject | None:
    found = SECTION_NUMBER.search(printed)
    if found is None:
        return None
    chapter, part, group, section = found.groups()
    narrowest_first = (f"{chapter}-{part}.{section}", f"{chapter}-{part}", f"{chapter}-{group}", chapter)
    return next((SECTIONS[number] for number in narrowest_first if number in SECTIONS), None)


def _by_california_number(code: str) -> Subject | None:
    found = CALIFORNIA_NUMBER.match(code)
    if found is None:
        return None
    return next((subject for first, subject in reversed(CALIFORNIA) if first <= found[1]), None)


def _plain(text: str) -> str:
    return NOT_WORDS.sub(" ", text.lower()).strip().replace("non food", "nonfood")


def _first_named(text: str) -> Subject | None:
    plain = _plain(text)
    found = ((match.start(), -len(match[0]), subject) for subject, words in NAMED if (match := words.search(plain)))
    first = min(found, default=None)
    return first[-1] if first else None


def _by_words(text: str) -> Subject | None:
    return _first_named(CHAPTER.sub("", text)) or _first_named(text)


def subject_of(code: str, text: str) -> Subject | None:
    """What a citation is about, from its rule's number, else its wording; None when neither is one we know."""
    return _by_section(code) or _by_california_number(code) or _by_section(text[:40]) or _by_words(text)
