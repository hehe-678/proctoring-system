from datetime import timedelta

from django.contrib.auth import get_user_model
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase
from django.urls import reverse

from .models import Attendance, Registration
from .test_attendance import AttendanceFixtures, ConcurrentSubmissionMixin
from .test_locked_vacancy import clock_at


class FirstAbsenceTests(ConcurrentSubmissionMixin, AttendanceFixtures, TransactionTestCase):
    def setUp(self):
        super().setUp()
        days_to_friday = (4 - self.exam.date.weekday()) % 7
        self.exam.date += timedelta(days=days_to_friday)
        self.exam.save(update_fields=["date"])
        self.end += timedelta(days=days_to_friday)
        self.other_teacher = get_user_model().objects.create_user("earlier-teacher")
        self.other = self.teacher_client(self.other_teacher)
        self.earlier = self.arrangement(-4, publisher=self.other_teacher)
        self.other_detail = reverse("admin:exams_examsession_change", args=[self.earlier.session_id])
        self.other.get(self.other_detail)
        self.absent = {"arrival": "absent", "departure": "none",
                       "csrfmiddlewaretoken": self.other.cookies["csrftoken"].value}
        self.late = self.data | {"arrival": "late"}

    def arrangement(self, days, status="accepted", student=None, **changes):
        session = self.session(str(days), date=self.exam.date + timedelta(days=days), **changes)
        return Registration.objects.create(session=session, student=student or self.record.student, sequence=1, status=status)

    def form_url(self, record):
        return reverse("admin:exams_examsession_attendance", args=[record.session_id, record.pk])

    def post(self, client, record, data):
        with clock_at(self.end):
            self.assertEqual(client.post(self.form_url(record), data).status_code, 302)

    def credit(self, record):
        facts = Attendance.objects.select_related("credit").get(registration=record)
        return facts.arrival, facts.departure, facts.credit.units, facts.credit.reason

    def assert_pair(self):
        self.assertEqual(self.credit(self.earlier), ("absent", "none", 0, "absent"))
        self.assertEqual(self.credit(self.record), ("late", "finished", 0, "next"))
        self.record.student.refresh_from_db()
        self.assertEqual(self.record.student.absence_count, 1)
        page = self.owner.get(self.result)
        for label in ("开考后到场", "完成全场", "认定学时：0", "首次缺席后下一场计零"):
            self.assertContains(page, label)

    def test_chronological_submission(self):
        self.post(self.other, self.earlier, self.absent)
        self.post(self.publisher, self.record, self.late)
        self.assert_pair()

    def test_monday_backfill_restores_friday_late_credit(self):
        wednesday = self.arrangement(-2)
        self.post(self.publisher, wednesday, self.data | {"arrival": "absent", "departure": "none"})
        self.post(self.publisher, self.record, self.late)
        self.assertEqual(self.credit(self.record), ("late", "finished", 0, "next"))
        self.assertContains(self.owner.get(self.result), "首次缺席后下一场计零")

        self.post(self.other, self.earlier, self.absent)
        for absence in (self.earlier, wednesday):
            self.assertEqual(self.credit(absence), ("absent", "none", 0, "absent"))
        self.assertEqual(self.credit(self.record), ("late", "finished", 3, "late"))
        self.record.student.refresh_from_db()
        self.assertEqual(self.record.student.absence_count, 2)
        page = self.owner.get(self.result)
        for label in ("开考后到场", "完成全场", "认定学时：0.75", "迟到（半额）"):
            self.assertContains(page, label)
        self.assertNotContains(page, "首次缺席后下一场计零")

    def test_backfill_skips_history_and_preserves_permissions(self):
        history = [self.arrangement(-3, "withdrawn"), self.arrangement(-2, "waitlisted"),
                   self.arrangement(-1, cancelled_at=self.end - timedelta(days=2))]
        self.post(self.publisher, self.record, self.late)
        self.assertEqual(self.credit(self.record), ("late", "finished", 3, "late"))
        self.assertContains(self.owner.get(self.result), "认定学时：0.75")
        self.post(self.other, self.earlier, self.absent)
        self.assert_pair()
        for r in history:
            self.assertEqual(Registration.objects.get(pk=r.pk).status, r.status)
            self.assertFalse(Attendance.objects.filter(pk=r.pk).exists())
        self.assertNotContains(self.other.get(self.detail, follow=True), self.exam.name)
        self.assertEqual(self.other.post(self.url, self.absent).status_code, 404)
        _, outsider = self.student("outsider")
        self.assertEqual(outsider.get(self.result).status_code, 404)

    def test_concurrent_distinct_publishers(self):
        responses = self.submit_pair([(self.url, self.late), (self.form_url(self.earlier), self.absent)],
                                     '"registrations_studentprofile"', second=self.other)
        self.assertEqual([r.status_code for r in responses], [302, 302])
        self.assert_pair()

    def test_pending_successor_and_reselection(self):
        pending = self.arrangement(-2)
        self.post(self.publisher, self.record, self.data)
        self.post(self.other, self.earlier, self.absent)
        self.assertFalse(Attendance.objects.filter(pk=pending.pk).exists())
        self.assertContains(self.owner.get(reverse("registration_result", args=[pending.pk])), "出勤待确认")
        self.assertEqual(self.credit(self.record), ("on_time", "finished", 6, "full"))
        self.post(self.publisher, pending, self.data)
        self.assertEqual(self.credit(pending), ("on_time", "finished", 0, "next"))
        before = self.arrangement(-6)
        dual = self.late | {"departure": "early"}
        self.post(self.publisher, before, dual)
        self.post(self.publisher, before, dual)
        self.assertEqual(self.credit(before), ("late", "early", 0, "both"))
        self.assertEqual(self.credit(self.earlier), ("absent", "none", 0, "absent"))
        self.assertEqual(self.credit(pending), ("on_time", "finished", 6, "full"))
        self.record.student.refresh_from_db()
        self.assertEqual(self.record.student.absence_count, 2)

    def test_migration_roundtrip(self):
        scenarios = [(self.earlier, self.record, "late", "finished", 3, "late")]
        for label, arrival, departure, units, reason in [
            ("full", "on_time", "finished", 6, "full"),
            ("early", "on_time", "early", 3, "early"),
            ("pending", "on_time", "finished", 6, "full"),
        ]:
            student, _ = self.student(label)
            first = self.arrangement(-4, student=student)
            if label == "pending":
                pending = self.arrangement(-2, student=student)
            scenarios.append((first, self.arrangement(0, student=student), arrival, departure, units, reason))
        old = [("registrations", "0005_attendance_attendancecredit_and_more")]
        current = [("registrations", "0006_first_absence_successor")]
        executor = MigrationExecutor(connection)
        leaves = executor.loader.graph.leaf_nodes()
        try:
            executor.migrate(old)
            apps = executor.loader.project_state(old).apps
            facts = apps.get_model("registrations", "Attendance")
            credits = apps.get_model("registrations", "AttendanceCredit")
            for first, last, arrival, departure, units, reason in scenarios:
                facts.objects.create(registration_id=first.pk, arrival="absent", departure="none", advance_notice=False)
                credits.objects.create(attendance_id=first.pk, units=0, reason="absent")
                facts.objects.create(registration_id=last.pk, arrival=arrival, departure=departure, advance_notice=False)
                credits.objects.create(attendance_id=last.pk, units=units, reason=reason)
                apps.get_model("registrations", "StudentProfile").objects.filter(pk=first.student_id).update(absence_count=3)
            MigrationExecutor(connection).migrate(current)
            for first, last, arrival, departure, units, reason in scenarios:
                expected = (units, reason) if first.student_id == pending.student_id else (0, "next")
                self.assertEqual(self.credit(first), ("absent", "none", 0, "absent"))
                self.assertEqual(self.credit(last), (arrival, departure, *expected))
                first.student.refresh_from_db()
                self.assertEqual(first.student.absence_count, 3)
            self.assertFalse(facts.objects.filter(pk=pending.pk).exists())
            MigrationExecutor(connection).migrate(old)
            for first, last, arrival, departure, units, reason in scenarios:
                self.assertEqual(self.credit(last), (arrival, departure, units, reason))
        finally:
            MigrationExecutor(connection).migrate(leaves)

    def test_rollback_after_new_confirmation(self):
        wednesday = self.arrangement(-2)
        old = [("registrations", "0005_attendance_attendancecredit_and_more")]
        current = [("registrations", "0006_first_absence_successor")]
        executor = MigrationExecutor(connection)
        leaves = executor.loader.graph.leaf_nodes()

        def facts_and_credits(apps):
            return list(apps.get_model("registrations", "Attendance").objects.order_by("pk").values_list(
                "pk", "arrival", "departure", "advance_notice", "credit__units", "credit__reason"))

        try:
            executor.migrate(old)
            apps = executor.loader.project_state(old).apps
            for record, arrival, departure, notice, units, reason in [
                (self.earlier, "absent", "none", True, 0, "absent"),
                (self.record, "late", "finished", False, 3, "late"),
            ]:
                apps.get_model("registrations", "Attendance").objects.create(
                    registration_id=record.pk, arrival=arrival, departure=departure, advance_notice=notice)
                apps.get_model("registrations", "AttendanceCredit").objects.create(
                    attendance_id=record.pk, units=units, reason=reason)
            apps.get_model("registrations", "StudentProfile").objects.filter(pk=self.record.student_id).update(absence_count=1)
            original = facts_and_credits(apps)
            MigrationExecutor(connection).migrate(current)
            self.assertEqual(facts_and_credits(apps), original)

            self.post(self.publisher, wednesday, self.data | {"departure": "early", "advance_notice": "on"})
            self.assertEqual(self.credit(wednesday), ("on_time", "early", 0, "next"))
            self.assertEqual(self.credit(self.record), ("late", "finished", 3, "late"))
            MigrationExecutor(connection).migrate(old)
            self.assertEqual(facts_and_credits(apps), sorted([
                *original, (wednesday.pk, "on_time", "early", True, 3, "early")]))
            self.record.student.refresh_from_db()
            self.assertEqual(self.record.student.absence_count, 1)
        finally:
            MigrationExecutor(connection).migrate(leaves)
