from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from .models import AttendanceCredit, Registration
from .test_attendance import AttendanceFixtures
from .test_locked_vacancy import clock_at


class StudentCreditSummaryTests(AttendanceFixtures, TestCase):
    def setUp(self):
        super().setUp()
        self.summary = reverse("registration_results")
        self.assertContains(self.owner.get(reverse("session_catalog")), f'href="{self.summary}"')
        previous_teacher = get_user_model().objects.create_user("previous-publisher")
        self.previous_publisher = self.teacher_client(previous_teacher)
        self.previous = self.session("上学期秋季场", date=self.exam.date - timedelta(days=180),
                                     publisher=previous_teacher, standard_units=2)
        self.late = Registration.objects.create(student=self.record.student, session=self.previous,
                                                sequence=1, status="accepted")
        self.attest(self.previous_publisher, self.late, "late", "finished")
        self.attest(self.publisher, self.record, "on_time", "early")

    def attest(self, client, record, arrival, departure, *, correct=False):
        action = "correct_attendance" if correct else "attendance"
        url = reverse("admin:exams_examsession_" + action, args=[record.session_id, record.pk])
        with clock_at(self.end):
            response = client.post(url, {"csrfmiddlewaretoken": client.cookies["csrftoken"].value,
                                         "arrival": arrival, "departure": departure})
        self.assertRedirects(response, reverse("admin:exams_examsession_change", args=[record.session_id]),
                             fetch_redirect_response=False)

    def summary_for(self, client, hours):
        page = client.get(self.summary)
        self.assertEqual(page.status_code, 200)
        # A total of 1 must not match 1.75.
        self.assertRegex(page.content.decode(), rf"累计认定学时：{hours.replace('.', '[.]')}(?![.0-9])")
        return page

    def detail_from(self, page, client, record):
        url = reverse("registration_result", args=[record.pk])
        self.assertContains(page, f'href="{url}"')
        detail = client.get(url)
        self.assertContains(detail, record.session.name)
        return detail

    def assert_credit(self, page, record, facts, credit, units):
        detail = self.detail_from(page, self.owner, record)
        self.assertContains(detail, facts)
        self.assertContains(detail, credit)
        self.assertEqual(AttendanceCredit.objects.get(attendance_id=record.pk).units, units)

    def test_two_publishers_and_semesters(self):
        page = self.summary_for(self.owner, "1")
        self.assert_credit(page, self.late, "开考后到场 · 完成全场", "认定学时：0.25 · 迟到（半额）", 1)
        self.assert_credit(page, self.record, "开考时已到 · 早退", "认定学时：0.75 · 早退（半额）", 3)
        detail = self.detail_from(page, self.owner, self.record)
        for result in (page, detail):
            self.assertContains(result, f"{self.exam.date} 09:00–10:00 · 一号考场")
            self.assertContains(result, f"要求到场 {self.exam.date} 08:45")
            self.assertNotContains(result, "实际监考时长")

    def test_student_without_registrations(self):
        _, client = self.student("尚未报名")
        page = self.summary_for(client, "0")
        self.assertContains(page, "暂无报名记录")

    def test_correction_updates_summary_and_detail(self):
        self.summary_for(self.owner, "1")
        self.attest(self.publisher, self.record, "on_time", "finished", correct=True)
        page = self.summary_for(self.owner, "1.75")
        self.assert_credit(page, self.record, "开考时已到 · 完成全场", "认定学时：1.5 · 正常履约（全额）", 6)
        self.assert_credit(page, self.late, "开考后到场 · 完成全场", "认定学时：0.25 · 迟到（半额）", 1)

    def test_pending_zero_and_cancelled_history(self):
        pending = self.session("待确认场", date=self.exam.date - timedelta(days=1))
        record = Registration.objects.create(session=pending, student=self.record.student, sequence=1,
                                             status="accepted")
        detail = self.detail_from(self.summary_for(self.owner, "1"), self.owner, record)
        self.assertContains(detail, "出勤待确认")
        self.assertNotContains(detail, "认定学时：0")

        # Use the latest session for the absence so it has no subsequent confirmed obligation.
        self.attest(self.publisher, self.record, "absent", "none", correct=True)
        page = self.summary_for(self.owner, "0.25")
        self.assert_credit(page, self.record, "全程未到 · 未到场", "认定学时：0 · 全程未到（缺席）", 0)

        future = self.session("取消前录用", date=self.exam.date + timedelta(days=1))
        self.assertEqual(self.apply(self.owner, future).status_code, 302)
        cancelled = future.registration_set.get()
        cancel = reverse("admin:exams_examsession_cancel", args=[future.pk])
        self.assertEqual(self.publisher.post(cancel, self.data).status_code, 302)
        detail = self.detail_from(self.summary_for(self.owner, "0.25"), self.owner, cancelled)
        self.assertContains(detail, "已取消")
        self.assertNotContains(detail, "出勤待确认")
        self.assertNotContains(detail, "认定学时：")

    def test_reapplication_credits_one_registration(self):
        session = self.session("再次报名场", date=self.exam.date - timedelta(days=2))
        with clock_at(self.end - timedelta(days=5)):
            self.assertEqual(self.apply(self.owner, session).status_code, 302)
            old = session.registration_set.get(student=self.record.student)
            remove = reverse("admin:exams_examsession_remove", args=[session.pk, old.pk])
            self.assertEqual(self.publisher.post(remove, self.data).status_code, 302)
            self.assertEqual(self.apply(self.owner, session).status_code, 302)
        new = session.registration_set.get(status="accepted", sequence=2)
        self.assertNotEqual(new.pk, old.pk)
        self.attest(self.publisher, new, "on_time", "finished")
        page = self.summary_for(self.owner, "2.5")
        history = self.detail_from(page, self.owner, old)
        self.assertContains(history, "已退出 · 场内序号 1")
        self.assertNotContains(history, "认定学时：")
        self.assert_credit(page, new, "开考时已到 · 完成全场", "认定学时：1.5 · 正常履约（全额）", 6)

    def test_private_totals_details_and_catalog(self):
        session = self.session("另一学生的场次", date=self.exam.date - timedelta(days=1), standard_units=4)
        other, client = self.student("独立学时学生")
        record = Registration.objects.create(session=session, student=other, sequence=1, status="accepted")
        self.attest(self.publisher, record, "late", "finished")
        mine = self.summary_for(self.owner, "1")
        theirs = self.summary_for(client, "0.5")
        self.assertNotContains(mine, session.name)
        self.detail_from(theirs, client, record)
        for private in (self.record, self.late):
            self.assertNotContains(theirs, private.session.name)
            self.assertEqual(client.get(reverse("registration_result", args=[private.pk])).status_code, 404)
        self.assertEqual(self.owner.get(reverse("registration_result", args=[record.pk])).status_code, 404)
        for actor in (client, self.owner):
            catalog = actor.get(reverse("session_catalog"))
            for exam in (self.exam, self.previous, session):
                self.assertContains(catalog, exam.name)
            self.assertContains(catalog, "标准学时")
            for private in (self.record, self.late, record):
                self.assertNotContains(catalog, reverse("registration_result", args=[private.pk]))
            for label in ("累计认定学时", "认定学时：", "迟到（半额）", "早退（半额）", "独立学时学生"):
                self.assertNotContains(catalog, label)
