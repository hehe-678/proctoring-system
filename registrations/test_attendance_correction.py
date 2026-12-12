from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from queue import Queue
from time import monotonic, sleep
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import connection, connections, transaction
from django.test import TransactionTestCase
from django.urls import reverse

from . import services
from .models import Attendance, Registration
from .test_attendance import AttendanceFixtures
from .test_locked_vacancy import clock_at


class CorrectionTests(AttendanceFixtures, TransactionTestCase):
    def setUp(self):
        super().setUp()
        offset = timedelta(days=(4 - self.exam.date.weekday()) % 7)
        self.exam.date += offset
        self.exam.save(update_fields=["date"])
        self.end += offset
        monday_teacher = get_user_model().objects.create_user("monday-teacher")
        self.monday_teacher = self.teacher_client(monday_teacher)
        monday = self.session("周一", date=self.exam.date - timedelta(days=4), publisher=monday_teacher)
        self.monday = Registration.objects.create(session=monday, student=self.record.student,
                                                  sequence=1, status="accepted")
        self.absent = {"arrival": "absent", "departure": "none", "advance_notice": "on"}
        self.normal = {"arrival": "on_time", "departure": "finished"}

    def url_for(self, record, correct):
        name = "correct_attendance" if correct else "attendance"
        return reverse("admin:exams_examsession_" + name, args=[record.session_id, record.pk])

    def post(self, client, record, data, *, correct=False):
        with clock_at(self.end):
            return client.post(self.url_for(record, correct), data | {
                "csrfmiddlewaretoken": client.cookies["csrftoken"].value})

    def facts(self, record):
        return Attendance.objects.values().get(registration=record)

    def credit(self, record):
        credit = Attendance.objects.get(registration=record).credit
        return credit.units, credit.reason

    def count(self):
        self.record.student.refresh_from_db()
        return self.record.student.absence_count

    def confirmed_pair(self, friday):
        self.assertEqual(self.post(self.monday_teacher, self.monday, self.absent).status_code, 302)
        self.assertEqual(self.post(self.publisher, self.record, friday).status_code, 302)
        self.assertEqual(self.credit(self.monday), (0, "absent"))
        self.assertEqual(self.credit(self.record), (0, "next"))
        self.assertEqual(self.count(), 1)

    def verify_recovery(self, friday, units, reason, hours, reason_label):
        self.confirmed_pair(friday)
        before = self.facts(self.record)
        corrected = self.facts(self.monday) | self.normal | {"advance_notice": False}
        for _ in range(2):
            page = self.post(self.monday_teacher, self.monday, self.normal, correct=True)
            self.assertEqual(page.status_code, 302)
            self.assertEqual(self.facts(self.monday), corrected)
            self.assertEqual(self.facts(self.record), before)
            self.assertEqual(self.credit(self.monday), (6, "full"))
            self.assertEqual(self.credit(self.record), (units, reason))
            self.assertEqual(self.count(), 0)
        page = self.owner.get(self.result)
        self.assertContains(page, f"认定学时：{hours}")
        self.assertContains(page, reason_label)

    def test_late_friday_recovers_half(self):
        self.verify_recovery(self.normal | {"arrival": "late", "advance_notice": "on"},
                             3, "late", "0.75", "迟到（半额）")

    def test_normal_friday_recovers_full(self):
        self.verify_recovery(self.normal, 6, "full", "1.5", "全额")

    def concurrent_corrections(self, monday_first):
        self.confirmed_pair(self.normal | {"arrival": "late"})
        monday = self.monday_teacher, self.monday
        friday = self.publisher, self.record
        first, second = (monday, friday) if monday_first else (friday, monday)
        waiting = Queue()

        def submit_second():
            def observe(execute, sql, params, many, context):
                if "FOR UPDATE" in sql and '"registrations_studentprofile"' in sql:
                    waiting.put(connection.connection.info.backend_pid)
                return execute(sql, params, many, context)

            try:
                with connection.execute_wrapper(observe):
                    return self.post(*second, self.normal, correct=True)
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=1) as pool:
            with transaction.atomic():
                response = self.post(*first, self.normal, correct=True)
                self.assertEqual(response.status_code, 302)
                blocker = connection.connection.info.backend_pid
                pending = pool.submit(submit_second)
                waiter = waiting.get(timeout=10)
                self.assertNotEqual(waiter, blocker)
                deadline = monotonic() + 10
                with connection.cursor() as cursor:
                    while True:
                        cursor.execute("SELECT pg_blocking_pids(%s)", [waiter])
                        if blocker in cursor.fetchone()[0]:
                            break
                        self.assertLess(monotonic(), deadline, "未观察到学生行锁等待")
                        sleep(0.01)
            self.assertEqual(pending.result(timeout=10).status_code, 302)

        for client, record in (monday, friday):
            facts = self.facts(record)
            self.assertEqual((facts["arrival"], facts["departure"], facts["advance_notice"]),
                             ("on_time", "finished", False))
            self.assertEqual(self.credit(record), (6, "full"))
            page = self.owner.get(reverse("registration_result", args=[record.pk]))
            self.assertContains(page, "开考时已到 · 完成全场 · 未事先告知")
            self.assertContains(page, "认定学时：1.5 · 正常履约（全额）")
            self.assertNotContains(page, "首次缺席后下一场计零")
            foreign = self.record if record == self.monday else self.monday
            self.assertEqual(self.post(client, foreign, self.absent, correct=True).status_code, 404)
            detail = reverse("admin:exams_examsession_change", args=[foreign.session_id])
            self.assertNotContains(client.get(detail, follow=True), foreign.session.name)
        self.assertEqual(self.count(), 0)

    def test_concurrent_corrections_monday_first(self):
        self.concurrent_corrections(monday_first=True)

    def test_concurrent_corrections_friday_first(self):
        self.concurrent_corrections(monday_first=False)

    def test_correcting_first_absence_moves_penalty_after_remaining_absence(self):
        self.confirmed_pair(self.normal)
        wednesday = self.session("周三", date=self.exam.date - timedelta(days=2))
        remaining = Registration.objects.create(session=wednesday, student=self.record.student,
                                               sequence=1, status="accepted")
        thursday = self.session("周四", date=self.exam.date - timedelta(days=1))
        Registration.objects.create(session=thursday, student=self.record.student, sequence=1, status="withdrawn")
        self.assertEqual(self.post(self.publisher, remaining, self.absent).status_code, 302)
        self.assertEqual(self.count(), 2)
        self.assertEqual(self.credit(self.record), (6, "full"))
        self.assertEqual(self.post(self.monday_teacher, self.monday, self.normal, correct=True).status_code, 302)
        self.assertEqual(self.count(), 1)
        self.assertEqual(self.credit(self.monday), (6, "full"))
        self.assertEqual(self.credit(remaining), (0, "absent"))
        self.assertEqual(self.credit(self.record), (0, "next"))

    def test_routes_permissions_and_form(self):
        client = self.monday_teacher
        url = self.url_for(self.monday, True)
        pending = self.post(client, self.monday, self.normal, correct=True)
        self.assertContains(pending, "请先确认", status_code=400)
        self.assertContains(pending, f'action="{self.url_for(self.monday, False)}"', status_code=400)
        self.assertNotContains(pending, f'action="{url}"', status_code=400)
        self.assertFalse(Attendance.objects.exists())
        self.confirmed_pair(self.normal)
        before = self.facts(self.monday)
        with clock_at(self.end):
            page = client.get(reverse("admin:exams_examsession_change", args=[self.monday.session_id]))
            self.assertContains(page, f'action="{url}"')
            self.assertContains(page, "更正已确认出勤")
            for value in ("absent", "none", "on"):
                self.assertContains(page, f'<option value="{value}" selected>')
            self.assertEqual(client.get(url).status_code, 405)
            self.assertEqual(client.post(url, self.normal).status_code, 403)
        error = self.post(client, self.monday, self.normal | {"advance_notice": "bad"}, correct=True)
        self.assertContains(error, "请选择有效的事先告知情况", status_code=400)
        self.assertContains(error, f'action="{url}"', status_code=400)
        self.assertEqual(self.post(client, self.monday, self.normal).status_code, 400)
        self.assertEqual(self.post(self.publisher, self.monday, self.normal, correct=True).status_code, 404)
        self.assertRedirects(self.post(self.owner, self.monday, self.normal, correct=True),
                             reverse("admin:login") + "?next=" + url, fetch_redirect_response=False)
        self.assertEqual(self.facts(self.monday), before)
        self.assertEqual(self.post(client, self.monday, self.normal, correct=True).status_code, 302)
        with clock_at(self.end):
            detail = reverse("admin:exams_examsession_change", args=[self.monday.session_id])
            self.assertContains(client.get(detail), '<option value="" selected>未事先告知</option>')
        self.assertNotContains(client.get(self.detail, follow=True), self.exam.name)
        self.assertEqual(self.post(client, self.record, self.absent, correct=True).status_code, 404)

    def test_rollback_during_cross_teacher_recalculation(self):
        self.confirmed_pair(self.normal | {"arrival": "late"})
        before = [self.facts(r) for r in (self.monday, self.record)]
        real_credit = services.attendance_credit

        def fail_on_friday(facts, units):
            if facts.pk == self.record.pk:
                self.assertEqual(self.facts(self.monday)["arrival"], "on_time")
                self.assertEqual(self.credit(self.monday), (6, "full"))
                raise RuntimeError("interrupt Friday recalculation")
            return real_credit(facts, units)

        with patch.object(services, "attendance_credit", side_effect=fail_on_friday):
            with self.assertRaisesRegex(RuntimeError, "interrupt Friday"):
                self.post(self.monday_teacher, self.monday, self.normal, correct=True)
        self.assertEqual([self.facts(r) for r in (self.monday, self.record)], before)
        self.assertEqual(self.credit(self.monday), (0, "absent"))
        self.assertEqual(self.credit(self.record), (0, "next"))
        self.assertEqual(self.count(), 1)

    def test_cross_semester_threshold_preserves_handoff(self):
        earlier = self.session("上学期", date=self.exam.date - timedelta(days=180))
        old = Registration.objects.create(session=earlier, student=self.record.student, sequence=1, status="accepted")
        self.assertEqual(self.post(self.publisher, old, self.absent).status_code, 302)
        self.assertEqual(self.post(self.monday_teacher, self.monday, self.normal).status_code, 302)
        future = self.session("下周", date=self.exam.date + timedelta(days=7))
        released = Registration.objects.create(session=future, student=self.record.student, sequence=1, status="accepted")
        candidate, _ = self.student("successor")
        promoted = Registration.objects.create(session=future, student=candidate, sequence=2, status="waitlisted")
        records = (old, self.monday)
        before = [(self.facts(row), self.credit(row)) for row in records]
        original_roster = self.roster(future)
        expected = [self.row(released, "restricted"), self.row(promoted, "accepted")]
        restrict = services.restrict_future_registrations

        def fail_after_handoff(student):
            restrict(student)
            self.assertEqual(self.count(), 2)
            self.assertEqual(self.credit(self.monday), (0, "absent"))
            self.assertEqual(self.roster(future), expected)
            raise RuntimeError("interrupt after handoff")

        with patch.object(services, "restrict_future_registrations", side_effect=fail_after_handoff):
            with self.assertRaisesRegex(RuntimeError, "interrupt after handoff"):
                self.post(self.monday_teacher, self.monday, self.absent, correct=True)
        self.assertEqual(self.count(), 1)
        self.assertEqual([(self.facts(row), self.credit(row)) for row in records], before)
        self.assertEqual(self.roster(future), original_roster)
        for _ in range(2):
            self.assertEqual(self.post(self.monday_teacher, self.monday, self.absent, correct=True).status_code, 302)
            for record in records:
                facts = self.facts(record)
                self.assertEqual((facts["arrival"], facts["departure"], facts["advance_notice"]),
                                 ("absent", "none", True))
                self.assertEqual(self.credit(record), (0, "absent"))
            self.assertEqual(self.count(), 2)
            self.assertEqual(services.ineligible_reason(self.record.student, future), "累计缺席已达两次。")
            self.assertEqual(self.roster(future), expected)
        self.assertEqual(self.post(self.monday_teacher, self.monday, self.normal, correct=True).status_code, 302)
        self.assertEqual(self.count(), 1)
        self.assertIsNone(services.ineligible_reason(self.record.student, future))
        self.assertEqual(self.roster(future), expected)
