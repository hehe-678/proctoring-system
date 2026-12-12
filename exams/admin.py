from decimal import Decimal

from django import forms
from django.contrib import admin
from django.core.exceptions import PermissionDenied
from django.db.models import Count, Q, Sum
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect
from django.template.response import TemplateResponse
from django.urls import path
from django.views.decorators.http import require_POST
from registrations.models import Attendance, Registration, StudentProfile
from registrations.services import HandoffBusy, RegistrationDenied, cancel_session, confirm_attendance, correct_attendance, database_now, phase, session_ended, withdraw
from .models import ExamSession


class AttendanceForm(forms.Form):
    arrival = forms.ChoiceField(label="到场情况", choices=[("", "请选择到场情况"), *Attendance.Arrival.choices])
    departure = forms.ChoiceField(label="离场情况", choices=[("", "请选择离场情况"), *Attendance.Departure.choices])
    advance_notice = forms.TypedChoiceField(
        label="事先告知情况", choices=[("", "未事先告知"), ("on", "已事先告知")],
        coerce=bool, empty_value=False, required=False,
        error_messages={"invalid_choice": "请选择有效的事先告知情况。"},
    )


class PublishForm(forms.ModelForm):
    hours = forms.DecimalField(label="标准学时", min_value=Decimal("0.5"), max_value=Decimal("536870911.5"), max_digits=24)

    class Meta:
        model = ExamSession
        fields = ("name", "date", "start_time", "end_time", "location", "arrival_minutes", "level", "hours")

    def clean_hours(self):
        hours = self.cleaned_data["hours"]
        if hours % Decimal("0.5"):
            raise forms.ValidationError("标准学时须为 0.5 的整数倍。")
        self.instance.standard_units = int(hours * 4)
        return hours


@admin.register(ExamSession)
class ExamSessionAdmin(admin.ModelAdmin):
    form = PublishForm
    list_display = ("name", "date", "level", "standard_hours", "student_places")

    def get_urls(self):
        return [
            path("statistics/", self.admin_site.admin_view(self.statistics), name="exams_examsession_statistics"),
            path("<int:session_id>/attendance/<int:pk>/", self.admin_site.admin_view(require_POST(self.attendance)),
                 name="exams_examsession_attendance"),
            path("<int:session_id>/attendance/<int:pk>/correct/", self.admin_site.admin_view(require_POST(self.attendance)),
                 {"correct": True}, name="exams_examsession_correct_attendance"),
            path("<int:session_id>/cancel/", self.admin_site.admin_view(require_POST(self.cancel)),
                 name="exams_examsession_cancel"),
            path("<int:session_id>/remove/<int:pk>/", self.admin_site.admin_view(require_POST(self.remove)),
                 name="exams_examsession_remove"),
            *super().get_urls(),
        ]

    def statistics(self, request):
        if not self.has_view_permission(request):
            raise PermissionDenied
        late = Q(attendance__arrival=Attendance.Arrival.LATE)
        absent = Q(attendance__arrival=Attendance.Arrival.ABSENT) | (late & Q(attendance__departure=Attendance.Departure.EARLY))
        students = Registration.objects.filter(
            session__in=self.get_queryset(request).filter(cancelled_at__isnull=True),
            status=Registration.Status.ACCEPTED, attendance__credit__isnull=False,
        ).values("student_id", "student__user__username", "student__level").annotate(
            units=Sum("attendance__credit__units"), late=Count("pk", filter=late),
            absent=Count("pk", filter=absent),
        ).order_by("student__user__username", "student_id")
        student_rows = []
        totals = {}
        for row in students:
            student_rows.append((row["student__user__username"], Decimal(row["units"]) / 4, row["late"], row["absent"]))
            level = totals.setdefault(row["student__level"], {"units": 0, "late": 0, "absent": 0})
            for metric in level:
                level[metric] += row[metric]
        level_rows = [
            (label, Decimal(totals[key]["units"]) / 4, totals[key]["late"], totals[key]["absent"])
            for key, label in StudentProfile._meta.get_field("level").choices if key in totals
        ]
        return TemplateResponse(request, "admin/exams/statistics.html", self.admin_site.each_context(request) | {
            "title": "本人场次统计", "student_rows": student_rows, "level_rows": level_rows,
        })

    def attendance(self, request, session_id, pk, correct=False):
        if not self.has_view_permission(request):
            raise PermissionDenied
        form = AttendanceForm(request.POST)
        status = 400
        try:
            if form.is_valid():
                write = correct_attendance if correct else confirm_attendance
                write(session_id, pk, request.user, **form.cleaned_data)
                return redirect("admin:exams_examsession_change", session_id)
        except (ExamSession.DoesNotExist, Registration.DoesNotExist):
            raise Http404
        except RegistrationDenied as error:
            form.add_error(None, str(error))
            if isinstance(error, HandoffBusy):
                status = 503
        session = get_object_or_404(self.get_queryset(request), pk=session_id)
        record = get_object_or_404(session.registration_set, pk=pk, status=Registration.Status.ACCEPTED)
        return TemplateResponse(request, "admin/exams/attendance_error.html", self.admin_site.each_context(request) | {
            "original": session, "accepted": record, "attendance_form": form,
            "correct": correct and hasattr(record, "attendance"),
        }, status=status)

    def cancel(self, request, session_id):
        if not self.has_view_permission(request):
            raise PermissionDenied
        try:
            cancel_session(session_id, request.user)
        except ExamSession.DoesNotExist:
            raise Http404
        except RegistrationDenied as error:
            return TemplateResponse(request, "admin/exams/handoff_error.html",
                                    self.admin_site.each_context(request) | {"error": str(error), "session_id": session_id},
                                    status=400)
        return redirect("admin:exams_examsession_change", session_id)

    def remove(self, request, session_id, pk):
        if not self.has_view_permission(request):
            raise PermissionDenied
        try:
            withdraw(session_id, pk, request.user, as_publisher=True)
        except (ExamSession.DoesNotExist, Registration.DoesNotExist):
            raise Http404
        except RegistrationDenied as error:
            return TemplateResponse(request, "admin/exams/handoff_error.html",
                                    self.admin_site.each_context(request) | {"error": str(error), "session_id": session_id},
                                    status=503 if isinstance(error, HandoffBusy) else 400)
        return redirect("admin:exams_examsession_change", session_id)

    def render_change_form(self, request, context, add=False, change=False, form_url="", obj=None):
        if obj:
            now = database_now()
            current = phase(obj, now)
            context["can_remove"] = current == "open"
            context["can_cancel"] = current in ("open", "locked")
            roster = obj.registration_set.select_related("student__user", "attendance__credit").order_by("sequence")
            if current == "cancelled":
                context["history"] = roster
            else:
                accepted = roster.filter(status=Registration.Status.ACCEPTED).first()
                context["accepted"] = accepted
                if accepted and session_ended(obj, now):
                    facts = getattr(accepted, "attendance", None)
                    context["correct"] = facts is not None
                    initial = {"arrival": facts.arrival, "departure": facts.departure,
                               "advance_notice": "on" if facts.advance_notice else ""} if facts else {}
                    context["attendance_form"] = AttendanceForm(initial=initial)
        return super().render_change_form(request, context, add, change, form_url, obj)

    def get_fields(self, request, obj=None):
        if obj is None:
            return PublishForm.Meta.fields
        return (*PublishForm.Meta.fields[:-1], "publisher", "standard_hours", "student_places")

    def get_readonly_fields(self, request, obj=None):
        return self.get_fields(request, obj) if obj else ()

    def get_queryset(self, request):
        return super().get_queryset(request).filter(publisher=request.user)

    def save_model(self, request, obj, form, change):
        obj.publisher = request.user
        super().save_model(request, obj, form, change)

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
