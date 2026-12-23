"""One scoped projection for both the on-screen dashboard and CSV file."""

import csv
from collections import Counter, defaultdict
from datetime import UTC, datetime, time
from itertools import groupby

from django import forms
from django.db.models import Count, Exists, Min, OuterRef, Q
from django.http import HttpResponse
from django.utils import timezone

from accounts.models import Membership
from cases.labels import STATES
from cases.models import Case
from core.i18n import tr
from sitepages.models import Country, Taxon
from sourcing.models import RFQ, Quote
from suppliers.models import SupplierProfile, statuses

from .services import audit


class Filters(forms.Form):
    start = forms.DateField(
        required=False, widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"})
    )
    end = forms.DateField(
        required=False, widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"})
    )
    country = forms.ModelChoiceField(queryset=Country.objects.none(), required=False)
    status = forms.ChoiceField(required=False)
    activity = forms.ChoiceField(required=False)
    supplier = forms.ChoiceField(required=False)
    industry = forms.ModelChoiceField(queryset=Taxon.objects.none(), required=False)
    client = forms.IntegerField(required=False, min_value=1, max_value=2**63 - 1)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        f = self.fields
        f["start"].label = tr("From", "Du")
        f["end"].label = tr("Through", "Au")
        f["country"].label = tr("Delivery or operating country", "Pays de livraison ou d’activité")
        f["country"].queryset = Country.objects.all()
        f["industry"].label = tr("Supplier industry", "Secteur du fournisseur")
        f["industry"].queryset = Taxon.objects.filter(kind="industry")
        f["client"].label = tr("Client number", "Numéro du client")
        f["status"].label = tr("Request status", "État de la demande")
        f["status"].choices = [("", "—")] + [(k, tr(*v)) for k, v in STATES.items() if k != "draft"]
        f["activity"].label = tr("Assignment activity", "Activité de la mission")
        f["activity"].choices = [
            ("", "—"),
            ("active", tr("Active assignments", "Missions actives")),
            ("complete", tr("Completed", "Terminées")),
            ("pending", tr("Awaiting opening", "En attente d’ouverture")),
            ("quoted", tr("With quotations", "Avec offres")),
        ]
        f["supplier"].label = tr("Verification", "Vérification")
        f["supplier"].choices = [("", "—")] + list(statuses().items())

    def clean(self):
        data = super().clean()
        if data.get("start") and data.get("end") and data["start"] > data["end"]:
            raise forms.ValidationError(tr("Check the period.", "Vérifiez la période."))
        return data


def cohort(rows, field, filters):
    if filters["start"]:
        rows = rows.filter(
            **{f"{field}__gte": datetime.combine(filters["start"], time.min, tzinfo=UTC)}
        )
    if filters["end"]:
        rows = rows.filter(
            **{f"{field}__lte": datetime.combine(filters["end"], time.max, tzinfo=UTC)}
        )
    return rows


def group(rows, field):
    return (
        rows.exclude(**{field + "__isnull": True})
        .order_by(field)
        .values_list(field)
        .annotate(total=Count("pk", distinct=True))
    )


def industry_map():
    """Include every ancestor's industries for arbitrarily nested categories."""
    parents = {}
    direct = defaultdict(set)
    for code, parent, industry in Taxon.objects.order_by().values_list(
        "code", "parent_id", "industries"
    ):
        parents[code] = parent
        if industry:
            direct[code].add(industry)
    result = {}
    for code in parents:
        seen = set()
        industries = set()
        ancestor = code
        while ancestor and ancestor not in seen:
            seen.add(ancestor)
            industries.update(direct[ancestor])
            ancestor = parents.get(ancestor)
        result[code] = industries
    return result


def industry_totals(rows, lang, mapping):
    # Count each supplier once per industry even when capabilities overlap.
    pairs = rows.order_by("pk").values_list("pk", "capabilities").iterator()
    counts = Counter()
    for _, grouped in groupby(pairs, key=lambda pair: pair[0]):
        counts.update({code for _, capability in grouped for code in mapping.get(capability, ())})
    return [
        (row.code, row.label(lang), counts[row.code])
        for row in Taxon.objects.filter(code__in=counts)
    ]


def report(member, filters, lang):
    cases = cohort(
        Case.objects.filter(staff=member.organization, submitted_at__isnull=False),
        "submitted_at",
        filters,
    )
    suppliers = cohort(SupplierProfile.objects.all(), "created_at", filters)
    if filters["country"]:
        cases = cases.filter(country=filters["country"])
        suppliers = suppliers.filter(countries=filters["country"])
    if filters["status"]:
        cases = cases.filter(status=filters["status"])
    consultations = RFQ.objects.filter(case_id=OuterRef("pk"), issued__isnull=False).exclude(
        status="superseded"
    )
    activity = filters.get("activity")
    if activity == "active":
        cases = cases.filter(status__in=["assigned", "active"])
    elif activity == "complete":
        cases = cases.filter(status__in=["completed", "closed"])
    elif activity == "pending":
        cases = cases.filter(Exists(consultations.filter(status="open")))
    elif activity == "quoted":
        cases = cases.filter(Exists(consultations.filter(invitations__quote__isnull=False)))
    if filters["client"]:
        cases = cases.filter(organization_id=filters["client"])
    if filters["supplier"]:
        suppliers = suppliers.filter(status=filters["supplier"])
    mapping = industry_map()
    if filters["industry"]:
        matches = [
            code for code, industries in mapping.items() if filters["industry"].pk in industries
        ]
        suppliers = suppliers.filter(capabilities__in=matches)
    suppliers = SupplierProfile.objects.filter(pk__in=suppliers)
    rfqs = RFQ.objects.filter(case__in=cases, issued__isnull=False).exclude(status="superseded")
    cards = [
        ("", tr("Requests", "Demandes"), cases.count()),
        ("", tr("Clients", "Clients"), cases.values("organization_id").distinct().count()),
        (
            "active",
            tr("Active assignments", "Missions actives"),
            cases.filter(status__in=["assigned", "active"]).count(),
        ),
        (
            "complete",
            tr("Completed", "Terminées"),
            cases.filter(status__in=["completed", "closed"]).count(),
        ),
        (
            "pending",
            tr("Consultations awaiting opening", "Consultations en attente d’ouverture"),
            rfqs.filter(status="open").count(),
        ),
        (
            "quoted",
            tr("Quotations received", "Offres reçues"),
            Quote.objects.filter(invitation__rfq__in=rfqs).count(),
        ),
        ("", tr("Suppliers", "Fournisseurs"), suppliers.count()),
        (
            "",
            tr("Active staff today", "Personnel actif à ce jour"),
            Membership.objects.filter(
                organization=member.organization, active=True, user__is_active=True
            ).count(),
        ),
    ]
    supplier_states = statuses()
    breakdown = [
        (
            tr("Request status", "État de la demande"),
            [(k, tr(*STATES[k]), n) for k, n in group(cases, "status")],
            "status",
        ),
        (
            tr("Supplier status", "État du fournisseur"),
            [(k, supplier_states[k], n) for k, n in group(suppliers, "status")],
            "supplier",
        ),
        (
            tr("Operating country", "Pays d’activité"),
            [
                (row.code, row.label(lang), row.n)
                for row in Country.objects.filter(suppliers__in=suppliers)
                .annotate(n=Count("suppliers", distinct=True))
                .order_by("code")
            ],
            "country",
        ),
        (
            tr("Supplier industry", "Secteur du fournisseur"),
            industry_totals(suppliers, lang, mapping),
            "industry",
        ),
    ]
    cases = cases.annotate(
        first_issue=Min("rfqs__issued", filter=~Q(rfqs__status="superseded")),
        pending=Count(
            "rfqs", distinct=True, filter=Q(rfqs__status="open", rfqs__issued__isnull=False)
        ),
        receipts=Count(
            "rfqs__invitations__quote",
            distinct=True,
            filter=Q(rfqs__issued__isnull=False) & ~Q(rfqs__status="superseded"),
        ),
    )
    cases = cases.only(
        "reference",
        "organization_id",
        "submitted_at",
        "completed_at",
        "status",
        "country_id",
        "currency",
        "updated_at",
    ).order_by("-updated_at", "-pk")
    return {
        "stats": [(label, count) for _, label, count in cards],
        "cards": cards,
        "breakdown": breakdown,
        "cases": cases,
        "columns": [
            tr("Reference", "Référence"),
            "Client",
            tr("Submitted", "Envoyée") + " UTC",
            tr("Status", "État"),
            tr("Country", "Pays"),
            tr("Budget currency", "Devise du budget"),
            tr("Days to completion", "Jours avant achèvement"),
            tr("Hours to first current RFQ", "Heures avant la première consultation en vigueur"),
            tr("Awaiting opening", "En attente d’ouverture"),
            tr("Quotations received", "Offres reçues"),
            tr("Last update", "Mise à jour") + " UTC",
        ],
    }


def project(case):
    days = (case.completed_at - case.submitted_at).days if case.completed_at else "—"
    return [
        case.reference,
        case.organization_id,
        case.submitted_at.isoformat(timespec="seconds"),
        case.status_label,
        case.country_id or "—",
        case.currency or "—",
        days,
        round((case.first_issue - case.submitted_at).total_seconds() / 3600, 2)
        if case.first_issue
        else "—",
        case.pending,
        case.receipts,
        case.updated_at.isoformat(timespec="seconds"),
    ]


def safe(value):
    """Defend against spreadsheet formulas, including hidden leading whitespace."""
    value = str(value)
    if value.lstrip().startswith(("=", "+", "-", "@", "＝", "＋", "－", "＠")) or value.startswith(
        ("\t", "\r", "\n")
    ):
        return "'" + value
    return value


def export(request, form, report):
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = 'attachment; filename="apa-operations.csv"'
    writer = csv.writer(response, quoting=csv.QUOTE_ALL)

    def write(*row):
        writer.writerow([safe(value) for value in row])

    write("APA Group", request.lang, timezone.now().isoformat(), "UTC")
    for field in form:
        write(field.label, field.value() or "—")
    for label, count in report["stats"]:
        write(label, count)
    for title, items, _ in report["breakdown"]:
        for code, label, count in items:
            write(title, code, label, count)
    write(*report["columns"])
    for case in report["cases"].iterator():
        write(*project(case))
    audit(request.user, "report_export", request.membership)
    return response
