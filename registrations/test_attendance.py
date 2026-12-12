from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import timedelta
from threading import Barrier

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.db import connection, connections
from django.test import Client, TestCase, TransactionTestCase
from django.urls import reverse
from django.utils import timezone

from .models import Attendance, AttendanceCredit, Registration
from .services import end_at
from .test_handoff import HandoffFixtures
from .test_locked_vacancy import clock_at


class AttendanceFixtures(HandoffFixtures):
    def setUp(self):
        super().setUp()
        self.record, self.owner = self.enroll("holder")
        self.publisher = self.teacher_client(self.teacher)
        self.detail = reverse("admin:exams_examsession_change", args=[self.exam.pk])
        self.url = reverse("admin:exams_examsession_attendance", args=[self.exam.pk, self.record.pk])
        self.result = reverse("registration_result", args=[self.record.pk])
        self.end = timezone.make_aware(end_at(self.exam))
        self.publisher.get(self.detail)
        self.data = {"csrfmiddlewaretoken": self.publisher.cookies["csrftoken"].value,
                     "arrival": "on_time", "departure": "finished"}


class AttendanceTests(AttendanceFixtures, TestCase):
    def verify_result(self, arrival, departure, notice, standard, units, hours, reason, absences):
        self.exam.standard_units = standard
        self.exam.save()
        with clock_at(self.end):
            self.assertContains(self.publisher.get(self.detail), f'action="{self.url}"')
            data = self.data | {"arrival": arrival, "departure": departure}
            if notice:
                data["advance_notice"] = "on"
            for _ in range(2):
                self.assertEqual(self.publisher.post(self.url, data).status_code, 302)
        facts = Attendance.objects.get(registration=self.record)
        credit = AttendanceCredit.objects.get(attendance=facts)
        self.assertEqual((facts.arrival, facts.departure, facts.advance_notice), (arrival, departure, notice))
        self.assertEqual((credit.units, credit.reason), (units, reason))
        self.record.student.refresh_from_db()
        self.assertEqual(self.record.student.absence_count, absences)
        for page in (self.owner.get(self.result), self.publisher.get(self.detail)):
            for label in (f"认定学时：{hours}", credit.get_reason_display(), facts.get_arrival_display(),
                          facts.get_departure_display(), "已事先告知" if notice else "未事先告知"):
                self.assertContains(page, label)

    def test_on_time_at_start_full_credit(self):
        self.verify_result("on_time", "finished", False, 6, 6, "1.5", "full", 0)

    def test_only_late(self):
        self.verify_result("late", "finished", False, 2, 1, "0.25", "late", 0)

    def test_only_early(self):
        self.verify_result("on_time", "early", False, 6, 3, "0.75", "early", 0)

    def test_absent_with_notice(self):
        self.verify_result("absent", "none", True, 6, 0, "0", "absent", 1)

    def test_late_and_early(self):
        self.verify_result("late", "early", False, 6, 0, "0", "both", 1)

    def test_time_permission_csrf_and_consistency(self):
        foreign = self.teacher_client(get_user_model().objects.create_user("other"))
        foreign.get(reverse("login"))
        _, outsider = self.student("outsider")
        self.assertEqual(outsider.get(self.result).status_code, 404)
        with clock_at(self.end - timedelta(microseconds=1)):
            self.assertNotContains(self.publisher.get(self.detail), f'action="{self.url}"')
            self.assertEqual(self.publisher.post(self.url, self.data).status_code, 400)
        with clock_at(self.end):
            self.assertEqual(self.publisher.get(self.url).status_code, 405)
            self.assertEqual(self.publisher.post(self.url).status_code, 403)
            self.assertEqual(foreign.post(self.url, self.data | {
                "csrfmiddlewaretoken": foreign.cookies["csrftoken"].value}).status_code, 404)
            self.assertEqual(self.owner.post(self.url, self.data | {
                "csrfmiddlewaretoken": self.owner.cookies["csrftoken"].value}).status_code, 302)
            self.assertEqual(self.publisher.post(self.url, self.data | {"arrival": "absent"}).status_code, 400)
            self.assertEqual(self.publisher.post(self.url, self.data | {"departure": "none"}).status_code, 400)
        self.assertFalse(Attendance.objects.exists())

    def test_ineligible_records(self):
        absent = self.data | {"arrival": "absent", "departure": "none"}
        with clock_at(self.end):
            for status in Registration.Status.values:
                if status != Registration.Status.ACCEPTED:
                    Registration.objects.filter(pk=self.record.pk).update(status=status)
                    self.assertEqual(self.publisher.post(self.url, absent).status_code, 404)
            Registration.objects.filter(pk=self.record.pk).update(status=Registration.Status.ACCEPTED)
            self.exam.cancelled_at = self.end - timedelta(days=1)
            self.exam.save()
            self.assertEqual(self.publisher.post(self.url, absent).status_code, 400)
        self.assertFalse(Attendance.objects.exists())
        self.assertFalse(AttendanceCredit.objects.exists())
        self.record.student.refresh_from_db()
        self.assertEqual(self.record.student.absence_count, 0)

    def test_stale_profile_form_preserves_confirmed_absence(self):
        self.teacher.user_permissions.add(Permission.objects.get(codename="change_studentprofile"))
        profile = self.record.student
        url = reverse("admin:registrations_studentprofile_change", args=[profile.pk])
        self.assertNotContains(self.publisher.get(url), 'name="absence_count"')
        with clock_at(self.end):
            absent = self.data | {"arrival": "absent", "departure": "none"}
            self.assertEqual(self.publisher.post(self.url, absent).status_code, 302)
        data = {"csrfmiddlewaretoken": self.data["csrfmiddlewaretoken"], "level": "doctoral", "absence_count": "0"}
        self.assertEqual(self.publisher.post(url, data).status_code, 302)
        profile.refresh_from_db()
        self.assertEqual((profile.level, profile.absence_count), ("doctoral", 1))

    def test_invalid_notice_preserves_selections_and_requires_owner(self):
        data = self.data | {"arrival": "late", "advance_notice": "unknown"}
        with clock_at(self.end):
            page = self.publisher.post(self.url, data)
            self.assertContains(page, "请选择有效的事先告知情况", status_code=400)
            self.assertContains(page, '<option value="late" selected>', status_code=400)
            other = self.teacher_client(get_user_model().objects.create_user("foreign"))
            other.get(reverse("login"))
            self.assertEqual(other.post(self.url, data | {
                "csrfmiddlewaretoken": other.cookies["csrftoken"].value}).status_code, 404)
        self.assertFalse(Attendance.objects.exists())

    def test_conflicting_resubmission_and_private_result(self):
        _, outsider = self.student("outsider")
        self.assertContains(self.owner.get(self.result), "出勤待确认")
        with clock_at(self.end):
            self.assertEqual(self.publisher.post(self.url, self.data | {
                "arrival": "absent", "departure": "none", "advance_notice": "on"}).status_code, 302)
            self.assertContains(self.publisher.post(self.url, self.data), "该报名已确认出勤", status_code=400)
        facts = Attendance.objects.get(registration=self.record)
        self.assertEqual((facts.arrival, facts.departure, facts.advance_notice), ("absent", "none", True))
        self.assertEqual((facts.credit.units, facts.credit.reason), (0, "absent"))
        self.record.student.refresh_from_db()
        self.assertEqual(self.record.student.absence_count, 1)
        self.assertContains(self.owner.get(self.result), "全程未到（缺席）")
        self.assertEqual(outsider.get(self.result).status_code, 404)
        self.assertNotContains(outsider.get(reverse("registration_results")), self.exam.name)


class ConcurrentSubmissionMixin:
    def submit_pair(self, submissions, lock_table, second=None):
        if second is None:
            second = Client(enforce_csrf_checks=True)
            second.cookies = deepcopy(self.publisher.cookies)
        barrier = Barrier(2, timeout=15)

        def submit(client, submission):
            url, data = submission
            pids = []

            def meet_at_session_lock(execute, sql, params, many, context):
                if not pids and "FOR UPDATE" in sql and lock_table in sql:
                    pids.append(connection.connection.info.backend_pid)
                    barrier.wait()
                return execute(sql, params, many, context)

            try:
                with clock_at(self.end), connection.execute_wrapper(meet_at_session_lock):
                    response = client.post(url, data)
                self.assertEqual(len(pids), 1)
                return pids[0], response
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(submit, (self.publisher, second), submissions))
        self.assertNotEqual(results[0][0], results[1][0])
        return [response for _, response in results]


class ConcurrentAttendanceTests(ConcurrentSubmissionMixin, AttendanceFixtures, TransactionTestCase):
    def test_duplicate_absence_from_two_connections(self):
        data = self.data | {"arrival": "absent", "departure": "none"}
        responses = self.submit_pair([(self.url, data)] * 2, '"exams_examsession"')
        self.assertEqual([r.status_code for r in responses], [302, 302])
        self.assertEqual(Attendance.objects.count(), 1)
        self.assertEqual(AttendanceCredit.objects.count(), 1)
        self.record.student.refresh_from_db()
        self.assertEqual(self.record.student.absence_count, 1)

    def test_conflicting_confirmations_from_two_pages(self):
        with clock_at(self.end):
            for _ in range(2):
                self.assertContains(self.publisher.get(self.detail), f'action="{self.url}"')
        dual = self.data | {"arrival": "late", "departure": "early", "advance_notice": "on"}
        submissions = [(self.url, self.data), (self.url, dual)]
        responses = self.submit_pair(submissions, '"exams_examsession"')
        self.assertCountEqual([r.status_code for r in responses], [302, 400])
        index = next(i for i, r in enumerate(responses) if r.status_code == 302)
        self.assertEqual(responses[index].url, self.detail)
        facts = Attendance.objects.get()
        credit = AttendanceCredit.objects.get(attendance=facts)
        self.record.student.refresh_from_db()
        expected = [("on_time", "finished", False, 6, "full", 0), ("late", "early", True, 0, "both", 1)][index]
        self.assertEqual((facts.arrival, facts.departure, facts.advance_notice, credit.units,
                          credit.reason, self.record.student.absence_count), expected)
        denied = responses[1-index]
        self.assertContains(denied, "该报名已确认出勤", status_code=400)
        self.assertNotContains(denied, f'action="{self.url}"', status_code=400)
        for page, status in [(denied, 400), (self.owner.get(self.result), 200)]:
            self.assertContains(page, credit.get_reason_display(), status_code=status)
            self.assertContains(page, f"认定学时：{credit.hours}", status_code=status)

    def test_two_sessions_count_both_absences(self):
        earlier = self.session("前一场", date=self.exam.date - timedelta(days=1))
        self.assertEqual(self.apply(self.owner, earlier).status_code, 302)
        previous = Registration.objects.get(session=earlier, student=self.record.student)
        other_url = reverse("admin:exams_examsession_attendance", args=[earlier.pk, previous.pk])
        absent = self.data | {"arrival": "absent", "departure": "none"}
        responses = self.submit_pair([(url, absent) for url in (other_url, self.url)], '"registrations_studentprofile"')
        self.assertEqual([r.status_code for r in responses], [302, 302])
        self.assertCountEqual(AttendanceCredit.objects.filter(units=0, reason="absent")
                              .values_list("attendance_id", flat=True), [previous.pk, self.record.pk])
        self.record.student.refresh_from_db()
        self.assertEqual(self.record.student.absence_count, 2)
