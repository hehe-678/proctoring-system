from decimal import Decimal

from django.contrib.auth.decorators import login_required
from django.db.models import Exists, OuterRef
from django.db.models.functions import Now
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from exams.models import ExamSession

from .models import Registration
from .services import (
    ConfirmationRequired, HandoffBusy, RegistrationDenied, availability, confirmation,
    database_now, phase, register, required_arrival, withdraw,
)


def sessions_with_capacity():
    occupied = Registration.objects.filter(session_id=OuterRef("pk"), status=Registration.Status.ACCEPTED)
    return ExamSession.objects.annotate(observed_at=Now(), occupied=Exists(occupied))


@login_required
def catalog(request):
    sessions = sessions_with_capacity().filter(cancelled_at__isnull=True).order_by("date", "start_time", "pk")
    rows = ((s, required_arrival(s), availability(s, s.occupied, s.observed_at)) for s in sessions)
    return render(request, "registrations/catalog.html", {"sessions": rows})


@login_required
def session_detail(request, pk):
    return render_session(request, pk)


def render_session(request, pk, error=None, status=200):
    session = get_object_or_404(sessions_with_capacity(), pk=pk)
    state = availability(session, session.occupied, session.observed_at)
    own_record = session.registration_set.filter(student__user=request.user).order_by("-sequence").first()
    return render(request, "registrations/session.html", {
        "session": session, "arrival": required_arrival(session), "state": state,
        "confirmation": confirmation(request.user, session) if state == "confirm" and not error else None,
        "error": error, "own_record": own_record,
    }, status=status)


@login_required
@require_POST
def apply(request, pk):
    try:
        record = register(pk, request.user, request.POST.get("confirmation"))
    except ExamSession.DoesNotExist:
        raise Http404
    except ConfirmationRequired:
        return render_session(request, pk)
    except RegistrationDenied as error:
        return render_session(request, pk, str(error), status=503 if isinstance(error, HandoffBusy) else 400)
    return redirect("registration_result", pk=record.pk)


@login_required
def results(request, pk=None):
    records = Registration.objects.filter(student__user=request.user).select_related(
        "session", "attendance__credit",
    ).order_by("session__date", "session__start_time", "pk")
    if pk is not None:
        records = [get_object_or_404(records, pk=pk)]
    elif request.GET.get("include_cancelled") != "1":
        records = records.filter(session__cancelled_at__isnull=True)
    return render_results(request, records, summary=pk is None)


def render_results(request, records, error=None, status=200, *, summary=False):
    now = database_now()
    total_units = 0
    for record in records:
        current = phase(record.session, now)
        record.arrival_at = required_arrival(record.session)
        record.can_withdraw = current == "open" and record.status == Registration.Status.ACCEPTED
        record.result_label = (Registration.Status.ENDED.label if current in ("locked", "started") and record.status == Registration.Status.WAITLISTED
                               else record.get_status_display())
        if summary and record.status == Registration.Status.ACCEPTED and not record.session.cancelled_at:
            facts = getattr(record, "attendance", None)
            if facts:
                total_units += facts.credit.units
    return render(request, "registrations/results.html", {
        "records": records, "error": error, "summary": summary, "total_hours": Decimal(total_units) / 4,
    }, status=status)


@login_required
@require_POST
def withdraw_seat(request, session_id, pk):
    try:
        withdraw(session_id, pk, request.user)
    except (Registration.DoesNotExist, ExamSession.DoesNotExist):
        raise Http404
    except RegistrationDenied as error:
        record = get_object_or_404(Registration, pk=pk, student__user=request.user)
        return render_results(request, [record], str(error),
                              status=503 if isinstance(error, HandoffBusy) else 400)
    return redirect("registration_result", pk=pk)
