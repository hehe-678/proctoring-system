from datetime import datetime, timedelta

from django.db import OperationalError, connection, transaction
from django.db.models import Max
from django.utils import timezone

from exams.models import ExamSession
from training.models import TrainingAttempt

from .models import Registration, StudentProfile


class RegistrationDenied(Exception):
    pass


class HandoffBusy(RegistrationDenied):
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


def is_locked(session):
    with connection.cursor() as cursor:
        cursor.execute("SELECT clock_timestamp()")
        now = cursor.fetchone()[0]
    return timezone.make_aware(start_at(session), timezone.get_default_timezone()) <= now + timedelta(hours=24)


def ineligible_reason(student, session):
    if not TrainingAttempt.is_qualified(student.user_id):
        return "尚未通过培训考试。"
    if session.level == "doctoral" and student.level != "doctoral":
        return "该场次仅限博士生。"
    if student.absence_count >= 2:
        return "累计缺席已达两次。"
    accepted = Registration.objects.filter(student=student, status=Registration.Status.ACCEPTED)
    if any(overlapping_registrations(accepted, session)):
        return "与已录用场次的在场时间重叠。"
    return None


def revoke_conflicts(student, session):
    waitlisted = Registration.objects.filter(student=student, status=Registration.Status.WAITLISTED)
    conflicts = [r.pk for r in overlapping_registrations(waitlisted, session)]
    waitlisted.filter(pk__in=conflicts).update(status=Registration.Status.REVOKED)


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

    if is_locked(session):
        raise RegistrationDenied("该场次已结束常规报名。")
    reason = ineligible_reason(student, session)
    if reason:
        raise RegistrationDenied(reason)

    last = records.aggregate(last=Max("sequence"))["last"] or 0
    occupied = records.filter(status=Registration.Status.ACCEPTED).exists()
    record = records.create(
        session=session, student=student, sequence=last + 1,
        status=Registration.Status.WAITLISTED if occupied else Registration.Status.ACCEPTED,
    )
    if not occupied:
        revoke_conflicts(student, session)
    return record


def withdraw(session_id, record_id, user, *, as_publisher=False):
    for attempt in range(3):
        try:
            return _handoff(session_id, record_id, user, as_publisher)
        except OperationalError as error:
            if getattr(error.__cause__, "sqlstate", None) != "40P01":
                raise
            if attempt == 2:
                raise HandoffBusy("名额正在变动，请稍后重试。") from error


@transaction.atomic
def _handoff(session_id, record_id, user, as_publisher):
    sessions = ExamSession.objects.select_for_update(of=("self",))
    if as_publisher:
        sessions = sessions.filter(publisher=user)
    else:
        sessions = sessions.filter(registration__pk=record_id, registration__student__user=user)
    session = sessions.get(pk=session_id)
    records = Registration.objects.filter(session=session)
    original = records.get(pk=record_id)
    if original.status != Registration.Status.ACCEPTED:
        raise RegistrationDenied("该报名已不是当前录用记录，请刷新名单。")

    queue = records.filter(status=Registration.Status.WAITLISTED)
    student_ids = {original.student_id, *queue.values_list("student_id", flat=True)}
    students = {s.pk: s for s in StudentProfile.objects.select_for_update().filter(pk__in=student_ids).order_by("pk")}
    if is_locked(session):
        raise RegistrationDenied("名单已锁定，无法退出或更换录用者。")
    successor = next((r for r in queue.order_by("sequence")
                      if not ineligible_reason(students[r.student_id], session)), None)
    if successor is None and not as_publisher:
        raise RegistrationDenied("暂无合格候补，请联系发布教师。")

    original.status = Registration.Status.WITHDRAWN
    original.save(update_fields=["status"])
    if successor:
        successor.status = Registration.Status.ACCEPTED
        successor.save(update_fields=["status"])
        revoke_conflicts(students[successor.student_id], session)
