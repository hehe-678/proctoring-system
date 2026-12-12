from datetime import timedelta

from django.test import TransactionTestCase
from django.urls import reverse
from django.utils import timezone

from .models import Attendance, Registration
from .services import start_at
from .test_attendance import AttendanceFixtures
from .test_locked_vacancy import clock_at


class ReapplicationTests(AttendanceFixtures, TransactionTestCase):
    def setUp(self):
        super().setUp()
        self.student_a = self.record.student
        self.seat = self.session("原录用场", date=self.exam.date + timedelta(days=7))
        self.queue = self.session("原候补场", date=self.exam.date + timedelta(days=8))
        self.assertEqual(self.apply(self.owner, self.seat).status_code, 302)
        self.seat_holder = self.seat.registration_set.get()
        self.successor, _ = self.enroll("乙", self.seat)
        self.tail, _ = self.enroll("丙", self.seat)
        self.queue_holder, _ = self.enroll("丁", self.queue)
        self.assertEqual(self.apply(self.owner, self.queue).status_code, 302)
        self.old_wait = self.queue.registration_set.get(student=self.student_a)
        self.first_wait, _ = self.enroll("戊", self.queue)
        self.last_wait, _ = self.enroll("己", self.queue)
        self.vacancy = self.session("无候补场", date=self.exam.date + timedelta(days=9))
        self.assertEqual(self.apply(self.owner, self.vacancy).status_code, 302)
        self.original = self.vacancy.registration_set.get()

        earlier = self.session("上学期", date=self.exam.date - timedelta(days=180))
        self.first = Registration.objects.create(session=earlier, student=self.student_a, sequence=1, status="accepted")
        absent = self.data | {"arrival": "absent", "departure": "none"}
        with clock_at(self.end):
            for record in (self.first, self.record):
                url = reverse("admin:exams_examsession_attendance", args=[record.session_id, record.pk])
                self.assertEqual(self.publisher.post(url, absent).status_code, 302)
            self.assert_absences(2)
            self.assertContains(self.apply(self.owner, self.seat), "累计缺席已达两次", status_code=400)
            self.after_handoff = [
                (self.seat_holder.pk, self.student_a.pk, 1, "restricted"),
                (self.successor.pk, self.successor.student_id, 2, "accepted"),
                (self.tail.pk, self.tail.student_id, 3, "waitlisted"),
            ]
            self.after_revocation = [
                (self.queue_holder.pk, self.queue_holder.student_id, 1, "accepted"),
                (self.old_wait.pk, self.student_a.pk, 2, "restricted"),
                (self.first_wait.pk, self.first_wait.student_id, 3, "waitlisted"),
                (self.last_wait.pk, self.last_wait.student_id, 4, "waitlisted"),
            ]
            self.assert_rosters()

    def correct_second_absence(self, instant):
        with clock_at(instant):
            correct = reverse("admin:exams_examsession_correct_attendance", args=[self.exam.pk, self.record.pk])
            self.assertContains(self.publisher.get(self.detail), f'action="{correct}"')
            self.assertRedirects(self.publisher.post(correct, self.data), self.detail)
            self.assert_absences(1)
            facts = Attendance.objects.values_list("arrival", "departure", "advance_notice")
            self.assertEqual(facts.get(pk=self.first.pk), ("absent", "none", False))
            self.assertEqual(facts.get(pk=self.record.pk), ("on_time", "finished", False))
            self.assert_rosters()

    def assert_absences(self, count):
        self.student_a.refresh_from_db()
        self.assertEqual(self.student_a.absence_count, count)
        facts = Attendance.objects.filter(registration__student=self.student_a)
        self.assertEqual(facts.count(), 2)
        self.assertEqual(facts.filter(arrival="absent", departure="none").count(), count)

    def assert_rosters(self):
        self.assertEqual(self.roster(self.seat), self.after_handoff)
        self.assertEqual(self.roster(self.queue), self.after_revocation)
        self.assertEqual(self.roster(self.vacancy), [self.row(self.original, "restricted")])

    def test_vacancy_after_restriction_uses_historical_sequence(self):
        self.verify_reapplication(self.vacancy, self.original, [self.row(self.original, "restricted")],
                                  2, "accepted")

    def verify_reapplication(self, session, old, before, sequence, status="waitlisted"):
        self.correct_second_absence(self.end)
        with clock_at(self.end):
            form = self.form(self.owner, session)
            response = self.owner.post(*form)
            new = session.registration_set.get(student=self.student_a, status=status)
            self.assertNotEqual(new.pk, old.pk)
            result = reverse("registration_result", args=[new.pk])
            expected = before + [(new.pk, self.student_a.pk, sequence, status)]
            self.assertRedirects(response, result)
            self.assertEqual(self.roster(session), expected)
            self.assertRedirects(self.owner.post(*form), result)
            self.assertEqual(self.roster(session), expected)
            self.assertContains(self.owner.get(result), f"{new.get_status_display()} · 场内序号 {sequence}")
            history = self.owner.get(reverse("registration_result", args=[old.pk]))
            self.assertContains(history, f"报名已撤销（累计缺席两次） · 场内序号 {old.sequence}")

    def test_original_holder_reapplies_as_fourth(self):
        self.verify_reapplication(self.seat, self.seat_holder, self.after_handoff, 4)
        self.assertEqual(self.roster(self.queue), self.after_revocation)

    def test_revoked_waitlisted_student_reapplies_after_queue(self):
        self.verify_reapplication(self.queue, self.old_wait, self.after_revocation, 5)
        self.assertEqual(self.roster(self.seat), self.after_handoff)

    def test_reapplication_to_full_session_at_lock_boundary(self):
        boundary = timezone.make_aware(start_at(self.seat)) - timedelta(hours=24)
        detail = reverse("session_detail", args=[self.seat.pk])
        with clock_at(boundary - timedelta(microseconds=1)):
            url, data = self.form(self.owner, self.seat)
            self.assertContains(self.owner.get(detail), f'<form method="post" action="{url}">')
        self.correct_second_absence(boundary)
        with clock_at(boundary):
            self.assertNotContains(self.owner.get(detail), f'action="{url}"')
            self.assertContains(self.owner.post(url, data), "名单已锁定，场次已满。", status_code=400)
        self.assert_rosters()
        self.assert_absences(1)
