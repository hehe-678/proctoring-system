from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.db import connection, connections
from django.test import Client, TransactionTestCase
from django.urls import reverse
from django.utils import timezone

from exams.models import ExamSession
from training.models import TrainingAttempt
from . import services
from .models import Registration
from .tests import RegistrationFixtures


class HandoffFixtures(RegistrationFixtures):
    def enroll(self, name, session=None, **attrs):
        profile, client = self.student(name, **attrs)
        session = session or self.exam
        self.assertEqual(self.apply(client, session).status_code, 302)
        return Registration.objects.get(session=session, student=profile), client

    def withdrawal(self, client, record):
        url = reverse("registration_withdraw", args=[record.session_id, record.pk])
        self.assertContains(client.get(reverse("registration_result", args=[record.pk])), f'action="{url}"')
        return url, {"csrfmiddlewaretoken": client.cookies["csrftoken"].value}

    def roster(self, session):
        return list(Registration.objects.filter(session=session).order_by("sequence")
                    .values_list("pk", "student_id", "sequence", "status"))

    def row(self, record, status):
        return record.pk, record.student_id, record.sequence, status

    def teacher_client(self, user):
        user.is_staff = True
        user.save()
        user.user_permissions.add(Permission.objects.get(codename="view_examsession"))
        client = Client(enforce_csrf_checks=True)
        client.force_login(user)
        client.get(reverse("admin:login"))
        client.get(reverse("admin:exams_examsession_changelist"))
        return client


class HandoffTests(HandoffFixtures, TransactionTestCase):
    def test_skips_all_ineligible_and_preserves_queue(self):
        self.exam.level = "doctoral"
        self.exam.save()
        records = [self.enroll(str(n), level="doctoral") for n in range(7)]
        (holder, client), (training, _), (level, _), (absent, _), (busy, _), (next_up, successor), (tail, _) = records
        conflicting = self.session("另一场")
        other_holder, _ = self.enroll("other-holder", conflicting)
        self.apply(successor, conflicting)
        revoked = Registration.objects.get(session=conflicting, student=next_up.student)
        TrainingAttempt.objects.filter(student_id=training.student.user_id).update(score=89)
        level.student.level = "masters"
        level.student.save()
        absent.student.absence_count = 2
        absent.student.save()
        Registration.objects.create(session=self.session("已有占用"), student=busy.student, sequence=1, status="accepted")
        form = self.withdrawal(client, holder)
        self.assertEqual(client.post(*form).status_code, 302)
        self.assertEqual(client.post(*form).status_code, 400)
        self.assertEqual(self.roster(self.exam), [
            self.row(r, status) for (r, _), status in zip(records, [
                "withdrawn", "waitlisted", "waitlisted", "waitlisted", "waitlisted", "accepted", "waitlisted",
            ])
        ])
        self.assertEqual(self.roster(conflicting), [self.row(other_holder, "accepted"), self.row(revoked, "revoked")])
        holder.student.refresh_from_db()
        self.assertEqual(holder.student.absence_count, 0)

    def test_authorization_vacancy_and_stale_teacher_form(self):
        holder, student = self.enroll("original-holder")
        outsider, other = self.student("outsider")
        url, data = self.withdrawal(student, holder)
        self.assertEqual(student.get(url).status_code, 405)
        self.assertEqual(student.post(url).status_code, 403)
        self.assertEqual(other.post(url, {"csrfmiddlewaretoken": other.cookies["csrftoken"].value}).status_code, 404)
        self.assertContains(student.post(url, data), "联系发布教师", status_code=400)
        remove = reverse("admin:exams_examsession_remove", args=[self.exam.pk, holder.pk])
        detail = reverse("admin:exams_examsession_change", args=[self.exam.pk])
        foreign = self.teacher_client(get_user_model().objects.create_user("foreign"))
        foreign.get(reverse("login"))
        denied = foreign.post(remove, {"csrfmiddlewaretoken": foreign.cookies["csrftoken"].value})
        self.assertNotContains(denied, "original-holder", status_code=404)
        self.assertEqual(self.roster(self.exam), [self.row(holder, "accepted")])
        publisher = self.teacher_client(self.teacher)
        self.assertContains(publisher.get(detail), f'action="{remove}"')
        self.assertEqual(publisher.get(remove).status_code, 405)
        self.assertEqual(publisher.post(remove).status_code, 403)
        data = {"csrfmiddlewaretoken": publisher.cookies["csrftoken"].value}
        self.assertRedirects(publisher.post(remove, data), detail)
        self.assertEqual(self.apply(other, self.exam).status_code, 302)
        self.assertEqual(publisher.post(remove, data).status_code, 400)
        current = Registration.objects.get(student=outsider)
        self.assertEqual((current.status, current.sequence), ("accepted", 2))
        replacement, _ = self.enroll("next-up")
        remove = reverse("admin:exams_examsession_remove", args=[self.exam.pk, current.pk])
        self.assertRedirects(publisher.post(remove, data), detail)
        self.assertEqual(self.roster(self.exam), [self.row(holder, "withdrawn"), self.row(current, "withdrawn"),
                                                 self.row(replacement, "accepted")])

    def test_publisher_cannot_mix_records_or_remove_at_lock_boundary(self):
        holder, _ = self.enroll("holder")
        self.enroll("successor")
        other_exam = self.session("同一教师的另一场")
        other_holder, _ = self.enroll("other-holder", other_exam)
        before = [self.roster(exam) for exam in (self.exam, other_exam)]
        publisher = self.teacher_client(self.teacher)
        publisher.get(reverse("admin:exams_examsession_change", args=[self.exam.pk]))
        data = {"csrfmiddlewaretoken": publisher.cookies["csrftoken"].value}
        mixed = reverse("admin:exams_examsession_remove", args=[self.exam.pk, other_holder.pk])
        self.assertEqual(publisher.post(mixed, data).status_code, 404)
        self.assertEqual([self.roster(exam) for exam in (self.exam, other_exam)], before)

        boundary = timezone.make_aware(services.start_at(self.exam)) - timedelta(hours=24)
        def exact_clock(execute, sql, params, many, context):
            if sql == "SELECT clock_timestamp()":
                return execute("SELECT %s::timestamptz", [boundary], many, context)
            return execute(sql, params, many, context)

        remove = reverse("admin:exams_examsession_remove", args=[self.exam.pk, holder.pk])
        with connection.execute_wrapper(exact_clock):
            self.assertContains(publisher.post(remove, data), "名单已锁定", status_code=400)
        self.assertEqual([self.roster(exam) for exam in (self.exam, other_exam)], before)

    def test_rollback_and_deadlock_retries(self):
        holder, client = self.enroll("holder")
        successor, candidate = self.enroll("successor")
        conflict = self.session("冲突候补")
        self.enroll("other-holder", conflict)
        self.assertEqual(self.apply(candidate, conflict).status_code, 302)
        initial_conflict = self.roster(conflict)
        occupied = self.session("重试期间录用")
        initial = self.roster(self.exam)
        form = self.withdrawal(client, holder)
        def inject(execute, sql, params, many, context):
            result = execute(sql, params, many, context)
            if sql.startswith('UPDATE "registrations_registration"') and params[0] == "withdrawn":
                raise RuntimeError("after withdrawal")
            return result

        with connection.execute_wrapper(inject), self.assertRaisesMessage(RuntimeError, "after withdrawal"):
            client.post(*form)
        self.assertEqual(self.roster(self.exam), initial)

        atomic_command = services._handoff
        for outcome, failures, expected in [("exhaust", 3, 503), ("time", 1, 400),
                                            ("eligibility", 1, 400), ("occupation", 1, 400),
                                            ("recover", 1, 302)]:
            with self.subTest(outcome=outcome):
                attempts = []
                transaction_ids = []
                def run(*args):
                    events = []
                    attempts.append(events)
                    if len(attempts) > failures:
                        if outcome == "time":
                            ExamSession.objects.filter(pk=self.exam.pk).update(date=self.exam.date - timedelta(days=7))
                        if outcome == "eligibility":
                            TrainingAttempt.objects.filter(student_id=successor.student.user_id).update(score=89)
                        if outcome == "occupation":
                            Registration.objects.create(session=occupied, student=successor.student,
                                                        sequence=1, status="accepted")

                    def deadlock(execute, sql, params, many, context):
                        result = execute(sql, params, many, context)
                        if "FOR UPDATE" in sql and '"exams_examsession"' in sql:
                            events.append("session lock")
                            with connection.cursor() as cursor:
                                cursor.execute("SELECT txid_current()")
                                transaction_ids.append(cursor.fetchone()[0])
                        elif "FOR UPDATE" in sql and '"registrations_studentprofile"' in sql:
                            events.append("student locks")
                        elif "clock_timestamp()" in sql:
                            events.append("clock")
                        elif '"training_trainingattempt"' in sql:
                            events.append("qualification")
                        elif sql.startswith("SELECT") and params and "accepted" in params and '"exams_examsession"' in sql:
                            events.append("occupation")
                        elif sql.startswith('UPDATE "registrations_registration"'):
                            events.append(params[0])
                            if params[0] == "revoked" and len(attempts) <= failures:
                                with connection.cursor() as cursor:
                                    cursor.execute("DO $$ BEGIN RAISE SQLSTATE '40P01'; END $$")
                        return result
                    with connection.execute_wrapper(deadlock):
                        return atomic_command(*args)

                with patch.object(services, "_handoff", run):
                    response = client.post(*form)
                self.assertEqual(response.status_code, expected)
                self.assertEqual(len(attempts), min(failures + 1, 3))
                self.assertEqual(len(set(transaction_ids)), len(attempts))
                checks = ["session lock", "student locks", "clock", "qualification", "occupation"]
                full = checks + ["withdrawn", "accepted", "revoked"]
                for index, events in enumerate(attempts):
                    required = full
                    if index >= failures:
                        required = {"time": checks[:3], "eligibility": checks[:4],
                                    "occupation": checks, "recover": full}[outcome]
                    self.assertEqual(events, required)
                if expected != 302:
                    self.assertEqual(self.roster(self.exam), initial)
                    self.assertEqual(self.roster(conflict), initial_conflict)
                self.exam.save()
                TrainingAttempt.objects.filter(student_id=successor.student.user_id).update(score=90)
                Registration.objects.filter(session=occupied).delete()
        self.assertEqual(self.roster(self.exam), [self.row(holder, "withdrawn"), self.row(successor, "accepted")])

    def competing_posts(self, requests, *, same_session):
        barrier = Barrier(2, timeout=15)
        def submit(client, form):
            pids = []
            def observe(execute, sql, params, many, context):
                first_lock = not pids and "FOR UPDATE" in sql and '"exams_examsession"' in sql
                if first_lock:
                    pids.append(context["connection"].connection.info.backend_pid)
                    if same_session:
                        barrier.wait()
                result = execute(sql, params, many, context)
                if first_lock and not same_session:
                    barrier.wait()
                return result
            try:
                with connection.execute_wrapper(observe):
                    response = client.post(*form)
                self.assertEqual(len(pids), 1)
                return response.status_code, pids[0]
            finally:
                connections.close_all()
        with ThreadPoolExecutor(max_workers=2) as pool:
            jobs = [pool.submit(submit, actor, form) for actor, form in requests]
            results = [job.result(timeout=30) for job in jobs]
        self.assertNotEqual(results[0][1], results[1][1])
        return [status for status, pid in results]

    def test_student_and_teacher_compete_for_same_record(self):
        holder, student = self.enroll("holder")
        successor, _ = self.enroll("successor")
        reserve, _ = self.enroll("reserve")
        publisher = self.teacher_client(self.teacher)
        remove = reverse("admin:exams_examsession_remove", args=[self.exam.pk, holder.pk])
        detail = reverse("admin:exams_examsession_change", args=[self.exam.pk])
        self.assertContains(publisher.get(detail), f'action="{remove}"')
        data = {"csrfmiddlewaretoken": publisher.cookies["csrftoken"].value}
        statuses = self.competing_posts([(student, self.withdrawal(student, holder)), (publisher, (remove, data))],
                                        same_session=True)
        self.assertCountEqual(statuses, [302, 400])
        self.assertEqual(self.roster(self.exam), [self.row(holder, "withdrawn"), self.row(successor, "accepted"),
                                                 self.row(reserve, "waitlisted")])

    def race(self, backups):
        exams = [self.exam, self.session("重叠")]
        holders = [self.enroll(f"holder-{i}", exam) for i, exam in enumerate(exams)]
        shared, client = self.student("shared")
        queued, reserves = [], []
        for i, exam in enumerate(exams):
            self.assertEqual(self.apply(client, exam).status_code, 302)
            queued.append(Registration.objects.get(student=shared, session=exam))
            reserves.append([self.enroll(f"reserve-{i}-{j}", exam)[0] for j in range(backups)])
        results = self.competing_posts([(actor, self.withdrawal(actor, record)) for record, actor in holders],
                                       same_session=False)
        winner = Registration.objects.get(student=shared, status="accepted").session_id
        for i, exam in enumerate(exams):
            won = exam.pk == winner
            replaced = won or backups > 0
            self.assertEqual(results[i], 302 if replaced else 400)
            expected = [self.row(holders[i][0], "withdrawn" if replaced else "accepted"),
                        self.row(queued[i], "accepted" if won else "revoked")]
            expected.extend(self.row(r, "accepted" if j == 0 and not won else "waitlisted")
                            for j, r in enumerate(reserves[i]))
            self.assertEqual(self.roster(exam), expected)

    def test_concurrent_handoffs_with_reserves(self):
        self.race(2)

    def test_concurrent_handoffs_without_reserves(self):
        self.race(0)
