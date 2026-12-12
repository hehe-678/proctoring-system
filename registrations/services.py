from datetime import datetime, timedelta, timezone as datetime_timezone
from functools import wraps

from django.core import signing
from django.db import OperationalError, connection, transaction
from django.db.models import Max, Q
from django.utils import timezone
from django.utils.crypto import constant_time_compare

from exams.models import ExamSession
from training.models import TrainingAttempt

from .models import Attendance, AttendanceCredit, Registration, StudentProfile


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
    candidates = records.filter(session__cancelled_at__isnull=True, session__date__gte=arrival.date()).select_related("session")
    return (record for record in candidates
            if arrival < end_at(record.session) and required_arrival(record.session) < end)


def database_now():
    with connection.cursor() as cursor:
        cursor.execute("SELECT clock_timestamp()")
        return cursor.fetchone()[0]


def phase(session, now):
    if session.cancelled_at is not None:
        return "cancelled"
    start = timezone.make_aware(start_at(session), timezone.get_default_timezone()).astimezone(datetime_timezone.utc)
    if now >= start:
        return "started"
    if now >= start - timedelta(hours=24):
        return "locked"
    return "open"


def confirmation(user, session):
    return signing.Signer(salt="registrations.locked-vacancy").sign(f"{user.pk}:{session.pk}")


def availability(session, occupied, now):
    current = phase(session, now)
    if current in ("started", "cancelled"):
        return current
    if current == "locked":
        return "full" if occupied else "confirm"
    return "waitlist" if occupied else "available"


class ConfirmationRequired(RegistrationDenied):
    pass


def overlapping_waitlist_ids(session, student_ids):
    waitlisted = Registration.objects.filter(student_id__in=student_ids, status=Registration.Status.WAITLISTED)
    return {r.pk for r in overlapping_registrations(waitlisted, session)}


def lock_handoff_records(session, student_ids, original_id=None):
    # 场次与学生已锁定。提前取得可能更新的报名行锁，避免写入时等锁跨界。
    ids = overlapping_waitlist_ids(session, student_ids)
    if original_id is not None:
        ids.add(original_id)
    list(Registration.objects.filter(pk__in=ids).order_by("pk").select_for_update().values_list("pk", flat=True))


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


def revoke_conflicts(student, session, now):
    waitlisted = Registration.objects.filter(student=student, status=Registration.Status.WAITLISTED)
    conflicts = [r.pk for r in overlapping_registrations(waitlisted, session)
                 if phase(r.session, now) == "open"]
    waitlisted.filter(pk__in=conflicts).update(status=Registration.Status.REVOKED)


def retry_deadlock(operation):
    @wraps(operation)
    def run(*args, **kwargs):
        for attempt in range(3):
            try:
                return operation(*args, **kwargs)
            except OperationalError as error:
                if getattr(error.__cause__, "sqlstate", None) != "40P01":
                    raise
                if attempt == 2:
                    raise HandoffBusy("名额正在变动，请稍后重试。") from error
    return run


@retry_deadlock
@transaction.atomic
def register(session_id, user, token=None):
    session = ExamSession.objects.select_for_update().get(pk=session_id)
    if session.cancelled_at is not None:
        raise RegistrationDenied("场次已取消。")
    try:
        student = StudentProfile.objects.select_for_update().get(user=user)
    except StudentProfile.DoesNotExist:
        raise RegistrationDenied("缺少学生档案，请联系管理员。")

    records = Registration.objects.filter(session=session)
    existing = records.filter(student=student, status__in=[
        Registration.Status.ACCEPTED, Registration.Status.WAITLISTED,
    ]).first()
    occupied = records.filter(status=Registration.Status.ACCEPTED).exists()
    if not occupied:
        lock_handoff_records(session, [student.pk])
    now = database_now()
    state = availability(session, occupied, now)
    confirmed = bool(token) and constant_time_compare(token, confirmation(user, session))
    if existing and not (confirmed and existing.status == Registration.Status.WAITLISTED):
        return existing
    if state == "started":
        raise RegistrationDenied("已开考，报名已关闭。")
    if state == "full":
        raise RegistrationDenied("名单已锁定，场次已满。")
    reason = ineligible_reason(student, session)
    if reason:
        raise RegistrationDenied(reason)

    if state == "confirm" and not confirmed:
        raise ConfirmationRequired("录用后无法变动。")
    if existing:
        existing.status = Registration.Status.ENDED
        existing.save(update_fields=["status"])
    last = records.aggregate(last=Max("sequence"))["last"] or 0
    record = records.create(
        session=session, student=student, sequence=last + 1,
        status=Registration.Status.WAITLISTED if occupied else Registration.Status.ACCEPTED,
    )
    if not occupied:
        revoke_conflicts(student, session, now)
    return record


@retry_deadlock
def withdraw(session_id, record_id, user, *, as_publisher=False):
    return _handoff(session_id, record_id, user, as_publisher)


def publisher_sessions_for_update(user):
    return ExamSession.objects.select_for_update(of=("self",)).filter(publisher=user)


@transaction.atomic
def cancel_session(session_id, user):
    session = publisher_sessions_for_update(user).get(pk=session_id)
    # 其他场次录用时也可能撤销本场候补，按相同主键顺序串行处理。
    list(session.registration_set.filter(status=Registration.Status.WAITLISTED)
         .order_by("pk").select_for_update().values_list("pk", flat=True))
    now = database_now()
    current = phase(session, now)
    if current == "cancelled":
        raise RegistrationDenied("场次已取消。")
    if current == "started":
        raise RegistrationDenied("已开考，无法取消场次。")
    session.cancelled_at = now
    session.save(update_fields=["cancelled_at"])


@transaction.atomic
def _handoff(session_id, record_id, user, as_publisher):
    if as_publisher:
        sessions = publisher_sessions_for_update(user)
    else:
        sessions = ExamSession.objects.select_for_update(of=("self",)).filter(
            registration__pk=record_id, registration__student__user=user)
    session = sessions.get(pk=session_id)
    records = Registration.objects.filter(session=session)
    original = records.get(pk=record_id)
    if session.cancelled_at is not None:
        raise RegistrationDenied("场次已取消。")
    if original.status != Registration.Status.ACCEPTED:
        raise RegistrationDenied("该报名已不是当前录用记录，请刷新名单。")

    queue = records.filter(status=Registration.Status.WAITLISTED)
    student_ids = {original.student_id, *queue.values_list("student_id", flat=True)}
    students = {s.pk: s for s in StudentProfile.objects.select_for_update().filter(pk__in=student_ids).order_by("pk")}
    lock_handoff_records(session, student_ids, original.pk)
    now = database_now()
    if phase(session, now) != "open":
        raise RegistrationDenied("名单已锁定，无法退出或更换录用者。")
    release_seat(original, session, students, now, Registration.Status.WITHDRAWN, allow_empty=as_publisher)


def release_seat(original, session, students, now, status, *, allow_empty):
    queue = session.registration_set.filter(status=Registration.Status.WAITLISTED)
    successor = next((r for r in queue.order_by("sequence")
                      if not ineligible_reason(students[r.student_id], session)), None)
    if successor is None and not allow_empty:
        raise RegistrationDenied("暂无合格候补，请联系发布教师。")

    original.status = status
    original.save(update_fields=["status"])
    if successor:
        successor.status = Registration.Status.ACCEPTED
        successor.save(update_fields=["status"])
        revoke_conflicts(students[successor.student_id], session, now)


def session_ended(session, now):
    return now >= timezone.make_aware(end_at(session), timezone.get_default_timezone())


def attendance_credit(facts, standard_units):
    reasons = AttendanceCredit.Reason
    if facts.arrival == Attendance.Arrival.ABSENT:
        return 0, reasons.ABSENT
    late = facts.arrival == Attendance.Arrival.LATE
    early = facts.departure == Attendance.Departure.EARLY
    if late and early:
        return 0, reasons.BOTH
    if late or early:
        return standard_units // 2, reasons.LATE if late else reasons.EARLY
    return standard_units, reasons.FULL


def recalculate_credits(student, new_facts=None):
    arrangements = Registration.objects.filter(
        student=student, status=Registration.Status.ACCEPTED, session__cancelled_at__isnull=True,
    ).order_by("session__date", "session__start_time", "pk")
    last_date, last_start = arrangements.filter(attendance__isnull=False).values_list(
        "session__date", "session__start_time"
    ).last()
    arrangements = arrangements.filter(
        Q(session__date__lt=last_date) | Q(session__date=last_date, session__start_time__lte=last_start)
    ).select_related("session", "attendance__credit")
    absence_count = 0
    penalize_next = False
    for arrangement in arrangements.iterator():
        successor = penalize_next
        penalize_next = False
        facts = getattr(arrangement, "attendance", None)
        if facts is None:
            continue
        units, reason = attendance_credit(facts, arrangement.session.standard_units)
        if reason in (AttendanceCredit.Reason.ABSENT, AttendanceCredit.Reason.BOTH):
            if absence_count == 0:
                penalize_next = True
            absence_count += 1
        elif successor:
            units, reason = 0, AttendanceCredit.Reason.NEXT
        credit = getattr(facts, "credit", None)
        if credit is None:
            AttendanceCredit.objects.create(attendance=facts, units=units, reason=reason)
        elif (credit.units, credit.reason) != (units, reason):
            credit.units, credit.reason = units, reason
            credit.save(update_fields=["units", "reason"])

    # 首次确认沿用已有累计值，更正则按全部有效事实重建累计值。
    if new_facts is not None:
        new_absence = new_facts.credit.reason in (AttendanceCredit.Reason.ABSENT, AttendanceCredit.Reason.BOTH)
        absence_count = student.absence_count + int(new_absence)
    if student.absence_count != absence_count:
        student.absence_count = absence_count
        student.save(update_fields=["absence_count"])


def restrict_future_registrations(student, record_ids=None):
    active = Registration.objects.filter(student=student, status__in=[
        Registration.Status.ACCEPTED, Registration.Status.WAITLISTED,
    ])
    if record_ids is not None:
        active = active.filter(pk__in=record_ids)
    earliest = database_now()
    sessions = list(ExamSession.objects.select_for_update().filter(
        pk__in=active.values("session_id"), cancelled_at__isnull=True,
        date__gte=timezone.localdate(earliest, timezone.get_default_timezone()),
    ).order_by("pk"))
    session_ids = [s.pk for s in sessions]
    open_ids = [s.pk for s in sessions if phase(s, earliest) == "open"]
    held_ids = active.filter(session_id__in=open_ids, status=Registration.Status.ACCEPTED).values("session_id")
    candidates = Registration.objects.filter(session_id__in=held_ids, status=Registration.Status.WAITLISTED)
    students = {s.pk: s for s in StudentProfile.objects.select_for_update().filter(
        pk__in=candidates.values("student_id")).order_by("pk")}
    # 候补转正还会更新其他场次中的冲突候补。先按主键锁齐这些记录，再取裁定时刻。
    row_ids = set(active.filter(session_id__in=session_ids).values_list("pk", flat=True))
    queues = {}
    for session_id, student_id in candidates.values_list("session_id", "student_id"):
        queues.setdefault(session_id, []).append(student_id)
    for session in sessions:
        if session.pk in queues:
            row_ids.update(overlapping_waitlist_ids(session, queues[session.pk]))
    rows = Registration.objects.filter(pk__in=row_ids)
    list(rows.select_for_update().order_by("pk").values_list("pk", flat=True))
    now = database_now()
    own = {r.session_id: r for r in active.filter(session_id__in=session_ids)}
    for session in sessions:
        record = own.get(session.pk)
        current = phase(session, now)
        if record is None or current not in ("open", "locked"):
            continue
        if record.status == Registration.Status.WAITLISTED:
            record.status = Registration.Status.RESTRICTED
            record.save(update_fields=["status"])
        elif current == "open":
            release_seat(record, session, students, now, Registration.Status.RESTRICTED, allow_empty=True)


def confirm_attendance(session_id, record_id, publisher, arrival, departure, advance_notice):
    return _write_attendance(session_id, record_id, publisher, arrival, departure, advance_notice, correct=False)


def correct_attendance(session_id, record_id, publisher, arrival, departure, advance_notice):
    return _write_attendance(session_id, record_id, publisher, arrival, departure, advance_notice, correct=True)


@retry_deadlock
@transaction.atomic
def _write_attendance(session_id, record_id, publisher, arrival, departure, advance_notice, *, correct):
    session = publisher_sessions_for_update(publisher).get(pk=session_id)
    record = session.registration_set.get(pk=record_id, status=Registration.Status.ACCEPTED)
    student = StudentProfile.objects.select_for_update().get(pk=record.student_id)
    if session.cancelled_at or not session_ended(session, database_now()):
        raise RegistrationDenied("仅可确认已结束且未取消的场次。")
    absent = arrival == Attendance.Arrival.ABSENT
    if (arrival not in Attendance.Arrival.values or departure not in Attendance.Departure.values
            or absent != (departure == Attendance.Departure.NONE)):
        raise RegistrationDenied("请核对到场和离场情况。")
    facts = Attendance.objects.filter(registration=record).first()
    if facts is None:
        if correct:
            raise RegistrationDenied("请先确认该报名的出勤。")
        facts = Attendance.objects.create(registration=record, arrival=arrival, departure=departure,
                                          advance_notice=advance_notice)
    elif correct:
        facts.arrival, facts.departure, facts.advance_notice = arrival, departure, advance_notice
        facts.save(update_fields=["arrival", "departure", "advance_notice"])
    else:
        if (facts.arrival, facts.departure, facts.advance_notice) != (arrival, departure, advance_notice):
            raise RegistrationDenied("该报名已确认出勤。")
        return facts.credit

    previous_count = student.absence_count
    recalculate_credits(student, None if correct else facts)
    if previous_count < 2 <= student.absence_count:
        restrict_future_registrations(student)
    return facts.credit
