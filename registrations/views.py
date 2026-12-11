from django.contrib.auth.decorators import login_required
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from exams.models import ExamSession

from .models import Registration
from .services import HandoffBusy, RegistrationDenied, register, required_arrival, withdraw


@login_required
def catalog(request):
    sessions = ExamSession.objects.order_by("date", "start_time", "pk")
    return render(request, "registrations/catalog.html", {"sessions": ((s, required_arrival(s)) for s in sessions)})


@login_required
def session_detail(request, pk):
    session = get_object_or_404(ExamSession, pk=pk)
    return render(request, "registrations/session.html", {"session": session, "arrival": required_arrival(session)})


@login_required
@require_POST
def apply(request, pk):
    try:
        record = register(pk, request.user)
    except ExamSession.DoesNotExist:
        raise Http404
    except RegistrationDenied as error:
        session = get_object_or_404(ExamSession, pk=pk)
        return render(request, "registrations/session.html", {
            "session": session, "arrival": required_arrival(session), "error": str(error),
        }, status=400)
    return redirect("registration_result", pk=record.pk)


@login_required
def results(request, pk=None):
    records = Registration.objects.filter(student__user=request.user).select_related("session").order_by("session__date", "pk")
    if pk is not None:
        records = [get_object_or_404(records, pk=pk)]
    return render(request, "registrations/results.html", {"records": records})


@login_required
@require_POST
def withdraw_seat(request, session_id, pk):
    try:
        withdraw(session_id, pk, request.user)
    except (Registration.DoesNotExist, ExamSession.DoesNotExist):
        raise Http404
    except RegistrationDenied as error:
        record = get_object_or_404(Registration, pk=pk, student__user=request.user)
        return render(request, "registrations/results.html", {"records": [record], "error": str(error)},
                      status=503 if isinstance(error, HandoffBusy) else 400)
    return redirect("registration_result", pk=pk)
