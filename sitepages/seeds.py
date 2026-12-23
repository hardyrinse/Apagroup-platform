"""Idempotent initial release. Existing records, including withdrawals, always win."""

import json
from pathlib import Path

from django.utils.text import slugify

ROOT = Path(__file__).parent

SECTIONS = {
    "home": (
        "Home",
        "Accueil",
        "Connecting procurement needs with strategic solutions across Africa",
        "Des solutions d’approvisionnement adaptées à vos besoins partout en Afrique",
    ),
    "about": (
        "About APA Group",
        "À propos d’APA Group",
        "Africa Procurement Advisory Group helps public institutions, development programmes, NGOs and businesses plan purchases and compare options. We work across sectors in Africa and consider international sources. Clients retain award and contracting authority unless a documented mandate provides otherwise.",
        "Africa Procurement Advisory Group aide les institutions publiques, les programmes de développement, les ONG et les entreprises à planifier leurs achats et à comparer les options. Notre champ d’action couvre plusieurs secteurs en Afrique et la recherche de fournisseurs à l’international. Le client reste responsable de l’attribution et de la signature des marchés, sauf mandat écrit contraire.",
    ),
    "services": (
        "Our services",
        "Nos services",
        "Explore our service divisions or search for a specific procurement need.",
        "Parcourez nos domaines d’intervention ou recherchez un besoin précis.",
    ),
    "industries": (
        "Industries we serve",
        "Secteurs d’activité",
        "Explore relevant services by sector. Select a sector to narrow your search.",
        "Découvrez les services adaptés à votre domaine. Sélectionnez un secteur pour affiner votre recherche.",
    ),
    "solutions": (
        "Procurement solutions",
        "Solutions d’approvisionnement",
        "Start with advice on technical requirements, source potential providers, coordinate a comparison or request implementation support. Select the step that fits your project.",
        "Demandez un conseil sur vos exigences techniques, recherchez des prestataires, coordonnez une comparaison ou sollicitez un suivi de la mise en œuvre. Choisissez l’étape adaptée à votre projet.",
    ),
    "suppliers": (
        "Supplier and vendor network",
        "Réseau de fournisseurs",
        "Register your capabilities and operating countries, submit evidence and follow your review. Registration does not guarantee verification, an invitation or a contract. Only invited, eligible suppliers can submit a quotation.",
        "Indiquez vos compétences et vos pays d’activité, déposez vos justificatifs et suivez l’examen de votre dossier. L’inscription ne garantit ni la validation du dossier, ni une invitation, ni l’obtention d’un contrat. Seuls les fournisseurs admissibles et invités peuvent déposer une offre.",
    ),
    "request": (
        "Request procurement support",
        "Demander un accompagnement",
        "Start a request and track your progress.",
        "Créez une demande et suivez son traitement.",
    ),
    "partnerships": (
        "Strategic partnerships",
        "Partenariats stratégiques",
        "Describe the collaboration you propose, your area of expertise and the intended geographic scope. Keep confidential documents out of this form.",
        "Précisez la collaboration envisagée, votre domaine d’expertise et la zone géographique concernée. Ne transmettez aucun document confidentiel ici.",
    ),
    "opportunities": (
        "Projects and opportunities",
        "Projets et opportunités",
        "Explore published opportunities and register your interest. Expressing interest does not grant the right to quote.",
        "Consultez les opportunités publiées et manifestez votre intérêt. Cette démarche ne donne pas le droit de déposer une offre.",
    ),
    "insights": (
        "Insights and market intelligence",
        "Analyses et veille de marché",
        "Read reviewed analysis on African procurement and international sourcing.",
        "Consultez nos analyses vérifiées sur les achats en Afrique et la recherche de fournisseurs à l’international.",
    ),
    "contact": (
        "Contact APA Group",
        "Contacter APA Group",
        "Tell us about your procurement needs. For existing cases, use your private portal to share specifications or documents.",
        "Décrivez vos besoins en matière d’achats. Pour les dossiers en cours, transmettez vos documents ou spécifications depuis votre espace privé.",
    ),
}
for k, en, fr in [
    ("privacy", "Privacy policy", "Politique de confidentialité"),
    ("terms", "Terms and conditions", "Conditions générales"),
    (
        "supplier-policy",
        "Supplier engagement and disclaimers",
        "Conditions de participation des fournisseurs et avertissements",
    ),
]:
    SECTIONS[k] = (
        en,
        fr,
        "This page is awaiting approval. Contact APA Group with any questions.",
        "Cette page est en attente de validation. Contactez APA Group pour toute question.",
    )

INDUSTRIES = {
    "public": ("Public institutions", "Institutions publiques", "ABCEFIJ"),
    "development": (
        "Development and humanitarian aid",
        "Développement et aide humanitaire",
        "AEGHIJK",
    ),
    "infrastructure": ("Infrastructure and energy", "Infrastructures et énergie", "BCDHJL"),
    "health": ("Healthcare", "Santé", "BCEFIK"),
    "digital": ("Technology and communications", "Technologies et communications", "ABCFJ"),
    "agriculture": ("Agriculture and food", "Agriculture et alimentation", "BDGHK"),
    "mining": ("Mining and industry", "Mines et industrie", "CDHJL"),
}


def pair(data):
    en, fr, *body = data
    return dict(
        name_en=en,
        name_fr=fr,
        body_en=body[0] if body else "",
        body_fr=body[1] if body else "",
        active=True,
        version=1,
        slug_en=slugify(en),
        slug_fr=slugify(fr),
    )


def seed(apps, db):
    def manager(model):
        return apps.get_model("sitepages", model).objects.using(db)

    for code, en, fr, af in json.loads((ROOT / "countries.json").read_text()):
        manager("Country").get_or_create(
            code=code, defaults=dict(name_en=en, name_fr=fr, is_african=af)
        )
    for code, data in SECTIONS.items():
        manager("Page").get_or_create(code=code, defaults=dict(kind="section", **pair(data)))
    for code, (en, fr, _) in INDUSTRIES.items():
        manager("Taxon").get_or_create(code=code, defaults=dict(kind="industry", **pair([en, fr])))
    for code, data in json.loads((ROOT / "taxa.json").read_text()).items():
        div = len(code) == 1
        defaults = dict(
            kind="division" if div else "category", parent_id=None if div else code[0], **pair(data)
        )
        obj, created = manager("Taxon").get_or_create(code=code, defaults=defaults)
        if created and div:
            obj.industries.set([k for k, (_, _, codes) in INDUSTRIES.items() if code in codes])
