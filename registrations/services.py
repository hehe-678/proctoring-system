from datetime import datetime, timedelta

from django.db import connection, transaction
from django.db.models import Max
from django.utils import timezone

from exams.models import ExamSession
from training.models import TrainingAttempt

from .models import Registration, StudentProfile


class RegistrationDenied(Exception):
    pass


def start_at(session):
    return datetime.combine(session.date, session.start_time)


def required_arrival(session):
    return start_at(session) - timedelta(minutes=session.arrival_minutes)


def end_at(session):
    return datetime.combine(session.date, session.end_time)


def overlapping_registrations(records, session):
    arrival = required_arrival(session)
    end = end_at(session)
    candidates = records.filter(session__date__gte=arrival.date()).select_related("session")
    return (record for record in candidates
            if arrival < end_at(record.session) and required_arrival(record.session) < end)


@transaction.atomic
def register(session_id, user):
    session = ExamSession.objects.select_for_update().get(pk=session_id)
    try:
        student = StudentProfile.objects.select_for_update().get(user=user)
    except StudentProfile.DoesNotExist:
        raise RegistrationDenied("缺少学生档案，请联系管理员。")

    records = Registration.objects.filter(session=session)
    existing = records.filter(student=student, status__in=[
        Registration.Status.ACCEPTED, Registration.Status.WAITLISTED,
    ]).first()
    if existing:
        return existing

    with connection.cursor() as cursor:
        cursor.execute("SELECT clock_timestamp()")
        now = cursor.fetchone()[0]
    if timezone.make_aware(start_at(session), timezone.get_default_timezone()) <= now + timedelta(hours=24):
        raise RegistrationDenied("该场次已结束常规报名。")
    if not TrainingAttempt.is_qualified(user):
        raise RegistrationDenied("尚未通过培训考试。")
    if session.level == "doctoral" and student.level != "doctoral":
        raise RegistrationDenied("该场次仅限博士生。")
    if student.absence_count >= 2:
        raise RegistrationDenied("累计缺席已达两次。")

    accepted = Registration.objects.filter(student=student, status=Registration.Status.ACCEPTED)
    if any(overlapping_registrations(accepted, session)):
        raise RegistrationDenied("与已录用场次的在场时间重叠。")

    last = records.aggregate(last=Max("sequence"))["last"] or 0
    occupied = records.filter(status=Registration.Status.ACCEPTED).exists()
    record = records.create(
        session=session, student=student, sequence=last + 1,
        status=Registration.Status.WAITLISTED if occupied else Registration.Status.ACCEPTED,
    )
    if not occupied:
        waitlisted = Registration.objects.filter(student=student, status=Registration.Status.WAITLISTED)
        conflicts = [r.pk for r in overlapping_registrations(waitlisted, session)]
        waitlisted.filter(pk__in=conflicts).update(status=Registration.Status.REVOKED)
    return record
