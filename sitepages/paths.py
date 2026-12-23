SECTIONS = {
    "home": "",
    "about": "a-propos",
    "services": "services",
    "industries": "secteurs",
    "solutions": "solutions",
    "suppliers": "fournisseurs",
    "request": "demande",
    "partnerships": "partenariats",
    "opportunities": "opportunites",
    "insights": "analyses",
    "contact": "contact",
    "privacy": "confidentialite",
    "terms": "conditions",
    "supplier-policy": "conditions-fournisseurs",
}


def path_for(section, lang):
    segment = SECTIONS[section] if lang == "fr" else section
    return f"/{lang}/" if section == "home" else f"/{lang}/{segment}/"
