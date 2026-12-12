import re
from collections import defaultdict
from datetime import date, time, timedelta
from decimal import Decimal
from html import unescape

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from registrations.models import Registration, StudentProfile
from .models import ExamSession


class TeacherStatisticsTests(TestCase):
    def setUp(self):
        self.list_url = reverse("admin:exams_examsession_changelist")
        self.stats_url = reverse("admin:exams_examsession_statistics")
        self.a, self.client_a = self.teacher("teacher-a")
        self.b, self.client_b = self.teacher("teacher-b")
        self.master = self.student("master-one", "masters")
        self.doctor = self.student("doctor-one", "doctoral")

    def teacher(self, name, can_view=True):
        user = get_user_model().objects.create_user(name, password="teacher-password", is_staff=True)
        if can_view:
            user.user_permissions.add(Permission.objects.get(content_type__app_label="exams", codename="view_examsession"))
        client = Client(enforce_csrf_checks=True)
        url = reverse("admin:login")
        self.assertContains(client.get(url), 'name="password"')
        response = client.post(url, {"username": name, "password": "teacher-password",
                                     "csrfmiddlewaretoken": client.cookies["csrftoken"].value})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(int(client.session["_auth_user_id"]), user.pk)
        return user, client

    def student(self, name, level):
        return StudentProfile.objects.create(user=get_user_model().objects.create_user(name), level=level)

    def record(self, teacher, student, name, day, units=4):
        session = ExamSession.objects.create(publisher=teacher, name=name, date=date(2020, 1, 1) + timedelta(days=day),
                                             start_time=time(9), end_time=time(10), level="both", location="考场",
                                             arrival_minutes=10, standard_units=units)
        return Registration.objects.create(session=session, student=student, sequence=1, status="accepted")

    def detail(self, record):
        return reverse("admin:exams_examsession_change", args=[record.session_id])

    def assert_session_scope(self, client, own, foreign):
        listing = client.get(self.list_url)
        self.assertContains(listing, f'href="{self.stats_url}"')
        self.assertContains(listing, own.session.name)
        self.assertNotContains(listing, foreign.session.name)
        denied = client.get(self.detail(foreign), follow=True)
        self.assertNotContains(denied, foreign.session.name)
        self.assertNotContains(denied, "认定学时：")

    def submit(self, client, record, arrival, departure, correct=False):
        action = "correct_attendance" if correct else "attendance"
        url = reverse("admin:exams_examsession_" + action, args=[record.session_id, record.pk])
        self.assertContains(client.get(self.detail(record)), f'action="{url}"')
        response = client.post(url, {"arrival": arrival, "departure": departure,
                                     "csrfmiddlewaretoken": client.cookies["csrftoken"].value})
        self.assertRedirects(response, self.detail(record))

    def assert_summary(self, client, records, expected):
        students = defaultdict(lambda: [Decimal(0), 0, 0])
        levels = defaultdict(lambda: [Decimal(0), 0, 0])
        for record in records:
            page = client.get(self.detail(record)).content.decode()
            hours = Decimal(re.search(r"认定学时：([0-9.]+)", page)[1])
            arrival, departure = re.search(r"<p>出勤：([^·]+) · ([^·]+) ·", page).groups()
            late = arrival == "开考后到场"
            absent = arrival == "全程未到" or (late and departure == "早退")
            for total in (students[record.student.user.username], levels[record.student.get_level_display()]):
                total[0] += hours
                total[1] += late
                total[2] += absent
        self.assertEqual(dict(students), expected)
        page = client.get(self.stats_url)
        self.assertEqual(page.status_code, 200)
        bodies = re.findall(r"<tbody>(.*?)</tbody>", page.content.decode(), re.S)
        self.assertEqual(len(bodies), 2)
        tables = []
        for body, totals in zip(bodies, (students, levels)):
            body = re.sub(r">\s+<", "><", body)
            rows = re.findall(r'<tr><th scope="row">(.*?)</th><td>(.*?)</td><td>(.*?)</td><td>(.*?)</td></tr>', body)
            self.assertEqual(len(rows), len(re.findall(r"<tr\b", body)))
            self.assertEqual(len(rows), len(totals))
            displayed = {unescape(name): [Decimal(hours), int(late), int(absent)]
                         for name, hours, late, absent in rows}
            self.assertEqual(displayed, totals)
            tables.append(displayed)
        return tables

    def test_same_level_subtotal_reconciles_with_multiple_sessions(self):
        early = self.record(self.a, self.master, "仅早退", 1, 6)
        both = self.record(self.a, self.master, "迟到并早退", 2)
        successor = self.record(self.a, self.master, "关联计零", 3)
        second_master = self.student("master-two", "masters")
        late = self.record(self.a, second_master, "仅迟到", 4, 2)
        for record, arrival, departure in ((early, "on_time", "early"), (both, "late", "early"),
                                           (successor, "on_time", "finished"), (late, "late", "finished")):
            self.submit(self.client_a, record, arrival, departure)
        self.assertContains(self.client_a.get(self.detail(successor)), "首次缺席后下一场计零")

        def reconcile(first_student, subtotal):
            students, levels = self.assert_summary(self.client_a, [early, both, successor, late], {
                "master-one": first_student, "master-two": [Decimal("0.25"), 1, 0],
            })
            self.assertEqual(levels["硕士"], subtotal)
            self.assertEqual(levels["硕士"], [sum(column) for column in zip(*students.values())])

        reconcile([Decimal("0.75"), 1, 1], [1, 2, 1])
        self.submit(self.client_a, both, "on_time", "finished", correct=True)
        self.assertContains(self.client_a.get(self.detail(successor)), "正常履约（全额）")
        reconcile([Decimal("2.75"), 0, 0], [3, 1, 0])

    def test_authenticated_student_cannot_read_teacher_statistics(self):
        record = self.record(self.a, self.master, "学生已有认定", 1)
        self.submit(self.client_a, record, "on_time", "finished")
        client = Client(enforce_csrf_checks=True)
        user = self.master.user
        user.set_password("student-password")
        user.save(update_fields=["password"])
        login = reverse("login")
        client.get(login)
        client.post(login, {"username": user.username, "password": "student-password",
                            "csrfmiddlewaretoken": client.cookies["csrftoken"].value})
        self.assertEqual(int(client.session["_auth_user_id"]), user.pk)
        self.assertContains(client.get(reverse("registration_results")), "累计认定学时：1")
        self.assertRedirects(client.get(self.stats_url), reverse("admin:login") + "?next=" + self.stats_url,
                             fetch_redirect_response=False)

    def test_two_publishers_and_level_totals(self):
        master = self.record(self.a, self.master, "甲硕士场", 1, 6)
        doctor = self.record(self.a, self.doctor, "甲博士场", 2)
        other = self.record(self.b, self.master, "乙硕士场", 3)
        self.submit(self.client_a, master, "on_time", "early")
        self.submit(self.client_a, doctor, "late", "early")
        self.submit(self.client_b, other, "on_time", "finished")
        for record in (master, doctor):
            self.assertContains(self.client_a.get(self.detail(record)), " · 早退 · ")
        for client, own, foreign in ((self.client_a, master, other), (self.client_b, other, master)):
            self.assert_session_scope(client, own, foreign)
        expected = {"master-one": [Decimal("0.75"), 0, 0], "doctor-one": [0, 1, 1]}
        self.assert_summary(self.client_a, [master, doctor], expected)
        self.assert_summary(self.client_b, [other], {"master-one": [1, 0, 0]})
        second = self.record(self.a, self.student("master-two", "masters"), "甲另一个硕士场", 4, 2)
        self.submit(self.client_a, second, "late", "finished")
        expected["master-two"] = [Decimal("0.25"), 1, 0]
        self.assert_summary(self.client_a, [master, doctor, second], expected)
        repeat = self.record(self.a, self.doctor, "甲第二次博士场", 5)
        self.submit(self.client_a, repeat, "late", "early")
        expected["doctor-one"] = [0, 2, 2]
        self.assert_summary(self.client_a, [master, doctor, second, repeat], expected)

    def test_correction_refreshes_other_publishers_committed_credit(self):
        first = self.record(self.a, self.master, "首次缺席", 1)
        next_exam = self.record(self.b, self.master, "后续正常履约", 2)
        self.submit(self.client_a, first, "absent", "none")
        self.submit(self.client_b, next_exam, "on_time", "finished")
        self.assert_summary(self.client_a, [first], {"master-one": [0, 0, 1]})
        self.assert_summary(self.client_b, [next_exam], {"master-one": [0, 0, 0]})
        self.submit(self.client_a, first, "on_time", "finished", correct=True)
        self.assert_summary(self.client_a, [first], {"master-one": [1, 0, 0]})
        self.assert_summary(self.client_b, [next_exam], {"master-one": [1, 0, 0]})
        self.assert_session_scope(self.client_a, first, next_exam)

    def test_history_cancellations_pending_and_repeated_accepted_sessions(self):
        old = self.record(self.a, self.master, "重报", 1)
        self.submit(self.client_a, old, "late", "finished")
        old.status = Registration.Status.WITHDRAWN
        old.save(update_fields=["status"])
        active = Registration.objects.create(session=old.session, student=self.master, sequence=2, status="accepted")
        self.submit(self.client_a, active, "on_time", "finished")
        second = self.record(self.a, self.master, "再履约", 2, 6)
        self.submit(self.client_a, second, "on_time", "early")
        cancelled = self.record(self.a, self.doctor, "取消", 3)
        self.submit(self.client_a, cancelled, "late", "early")
        cancelled.session.cancelled_at = timezone.now()
        cancelled.session.save(update_fields=["cancelled_at"])
        self.record(self.a, self.doctor, "待确认", 4)
        self.assert_summary(self.client_a, [active, second], {"master-one": [Decimal("1.75"), 0, 0]})

    def test_empty_and_permissions(self):
        self.assertContains(self.client_a.get(self.stats_url), "暂无已认定的出勤记录。", count=2)
        _, restricted = self.teacher("no-view", can_view=False)
        self.assertEqual(restricted.get(self.stats_url).status_code, 403)
        self.assertEqual(Client().get(self.stats_url).status_code, 302)
