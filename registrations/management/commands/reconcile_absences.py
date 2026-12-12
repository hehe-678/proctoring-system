import json

from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction
from django.db.models import Count, Q

from registrations.models import Attendance, Registration, StudentProfile
from registrations.services import database_now, phase, restrict_future_registrations, retry_deadlock


def actual_absences():
    return Attendance.objects.filter(
        Q(arrival="absent", departure="none") | Q(arrival="late", departure="early"),
        registration__status="accepted", registration__session__cancelled_at__isnull=True,
    )


def database_name():
    with connection.cursor() as cursor:
        cursor.execute("SELECT current_database()")
        return cursor.fetchone()[0]


def inspect_rosters(expected_database=None, expected_user=None):
    if not connection.get_autocommit():
        raise CommandError("只读核查需要独立事务。")
    with connection.cursor() as cursor:
        cursor.execute("BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        try:
            cursor.execute("SELECT current_database(), current_user, current_setting('transaction_read_only')")
            database, user, readonly = cursor.fetchone()
            if readonly != "on" or (expected_database and expected_database != database) or (expected_user and expected_user != user):
                raise CommandError("数据库、账号或只读状态与核查要求不符。")
            tables = ["registrations_attendance", "registrations_studentprofile",
                      "registrations_registration", "exams_examsession"]
            cursor.execute("SELECT name FROM unnest(%s::text[]) AS name WHERE to_regclass(name) IS NULL", [tables])
            missing = [r[0] for r in cursor.fetchall()]
            if missing:
                raise CommandError(f"{database} ({user}) 缺少表，无法统计：{', '.join(missing)}")
            return roster_report(database, user)
        finally:
            cursor.execute("ROLLBACK")


def roster_report(database, user):
    now = database_now()
    counts = dict(actual_absences().values("registration__student_id").annotate(total=Count("pk"))
                  .values_list("registration__student_id", "total"))
    report = {"database": database, "user": user, "read_only": True, "as_of": now.isoformat(), "students_checked": 0,
              "affected_students": 0, "withdraw_waitlist": 0, "release_accepted": 0, "keep_locked": 0,
              "students": [], "mismatches": []}
    for student in StudentProfile.objects.order_by("pk").iterator():
        report["students_checked"] += 1
        actual = counts.get(student.pk, 0)
        entry = {"student_id": student.pk, "actual_absences": actual, "stored_count": student.absence_count}
        if actual != student.absence_count:
            report["mismatches"].append(entry)
            continue
        if actual < 2:
            continue
        rows = []
        records = Registration.objects.filter(student=student, status__in=["accepted", "waitlisted"],
                                              session__cancelled_at__isnull=True).select_related("session")
        for record in records.order_by("session__date", "session__start_time", "pk"):
            state = phase(record.session, now)
            if state == "started":
                continue
            if record.status == "waitlisted":
                action = "withdraw_waitlist"
            else:
                action = "keep_locked" if state == "locked" else "release_accepted"
            report[action] += 1
            rows.append({"registration_id": record.pk, "session_id": record.session_id,
                         "sequence": record.sequence, "status": record.status, "action": action})
        if rows:
            report["students"].append({**entry, "records": rows})
            if any(row["action"] != "keep_locked" for row in rows):
                report["affected_students"] += 1
    return report


@retry_deadlock
@transaction.atomic
def apply_reviewed(database, student_id, waitlisted, accepted):
    if database_name() != database:
        raise CommandError("数据库与已审核清单不符。")
    student = StudentProfile.objects.select_for_update().get(pk=student_id)
    actual = actual_absences().filter(registration__student=student).count()
    if actual != student.absence_count or actual < 2:
        raise CommandError("实际缺席与累计数不满足处置条件，请重新核对。")
    reviewed = Registration.objects.filter(student=student).filter(
        Q(pk__in=waitlisted, status="waitlisted") | Q(pk__in=accepted, status="accepted"))
    restrict_future_registrations(student, list(reviewed.values_list("pk", flat=True)))


class Command(BaseCommand):
    help = "默认只读核查历史缺席。写入需指定已审核的数据库、学生及报名主键。"

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true")
        parser.add_argument("--expected-database")
        parser.add_argument("--expected-user")
        parser.add_argument("--student", type=int)
        parser.add_argument("--withdraw-waitlist", type=int, action="append", default=[])
        parser.add_argument("--release-accepted", type=int, action="append", default=[])

    def handle(self, *args, **options):
        if options["apply"]:
            if not (options["expected_database"] and options["student"] and
                    (options["withdraw_waitlist"] or options["release_accepted"])):
                raise CommandError("执行需要指定数据库、学生及已批准的候补或录用报名主键。")
            if options["expected_user"]:
                raise CommandError("--expected-user 用于只读核查。")
            apply_reviewed(options["expected_database"], options["student"],
                           options["withdraw_waitlist"], options["release_accepted"])
        self.stdout.write(json.dumps(inspect_rosters(options["expected_database"], options["expected_user"]),
                                     ensure_ascii=False, indent=2))
