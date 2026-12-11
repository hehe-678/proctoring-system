from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import date, time, timedelta
from importlib import import_module
from threading import Barrier, Event
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib import admin
from django.db import IntegrityError, connection, connections, transaction
from django.test import Client, RequestFactory, TestCase, TransactionTestCase
from django.urls import reverse

from exams.models import ExamSession
from training.models import TrainingAttempt

from .models import Registration, StudentProfile


class RegistrationFixtures:
    def setUp(self):
        self.teacher = get_user_model().objects.create_user("teacher")
        self.exam = self.session("第一场")

    def session(self, name, **changes):
        fields = dict(publisher=self.teacher, name=name, date=date.today() + timedelta(days=7),
                      start_time=time(9), end_time=time(10), arrival_minutes=15,
                      location="一号考场", level="both", standard_units=6)
        return ExamSession.objects.create(**(fields | changes))

    def student(self, name, level="masters", absences=0, score=90):
        user = get_user_model().objects.create_user(name, password="test-student")
        profile = StudentProfile.objects.create(user=user, level=level, absence_count=absences)
        TrainingAttempt.objects.create(student=user, score=score, semester="上学期")
        client = Client(enforce_csrf_checks=True)
        login = reverse("login")
        client.get(login)
        response = client.post(login, {"username": name, "password": "test-student",
                                       "csrfmiddlewaretoken": client.cookies["csrftoken"].value})
        self.assertRedirects(response, reverse("session_catalog"))
        return profile, client

    def form(self, client, session):
        url = reverse("registration_apply", args=[session.pk])
        detail = client.get(reverse("session_detail", args=[session.pk]))
        self.assertContains(detail, f'action="{url}"')
        return url, {"csrfmiddlewaretoken": client.cookies["csrftoken"].value}

    def apply(self, client, session, **extra):
        url, data = self.form(client, session)
        return client.post(url, data | extra)


class StudentRegistrationTests(RegistrationFixtures, TestCase):
    def test_profile_admin_preserves_result_owner(self):
        profile, client = self.student("owner")
        self.apply(client, self.exam)
        profile_admin = admin.site.get_model_admin(StudentProfile)
        request = RequestFactory().get("/")
        request.user = self.teacher
        self.assertIn("user", profile_admin.get_form(request).base_fields)
        self.assertNotIn("user", profile_admin.get_form(request, profile).base_fields)

    def test_student_workflow_and_private_results(self):
        student, client = self.student("master")
        other, second = self.student("doctor", level="doctoral")
        catalog = client.get(reverse("session_catalog"))
        for value in ["第一场", "一号考场", "09:00", "10:00", "08:45", "硕博均可", "1.5"]:
            self.assertContains(catalog, value)
        url, _ = self.form(client, self.exam)
        self.assertEqual(client.get(url).status_code, 405)
        self.assertEqual(client.post(url).status_code, 403)
        first = self.apply(client, self.exam, student=other.pk)
        wait = self.apply(second, self.exam)
        self.assertContains(client.get(first.url), "录用 · 场内序号 1")
        self.assertContains(second.get(wait.url), "候补 · 场内序号 2")
        self.assertEqual(second.get(first.url).status_code, 404)
        self.assertEqual(self.apply(client, self.exam).url, first.url)
        self.assertEqual(Registration.objects.filter(student=student).count(), 1)
        client.logout()
        self.assertRedirects(client.get(first.url), reverse("login") + "?next=" + first.url,
                             fetch_redirect_response=False)
        self.assertTrue(client.login(username="master", password="test-student"))
        self.assertContains(client.get(reverse("registration_results")), "录用 · 场内序号 1")
        self.assertNotContains(client.get(reverse("registration_results")), "候补")
        doctoral = self.session("博士专场", level="doctoral", date=self.exam.date + timedelta(days=1))
        self.assertEqual(self.apply(second, doctoral).status_code, 302)

    def test_ineligible_requests(self):
        doctoral = self.session("博士专场", level="doctoral")
        for name, exam, attrs, reason in [
            ("training", self.exam, {"score": 89}, "尚未通过培训"),
            ("level", doctoral, {}, "仅限博士"),
            ("absent", self.exam, {"absences": 2}, "累计缺席"),
        ]:
            profile, client = self.student(name, **attrs)
            response = self.apply(client, exam, level="doctoral", absence_count=0)
            self.assertContains(response, reason, status_code=400)
            self.assertFalse(Registration.objects.filter(student=profile).exists())

    def test_arrival_overlap_and_touching_intervals(self):
        profile, client = self.student("first")
        _, second = self.student("other")
        self.assertEqual(self.apply(client, self.exam).status_code, 302)
        following = self.session("下一场", start_time=time(10), end_time=time(11))
        for occupied in (False, True):
            if occupied:
                self.assertEqual(self.apply(second, following).status_code, 302)
            self.assertContains(self.apply(client, following), "时间重叠", status_code=400)
            self.assertFalse(Registration.objects.filter(session=following, student=profile).exists())
        touching = self.session("可衔接", start_time=time(10, 15), end_time=time(11))
        self.assertEqual(self.apply(client, touching).status_code, 302)

    def test_constraints_and_atomic_rollback(self):
        profile, client = self.student("first")
        other, _ = self.student("other")
        original = Registration.save

        def fail_after_insert(instance, *args, **kwargs):
            original(instance, *args, **kwargs)
            raise RuntimeError("injected failure")

        with patch.object(Registration, "save", fail_after_insert), self.assertRaisesMessage(RuntimeError, "injected failure"):
            self.apply(client, self.exam)
        self.assertFalse(Registration.objects.exists())
        self.apply(client, self.exam)
        for student, sequence, status in [(other, 1, "waitlisted"), (other, 2, "accepted"), (profile, 2, "waitlisted")]:
            with self.assertRaises(IntegrityError), transaction.atomic():
                Registration.objects.create(session=self.exam, student=student, sequence=sequence, status=status)


class CrossSessionWaitlistTests(RegistrationFixtures, TransactionTestCase):
    def test_upgrade_reconciles_existing_conflicts(self):
        student, _ = self.student("legacy")
        other, _ = self.student("other")
        overlapping = self.session("提前到场", start_time=time(10), end_time=time(11))
        touching = self.session("恰好衔接", start_time=time(10, 15), end_time=time(11))
        for session, owner, status, sequence in [
            (self.exam, student, "accepted", 1), (overlapping, student, "waitlisted", 3),
            (overlapping, other, "waitlisted", 4), (touching, student, "waitlisted", 2),
        ]:
            Registration.objects.create(session=session, student=owner, status=status, sequence=sequence)
        migration = import_module("registrations.migrations.0002_revoked_waitlist_status")
        with connection.cursor() as cursor:
            cursor.execute(migration.RECONCILE_WAITLISTS)
        self.assertEqual(list(Registration.objects.order_by("pk").values_list("status", "sequence")),
                         [("accepted", 1), ("revoked", 3), ("waitlisted", 4), ("waitlisted", 2)])

    def test_direct_acceptance_revokes_only_overlapping_waitlists(self):
        overlapping = self.session("提前到场重叠", start_time=time(10), end_time=time(11))
        touching = self.session("首尾相接", start_time=time(10, 15), end_time=time(11))
        vacancy = self.session("空缺录用")
        sessions = [self.exam, overlapping, touching]
        student, client = self.student("applicant")
        for index, session in enumerate(sessions):
            # 每场使用不同的录用者；另外两名候补排在目标学生的前后。
            _, holder = self.student(f"holder-{index}")
            _, ahead = self.student(f"ahead-{index}")
            _, behind = self.student(f"behind-{index}")
            for actor in (holder, ahead, client, behind):
                self.assertEqual(self.apply(actor, session).status_code, 302)

        mine = Registration.objects.filter(student=student)
        for session in sessions:
            record = mine.get(session=session)
            self.assertEqual((record.status, record.sequence), ("waitlisted", 3))
        others = Registration.objects.exclude(student=student).order_by("session_id", "sequence")
        fields = ("pk", "session_id", "student_id", "status", "sequence")
        before = list(others.values_list(*fields))
        originals = {r.session_id: r.pk for r in mine.all()}

        response = self.apply(client, vacancy)
        self.assertEqual(response.status_code, 302)
        self.assertContains(client.get(response.url), "录用 · 场内序号 1")
        self.assertEqual(mine.get(status="accepted").session_id, vacancy.pk)
        for session in sessions:
            record = mine.get(session=session)
            expected = "waitlisted" if session == touching else "revoked"
            self.assertEqual((record.pk, record.status, record.sequence), (originals[session.pk], expected, 3))
        self.assertEqual(list(others.values_list(*fields)), before)
        self.assertContains(self.apply(client, self.exam), "时间重叠", status_code=400)

    def test_cleanup_failure_rolls_back_acceptance_and_revocation(self):
        _, holder = self.student("holder")
        student, client = self.student("candidate")
        self.assertEqual(self.apply(holder, self.exam).status_code, 302)
        self.assertEqual(self.apply(client, self.exam).status_code, 302)
        vacancy = self.session("空缺")

        def fail_after_cleanup(execute, sql, params, many, context):
            result = execute(sql, params, many, context)
            if sql.startswith('UPDATE "registrations_registration"'):
                raise RuntimeError("候补撤销后注入异常")
            return result

        with connection.execute_wrapper(fail_after_cleanup), self.assertRaisesMessage(RuntimeError, "注入异常"):
            self.apply(client, vacancy)
        original = Registration.objects.get(student=student)
        self.assertEqual((original.session_id, original.status, original.sequence),
                         (self.exam.pk, "waitlisted", 2))


class ConcurrentRegistrationTests(RegistrationFixtures, TransactionTestCase):
    def setUp(self):
        super().setUp()
        self.applicants = [self.student("first"), self.student("second", level="doctoral")]

    def submit(self, client, form, before_lock):
        pids = []
        locked_tables = []

        def observe(execute, sql, params, many, context):
            if "FOR UPDATE" in sql and '"exams_examsession"' in sql:
                pids.append(context["connection"].connection.info.backend_pid)
                before_lock()
            result = execute(sql, params, many, context)
            if "FOR UPDATE" in sql:
                for model in (ExamSession, StudentProfile):
                    if connection.ops.quote_name(model._meta.db_table) in sql:
                        locked_tables.append(model._meta.db_table)
            return result

        try:
            with connection.execute_wrapper(observe):
                response = client.post(*form)
            self.assertEqual(len(pids), 1)
            self.assertEqual(locked_tables, [ExamSession._meta.db_table, StudentProfile._meta.db_table])
            return response, pids[0]
        finally:
            connections.close_all()

    def exercise(self, reverse_order):
        forms = [self.form(client, self.exam) for _, client in self.applicants]
        barrier = Barrier(2, timeout=15)
        paused, resume = Event(), Event()

        def first_lock():
            if reverse_order:
                paused.set()
                self.assertTrue(resume.wait(15))
            else:
                barrier.wait()

        def second_lock():
            if not reverse_order:
                barrier.wait()

        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(self.submit, self.applicants[0][1], forms[0], first_lock)
            try:
                if reverse_order:
                    self.assertTrue(paused.wait(15))
                second = pool.submit(self.submit, self.applicants[1][1], forms[1], second_lock)
                second_result = second.result(timeout=20)
            finally:
                resume.set()
            results = [first.result(timeout=20), second_result]

        self.assertNotEqual(results[0][1], results[1][1])
        records = list(Registration.objects.filter(session=self.exam).order_by("sequence"))
        self.assertEqual([(r.sequence, r.status) for r in records], [(1, "accepted"), (2, "waitlisted")])
        self.assertCountEqual([r.student_id for r in records], [p.pk for p, _ in self.applicants])
        if reverse_order:
            self.assertEqual(records[0].student_id, self.applicants[1][0].pk)
        for (profile, client), (response, _) in zip(self.applicants, results):
            self.assertEqual(response.status_code, 302)
            url = response.url
            record = next(r for r in records if r.student_id == profile.pk)
            self.assertEqual(url, reverse("registration_result", args=[record.pk]))
            self.assertContains(client.get(url), f"{record.get_status_display()} · 场内序号 {record.sequence}")

    def test_simultaneous_requests(self):
        self.exercise(False)

    def test_racing_waitlist_and_acceptance(self):
        student, first = self.applicants[0]
        _, holder = self.applicants[1]
        second = Client(enforce_csrf_checks=True)
        second.force_login(student.user)
        for waitlist_first in (True, False):
            offset = timedelta(days=int(waitlist_first))
            full = self.session("满额", date=self.exam.date + offset)
            vacant = self.session("空缺", date=full.date)
            self.assertEqual(self.apply(holder, full).status_code, 302)
            sessions = (full, vacant) if waitlist_first else (vacant, full)
            forms = (self.form(first, sessions[0]), self.form(second, sessions[1]))
            barrier = Barrier(2, timeout=15)
            release = Event()

            def delayed_lock():
                barrier.wait()
                self.assertTrue(release.wait(15))

            with ThreadPoolExecutor(max_workers=2) as pool:
                delayed = pool.submit(self.submit, second, forms[1], delayed_lock)
                try:
                    lead = pool.submit(self.submit, first, forms[0], barrier.wait).result(timeout=20)
                finally:
                    release.set()
                tail = delayed.result(timeout=20)
            self.assertNotEqual(lead[1], tail[1])
            self.assertEqual(lead[0].status_code, 302)
            self.assertEqual(tail[0].status_code, 302 if waitlist_first else 400)
            mine = Registration.objects.filter(student=student)
            self.assertEqual(mine.get(session=vacant).status, "accepted")
            self.assertEqual(list(mine.filter(session=full).values_list("status", flat=True)),
                             ["revoked"] if waitlist_first else [])

    def double_click(self, profile, client, status, sequence):
        form = self.form(client, self.exam)
        other_client = Client(enforce_csrf_checks=True)
        other_client.cookies = deepcopy(client.cookies)
        clients = [client, other_client]
        barrier = Barrier(2, timeout=15)
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(self.submit, actor, form, barrier.wait)
                       for actor in clients]
            results = [future.result(timeout=20) for future in futures]

        self.assertNotEqual(results[0][1], results[1][1])
        record = Registration.objects.get(session=self.exam, student=profile)
        self.assertEqual((record.status, record.sequence), (status, sequence))
        url = reverse("registration_result", args=[record.pk])
        for actor, (response, _) in zip(clients, results):
            self.assertRedirects(response, url, fetch_redirect_response=False)
            self.assertContains(actor.get(url), f"{record.get_status_display()} · 场内序号 {sequence}")
        return url

    def test_accepted_retries_return_original_seat(self):
        student, client = self.applicants[0]
        original = self.apply(client, self.exam)
        self.assertEqual(self.double_click(student, client, "accepted", 1), original.url)

    def test_waitlisted_retries_preserve_queue(self):
        seat, accepted = self.applicants[0]
        student, first = self.applicants[1]
        second_student, second = self.student("third")
        responses = [self.apply(actor, self.exam) for actor in (accepted, first, second)]
        for response in responses:
            self.assertEqual(response.status_code, 302)
        roster = Registration.objects.filter(session=self.exam).order_by("sequence")
        fields = ("pk", "student_id", "status", "sequence")
        before = list(roster.values_list(*fields))
        self.assertEqual([row[1:] for row in before], [
            (seat.pk, "accepted", 1), (student.pk, "waitlisted", 2), (second_student.pk, "waitlisted", 3),
        ])
        self.assertEqual(self.double_click(student, first, "waitlisted", 2), responses[1].url)
        self.assertEqual(list(roster.values_list(*fields)), before)

    def test_double_click_on_empty_session(self):
        student, client = self.applicants[0]
        self.double_click(student, client, "accepted", 1)

    def test_later_request_acquires_lock_first(self):
        self.exercise(True)

    def test_same_student_concurrently_applies_to_overlapping_sessions(self):
        student, client = self.applicants[0]
        other_client = Client(enforce_csrf_checks=True)
        other_client.force_login(student.user)
        other_exam = self.session("重叠空场")
        requests = [(client, self.form(client, self.exam)),
                    (other_client, self.form(other_client, other_exam))]
        barrier = Barrier(2, timeout=15)
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(self.submit, actor, form, barrier.wait) for actor, form in requests]
            results = [future.result(timeout=20) for future in futures]

        self.assertNotEqual(results[0][1], results[1][1])
        self.assertCountEqual([response.status_code for response, _ in results], [302, 400])
        winner = Registration.objects.get(student=student)
        self.assertEqual((winner.status, winner.sequence), ("accepted", 1))
        for exam, (response, _) in zip((self.exam, other_exam), results):
            if response.status_code == 302:
                self.assertEqual(winner.session_id, exam.pk)
            else:
                self.assertContains(response, "时间重叠", status_code=400)
