# Copyright (c) 2026 nm_health contributors
"""The items on Philadelphia's food inspection report, by number: its place pages print only the numbers.

As printed on the reports its place pages link to, December 2026. Numbers past the last item are under one heading there.
"""

RISK_ITEMS = 27  # up to here the form says "Foodborne illness risk factors and public health interventions"
LAST_ITEM = 56
ORDINANCES = "Philadelphia Ordinances"  # printed beside "56+": tobacco, plan review, nutrition and litter rules
ITEMS = {
    "1": "Certification by accredited program, compliance with Code, or correct responses",
    "2": "Management awareness; policy present",
    "3": "Proper use of reporting; restriction & exclusion",
    "4": "Proper eating, tasting, drinking, or tobacco use",
    "5": "No discharge from eyes, nose, and mouth",
    "6": "Hands clean & properly washed",
    "7": "No bare hand contact with RTE foods or approved alternate method properly followed",
    "8": "Adequate handwashing facilities supplied & accessible",
    "9": "Food obtained from approved source",
    "10": "Food received at proper temperature",
    "11": "Food in good condition, safe, & unadulterated",
    "12": "Required records available: shellstock tags, parasite destruction",
    "13": "Food separated & protected",
    "14": "Food-contact surfaces: cleaned & sanitized",
    "15": "Proper disposition of returned, previously served, reconditioned, & unsafe food",
    "16": "Proper cooking time & temperature",
    "17": "Proper reheating procedures for hot holding",
    "18": "Proper cooling time & temperature",
    "19": "Proper hot holding temperature",
    "20": "Proper cold holding temperature",
    "21": "Proper date marking & disposition",
    "22": "Time as a public health control; procedures & record",
    "23": "Consumer advisory provided for raw or undercooked foods",
    "24": "Pasteurized foods used; prohibited foods not offered",
    "25": "Food additives: approved & properly used",
    "26": "Toxic substances properly identified, stored & used",
    "27": "Compliance with variance, specialized process, & HACCP plan",
    "28": "Pasteurized eggs used where required",
    "29": "Water & ice from approved source",
    "30": "Variance obtained for specialized processing methods",
    "31": "Proper cooling methods used; adequate equipment for temperature control",
    "32": "Plant food properly cooked for hot holding",
    "33": "Approved thawing methods used",
    "34": "Thermometer provided & accurate",
    "35": "Food properly labeled; original container",
    "36": "Insects, rodents & animals not present; no unauthorized persons",
    "37": "Contamination prevented during food preparation, storage & display",
    "38": "Personal cleanliness",
    "39": "Wiping cloths: properly used & stored",
    "40": "Washing fruit & vegetables",
    "41": "In-use utensils: properly stored",
    "42": "Utensils, equipment & linens: properly stored, dried & handled",
    "43": "Single-use & single-service articles: properly stored & used",
    "44": "Gloves used properly",
    "45": "Food & non-food contact surfaces cleanable, properly designed, constructed, & used",
    "46": "Warewashing facilities: installed, maintained, & used; test strips",
    "47": "Non-food contact surfaces clean",
    "48": "Hot & cold water available; adequate pressure",
    "49": "Plumbing installed; proper backflow devices",
    "50": "Sewage & waste water properly disposed",
    "51": "Toilet facilities: properly constructed, supplied, & cleaned",
    "52": "Garbage & refuse properly disposed; facilities maintained",
    "53": "Physical facilities installed, maintained, & clean",
    "54": "Adequate ventilation & lighting; designated areas used",
    "56": 'Person in Control of premises has not posted "No Smoking" signs.',
}


def item_name(number: str) -> str:
    """What the form calls an item; a number it lacks is shown as the number."""
    return ORDINANCES if int(number) > LAST_ITEM else ITEMS.get(number, f"Item {number}")
