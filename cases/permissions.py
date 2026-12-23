from django.db.models import Q

from core.models import Document

from .models import Case, Event
from .services import visible_cases


def visible_documents(membership, case):
    # Replaced draft specifications were never submitted for staff review.
    documents = Document.objects.for_object(case)
    if membership.role == "client":
        return documents
    latest = documents.filter(classification="specification").order_by("-version").values("pk")[:1]
    return documents.filter(Q(classification="shared") | Q(pk__in=latest))


def can_download(membership, parent, doc):
    if membership.role not in ("client", "officer"):
        return False
    if isinstance(parent, Event):
        if membership.role == "client" and not parent.released:
            return False
        return visible_cases(membership).filter(pk=parent.case_id).exists()
    if (
        not isinstance(parent, Case)
        or not visible_documents(membership, parent).filter(pk=doc.pk).exists()
    ):
        return False
    return visible_cases(membership).filter(pk=parent.pk).exists()
