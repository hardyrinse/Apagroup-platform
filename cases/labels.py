"""Interface labels. Never translate submitted procurement text."""

from django.utils.translation import get_language


def label(pair):
    return pair[1] if get_language() == "fr" else pair[0]


STATES = {
    "draft": ("Draft", "Brouillon"),
    "submitted": ("Submitted", "Demande reçue"),
    "review": ("In review", "En cours d’examen"),
    "clarification": ("Clarification needed", "Précision requise"),
    "assigned": ("Assigned", "Attribuée à un responsable"),
    "active": ("In progress", "En cours"),
    "completed": ("Completed", "Terminée"),
    "closed": ("Closed", "Clôturée"),
    "cancelled": ("Cancelled", "Annulée"),
}

KINDS = {"advisory": ("Advisory", "Conseil"), "sourcing": ("Sourcing", "Recherche de fournisseurs")}

EVENTS = {
    "submit": ("Request received", "Demande reçue"),
    "review": ("Review started", "Examen commencé"),
    "clarify": ("Clarification requested", "Précision demandée"),
    "reply": ("Clarification provided", "Précision apportée"),
    "cancel": ("Request cancelled", "Demande annulée"),
    "assign": ("Team assigned", "Équipe affectée"),
    "start": ("Work started", "Mission commencée"),
    "message": ("Message", "Message"),
    "note": ("Internal note", "Note interne"),
    "instruction": ("Instruction recorded", "Instruction enregistrée"),
    "plan": ("Planned milestone", "Jalon prévu"),
    "delivery": ("Delivery recorded", "Livraison enregistrée"),
    "exception": ("Exception", "Incident"),
    "complete": ("Work completed", "Mission terminée"),
    "feedback": ("Completion review", "Avis de fin de mission"),
    "close": ("Case closed", "Dossier clôturé"),
    "file": ("New shared document", "Nouveau document partagé"),
}
