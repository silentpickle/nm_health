# Copyright (c) 2026 nm_health contributors
"""Which rows of a state's list aren't food places at all, where the list doesn't say.

Why: docs/DESIGN.md#only-food-inspections
"""

import re

# Names no food place carries, seen in thousands of rows. A hotel's or a campground's name can't tell: some serve food.
OTHER_NAMES = re.compile(
    r"TATTOO|PIERCING"
    r"|\bMOBILE HOME|\bTRAILER (?:PARK|COURT|COMMUNITY|ESTATES?|VILLAGE)"
    r"|\b(?:POOLS?|POOL ?/ ?SPA|SPLASH PAD)\b(?:[ #\d()-]|INDOOR|OUTDOOR)*$",
    re.IGNORECASE,
)
# What Wyoming cites at pools, in its own words.
POOL_RULES = re.compile(
    r"chlorine|bromine|^alkalinity|^calcium hardness|^cyanuric|^pH$|aquatic feature|recirculation system"
    r"|^lifeguards|^depth markings|^deck surfaces|water quality parameters|entrapment",
    re.IGNORECASE,
)
# What North Dakota cites at hotels and motels.
LODGING_RULES = re.compile(r"guest room|sleeping room|^mattress|^smoke detect|exit lighting", re.IGNORECASE)
FOOD_RULE = re.compile(r"\bfood\b", re.IGNORECASE)  # one visit may cover a hotel's rooms and its kitchen
# Every item of Kentucky's food form that its lists have shown. Each other program has a form with other items.
KENTUCKY_FOOD_FORM = frozenset(
    {
        "COMPLIANCE WITH VARIANCE, SPECIALIZED PROCESS & HACCP PLAN",
        "CONSUMER ADVISORY PROVIDED FOR RAW & UNDERCOOKED FOODS",
        "FOOD ADDITIVES, APPROVED AND PROPERLY USED",
        "FOOD IN GOOD CONDITION, SAFE, AND UNADULTERATED",
        "FOOD OBTAINED FROM APPROVED SOURCE",
        "FOOD RECEIVED AT PROPER TEMPERATURE",
        "FOOD-CONTACT SURFACES: CLEANED AND SANITIZED",
        "GLOVES USED PROPERLY",
        "HANDS CLEAN AND PROPERLY WASHED",
        "INSECTS, RODENTS AND ANIMALS NOT PRESENT",
        "MANAGEMENT, FOOD EMPLOYEE AND CONDITIONAL EMPLOYEE; KNOWLEDGE, RESPONSIBILIITES AND REPORTING",
        "NO BARE HAND CONTACT WITH READY-TO-EAT FOODS OR APPROVED ALTERNATE METHOD FOLLOWED",
        "NO DISCHARGE FROM EYES, NOSE OR THROAT",
        "PASTEURIZED EGG AND MILK PRODUCTS USED WHEN REQUIRED",
        "PASTEURIZED FOOD USED: PROHIBITED FOODS NOT OFFERED",
        "PERSON IN CHARGE PRESENT, DEMONSTRATES KNOWLEDGE, AND PERFORMS DUTIES",
        "PLUMBING INSTALLED; PROPER BACKFLOW DEVICES",
        "PROPER COLD HOLDING TEMPERATURES",
        "PROPER COOKING TIME AND TEMPERATURE",
        "PROPER COOLING TIME AND TEMPERATURE",
        "PROPER DATE MARKING AND DISPOSITION",
        "PROPER DISPOSITION OF RETURNED, PREVIOUSLY SERVED, RECONDITIONED AND UNSAFE FOOD",
        "PROPER EATING, TASTING, DRINKING, OR TOBACCO USE",
        "PROPER HOT HOLDING TEMPERATURES",
        "PROPER REHEATING PROCEDURES FOR HOT HOLDING",
        "PROPER USE OF RESTRICTION AND EXCLUSION",
        "REQUIRED RECORDS, SHELLSTOCK TAGS, PARASITE DESTRUCTION",
        "RESPONSE PROCEDURES FOR VOMITING AND DIARRHEAL EVENTS",
        "SEWAGE AND WASTEWATER PROPERLY DISPOSED",
        "TIME AS A PUBLIC HEALTH CONTROL: PROCEDURES AND RECORDS",
        "TOXIC SUBSTANCES PROPERLY IDENTIFIED, STORED, USED",
        "VARIANCE OBTAINED FOR SPECIALIZED PROCESSING METHODS",
        "WATER AND ICE FROM AN APPROVED SOURCE",
        "Adequate hand washing facilities supplied and accessible",
        "Adequate ventilation and lighting",
        "Approved thawing methods used",
        "Certified food protection manager",
        "Contamination prevented during food preparation, storage and display",
        "Food and nonfood-contact surfaces cleanable, properly designed, constructed, and used",
        "Food properly labeled; original container",
        "Food separated and protected",
        "Food stored covered",
        "Garbage/refuse properly disposed; facilities maintained",
        "Hot and cold water available; adequate pressure; plumbing maintained",
        "In-use utensils, properly stored",
        "Nonfood-contact surfaces clean",
        "Personal cleanliness; hair restraints",
        "Physical facilities installed, maintained and clean",
        "Plant food properly cooked for hot holding",
        "Posted: Permit/Inspection/Hand washing",
        "Proper cooling methods used; adequate equipment for temperature control",
        "Single use/single service articles: properly stored, used",
        "Thermometers provided and accurate",
        "Toilet facilities: properly constructed, supplied, cleaned",
        "Utensil, equipment and linens: properly stored, dried, handled",
        "Ware washing facilities: installed, maintained, used, test strips",
        "Washing fruits and vegetables",
        "Wiping cloths: properly used and stored",
    }
)
