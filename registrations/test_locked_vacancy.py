from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, time, timedelta, timezone as datetime_timezone
from queue import Queue
from threading import Barrier
from time import monotonic, sleep
from unittest.mock import patch

from django.db import connection, connections, transaction
from django.test import TransactionTestCase
from django.urls import reverse
from django.utils import timezone

from exams.models import ExamSession
from . import services
from .models import Registration
from .test_handoff import HandoffFixtures


@contextmanager
def clock_at(instant):
    def replace(execute, sql, params, many, context):
        if sql == "SELECT clock_timestamp()":
            return execute("SELECT %s::timestamptz", [instant], many, context)
        if "STATEMENT_TIMESTAMP()" in sql:
            sql = sql.replace("STATEMENT_TIMESTAMP()", "%s::timestamptz", 1)
            params = (instant, *params)
        return execute(sql, params, many, context)

    with connection.execute_wrapper(replace):
        yield


class BlockedPostFixture:
    def blocked_post(self, actor, url, data, locked_row, boundary):
        pids = Queue()
        actual_clock = services.database_now
        decisions = []

        def submit():
            def observe(execute, sql, params, many, context):
                if "FOR UPDATE" in sql and ExamSession._meta.db_table in sql:
                    pids.put(connection.connection.info.backend_pid)
                return execute(sql, params, many, context)

            def read_clock():
                instant = actual_clock()
                decisions.append(instant)
                return instant

            try:
                with connection.execute_wrapper(observe), patch.object(services, "database_now", read_clock):
                    return actor.post(url, data)
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=1) as pool:
            with transaction.atomic():
                type(locked_row).objects.select_for_update().get(pk=locked_row.pk)
                blocker = connection.connection.info.backend_pid
                job = pool.submit(submit)
                waiter = pids.get(timeout=10)
                self.assertNotEqual(waiter, blocker)
                with connection.cursor() as cursor:
                    deadline = monotonic() + 10
                    while monotonic() < deadline:
                        cursor.execute("SELECT pg_blocking_pids(%s), clock_timestamp()", [waiter])
                        blockers, instant = cursor.fetchone()
                        if blocker in blockers:
                            break
                        sleep(0.01)
                    self.assertIn(blocker, blockers)
                    self.assertLess(instant, boundary)
                    self.assertEqual(decisions, [])
                    cursor.execute("SELECT pg_sleep(GREATEST(0, EXTRACT(EPOCH FROM (%s - clock_timestamp()))))", [boundary])
            response = job.result(timeout=15)
        self.assertTrue(decisions)
        self.assertGreaterEqual(decisions[0], boundary)
        return response


class LockedVacancyTests(BlockedPostFixture, HandoffFixtures, TransactionTestCase):
    def payload(self, client, **extra):
        return {"csrfmiddlewaretoken": client.cookies["csrftoken"].value, **extra}

    def test_boundary_matrix(self):
        student, client = self.student("applicant")
        holder, owner = self.student("holder")
        waiting, queued = self.student("queued")
        publisher = self.teacher_client(self.teacher)
        for boundary in ("lock", "start"):
            for offset in (-1, 0, 1):
                for full in (False, True):
                    with self.subTest(boundary=boundary, offset=offset, full=full):
                        exam = self.session("边界")
                        start = timezone.make_aware(services.start_at(exam))
                        instant = start - timedelta(days=int(boundary == "lock")) + timedelta(microseconds=offset)
                        is_open = boundary == "lock" and offset < 0
                        started = boundary == "start" and offset >= 0
                        if full:
                            accepted = Registration.objects.create(session=exam, student=holder, sequence=1, status="accepted")
                            reserve = Registration.objects.create(session=exam, student=waiting, sequence=2, status="waitlisted")
                        initial = self.roster(exam)
                        apply = reverse("registration_apply", args=[exam.pk])
                        with clock_at(instant):
                            detail = client.get(reverse("session_detail", args=[exam.pk]))
                            catalog = client.get(reverse("session_catalog"))
                            label = ("已开考" if started else
                                     ("可候补" if full else "有空缺，可报名") if is_open else
                                     "名单已锁定，场次已满" if full else "录用后无法变动")
                            self.assertContains(detail, label)
                            article = next(article for article in catalog.content.decode().split("<article>")[1:]
                                           if f'href="{reverse("session_detail", args=[exam.pk])}"' in article)
                            self.assertIn(label, article.split("</article>")[0])
                            closed = started or (full and not is_open)
                            self.assertEqual(f'action="{apply}"' in detail.content.decode(), not closed)
                            if full:
                                result = queued.post(apply, self.payload(queued))
                                self.assertRedirects(result, reverse("registration_result", args=[reserve.pk]))
                                self.assertContains(queued.get(result.url), ("候补" if is_open else "候补结束（名单已锁定）") + " · 场内序号 2")
                                admin = publisher.get(reverse("admin:exams_examsession_change", args=[exam.pk]))
                                self.assertContains(admin, "当前录用者")
                                self.assertEqual("移出该录用者" in admin.content.decode(), is_open)
                                result = owner.get(reverse("registration_result", args=[accepted.pk]))
                                self.assertEqual("退出本场录用" in result.content.decode(), is_open)
                                if not is_open:
                                    for actor, endpoint in [(owner, "registration_withdraw"),
                                                            (publisher, "admin:exams_examsession_remove")]:
                                        url = reverse(endpoint, args=[exam.pk, accepted.pk])
                                        self.assertContains(actor.post(url, self.payload(actor)), "名单已锁定", status_code=400)
                                        self.assertEqual(self.roster(exam), initial)
                            response = client.post(apply, self.payload(client))
                            if closed:
                                self.assertEqual(response.status_code, 400)
                                self.assertEqual(self.roster(exam), initial)
                            else:
                                if not is_open:
                                    self.assertContains(response, "确认报名")
                                    self.assertEqual(self.roster(exam), initial)
                                    response = client.post(apply, self.payload(client, confirmation=response.context["confirmation"]))
                                self.assertEqual(response.status_code, 302)
                                record = Registration.objects.get(student=student, session=exam)
                                self.assertEqual(self.roster(exam), initial + [
                                    (record.pk, student.pk, len(initial) + 1, "waitlisted" if full else "accepted")
                                ])
                        Registration.objects.filter(session=exam).delete()
                        exam.delete()

    def test_stale_form_competing_confirmations_and_rechecks(self):
        first, client = self.student("first")
        second, other = self.student("second")
        exam = self.exam
        start = timezone.make_aware(services.start_at(exam))
        url, old = self.form(client, exam)
        another = self.session("另一场")
        with clock_at(start - timedelta(hours=24)):
            warning = client.post(url, old)
            self.assertContains(warning, "录用后无法变动")
            token = warning.context["confirmation"]
            foreign = other.post(url, self.payload(other, confirmation=token))
            self.assertContains(foreign, "确认报名")
            second_token = foreign.context["confirmation"]
            different = client.post(reverse("registration_apply", args=[another.pk]), self.payload(client, confirmation=token))
            self.assertContains(different, "确认报名")
            self.assertFalse(Registration.objects.exists())
            first.absence_count = 2
            first.save()
            denied = client.post(url, old | {"confirmation": token})
            self.assertContains(denied, "累计缺席", status_code=400)
            self.assertNotContains(denied, 'name="confirmation"', status_code=400)
            self.assertNotContains(denied, f'action="{url}"', status_code=400)
            first.absence_count = 0
            first.save()
            conflict = Registration.objects.create(session=another, student=first, sequence=1, status="accepted")
            self.assertContains(client.post(url, old | {"confirmation": token}), "时间重叠", status_code=400)
            conflict.status = "withdrawn"
            conflict.save()
            history = Registration.objects.create(session=another, student=first, sequence=2, status="waitlisted")
            self.assertEqual(client.post(url, old | {"confirmation": token}).status_code, 302)
            history.refresh_from_db()
            self.assertEqual((history.status, history.sequence), ("waitlisted", 2))
            self.assertContains(other.post(url, self.payload(other, confirmation=second_token)), "场次已满", status_code=400)
            self.assertEqual(list(Registration.objects.filter(session=exam).values_list("student_id", "status")), [(first.pk, "accepted")])

    def test_former_waitlisted_student_claims_vacancy(self):
        holder, _ = self.enroll("holder")
        old, client = self.enroll("former-waiter")
        old.student.absence_count = 2
        old.student.save()
        services.withdraw(self.exam.pk, holder.pk, self.teacher, as_publisher=True)
        old.student.absence_count = 0
        old.student.save()
        start = timezone.make_aware(services.start_at(self.exam))
        with clock_at(start - timedelta(hours=24)):
            url = reverse("registration_apply", args=[self.exam.pk])
            history = reverse("registration_result", args=[old.pk])
            self.assertRedirects(client.post(url, self.payload(client)), history)
            page = client.get(reverse("session_detail", args=[self.exam.pk]))
            response = client.post(url, self.payload(client, confirmation=page.context["confirmation"]))
            self.assertEqual(response.status_code, 302)
            self.assertContains(client.get(history), "候补结束（名单已锁定） · 场内序号 2")
            self.assertContains(client.get(response.url), "录用 · 场内序号 3")
            self.assertRedirects(client.post(url, self.payload(client)), response.url)

    def test_old_waiter_confirmation_after_closure_and_mixed_results(self):
        profile, client = self.student("old-waiter")
        _, competitor = self.student("competitor")
        old = Registration.objects.create(session=self.exam, student=profile, sequence=2, status="waitlisted")
        future = self.session("仍在候补", date=self.exam.date + timedelta(days=2))
        Registration.objects.create(session=future, student=profile, sequence=3, status="waitlisted")
        start = timezone.make_aware(services.start_at(self.exam))
        url = reverse("registration_apply", args=[self.exam.pk])
        detail = reverse("session_detail", args=[self.exam.pk])
        with clock_at(start - timedelta(hours=24)):
            token = client.get(detail).context["confirmation"]
            response = competitor.post(url, self.payload(competitor, confirmation=competitor.get(detail).context["confirmation"]))
            self.assertEqual(response.status_code, 302)
            before = self.roster(self.exam)
            denied = client.post(url, self.payload(client, confirmation=token))
            self.assertContains(denied, "场次已满", status_code=400)
            self.assertEqual(self.roster(self.exam), before)
            self.assertRedirects(client.post(url, self.payload(client)), reverse("registration_result", args=[old.pk]))
            listing = client.get(reverse("registration_results"))
            self.assertContains(listing, "第一场 · 候补结束（名单已锁定） · 场内序号 2")
            self.assertContains(listing, "仍在候补 · 候补 · 场内序号 3")
        with clock_at(start):
            denied = client.post(url, self.payload(client, confirmation=token))
            self.assertContains(denied, "已开考", status_code=400)
            self.assertEqual(self.roster(self.exam), before)

    def test_simultaneous_locked_confirmations(self):
        barrier = Barrier(2, timeout=15)
        start = timezone.make_aware(services.start_at(self.exam))
        instant = start - timedelta(hours=1)
        url = reverse("registration_apply", args=[self.exam.pk])
        detail = reverse("session_detail", args=[self.exam.pk])

        def submit(profile, client, token):
            pids = []

            def synchronize(execute, sql, params, many, context):
                if "FOR UPDATE" in sql and ExamSession._meta.db_table in sql:
                    pids.append(connection.connection.info.backend_pid)
                    barrier.wait()
                return execute(sql, params, many, context)
            try:
                with clock_at(instant), connection.execute_wrapper(synchronize):
                    response = client.post(url, self.payload(client, confirmation=token))
                    self.assertEqual(len(pids), 1)
                    return pids[0], response, profile.pk
            finally:
                connections.close_all()

        actors = [self.student(name) for name in ("first", "second")]
        with clock_at(instant):
            tokens = [actor.get(detail).context["confirmation"] for _, actor in actors]
        with ThreadPoolExecutor(max_workers=2) as pool:
            jobs = [pool.submit(submit, profile, actor, token) for (profile, actor), token in zip(actors, tokens)]
            outcomes = [job.result(timeout=20) for job in jobs]
        self.assertNotEqual(outcomes[0][0], outcomes[1][0])
        self.assertCountEqual([response.status_code for _, response, _ in outcomes], [302, 400])
        for _, response, student_id in outcomes:
            if response.status_code == 302:
                self.assertEqual([row[1:] for row in self.roster(self.exam)], [(student_id, 1, "accepted")])
            else:
                self.assertContains(response, "场次已满", status_code=400)
                self.assertNotContains(response, 'name="confirmation"', status_code=400)

    def test_handoff_waits_for_registration_before_clock(self):
        holder, owner = self.enroll("holder")
        successor, _ = self.enroll("successor")
        url, data = self.withdrawal(owner, holder)
        boundary = services.database_now() + timedelta(seconds=5)
        start = timezone.localtime(boundary + timedelta(days=1))
        ExamSession.objects.filter(pk=self.exam.pk).update(
            date=start.date(), start_time=start.time(), end_time=start.time().max)
        before = self.roster(self.exam)
        response = self.blocked_post(owner, url, data, successor, boundary)
        self.assertContains(response, "名单已锁定", status_code=400)
        self.assertEqual(self.roster(self.exam), before)

    def test_repeated_confirmation_returns_original_acceptance(self):
        student, client = self.student("confirmed")
        _, other = self.student("other")
        detail = reverse("session_detail", args=[self.exam.pk])
        url = reverse("registration_apply", args=[self.exam.pk])
        start = timezone.make_aware(services.start_at(self.exam))
        with clock_at(start - timedelta(hours=1)):
            data = self.payload(client, confirmation=client.get(detail).context["confirmation"])
            first = client.post(url, data)
            row = Registration.objects.get(session=self.exam, student=student)
            result = reverse("registration_result", args=[row.pk])
            self.assertRedirects(first, result)
            self.assertRedirects(client.post(url, data), result)
            self.assertContains(client.get(result), "录用 · 场内序号 1")
            self.assertContains(other.post(url, self.payload(other)), "场次已满", status_code=400)
            self.assertEqual(self.roster(self.exam), [(row.pk, student.pk, 1, "accepted")])

    def test_confirmation_waits_for_former_waitlist_before_clock(self):
        profile, client = self.student("former-waiter")
        old = Registration.objects.create(session=self.exam, student=profile, sequence=2, status="waitlisted")
        detail = reverse("session_detail", args=[self.exam.pk])
        url = reverse("registration_apply", args=[self.exam.pk])
        with clock_at(timezone.make_aware(services.start_at(self.exam)) - timedelta(hours=1)):
            data = self.payload(client, confirmation=client.get(detail).context["confirmation"])
        boundary = services.database_now() + timedelta(seconds=5)
        start = timezone.localtime(boundary)
        ExamSession.objects.filter(pk=self.exam.pk).update(
            date=start.date(), start_time=start.time(), end_time=start.time().max)
        before = self.roster(self.exam)
        response = self.blocked_post(client, url, data, old, boundary)
        self.assertContains(response, "已开考", status_code=400)
        self.assertEqual(self.roster(self.exam), before)

    def test_lock_boundary_across_dst(self):
        with self.settings(TIME_ZONE="America/Chicago"):
            for month, day, start_utc_hour in [(3, 14, 17), (11, 7, 18)]:
                start = datetime(2027, month, day, start_utc_hour, tzinfo=datetime_timezone.utc)
                self.exam.date = start.date()
                self.exam.start_time = time(12)
                boundary = start - timedelta(hours=24)
                for offset, expected in [(-1, "open"), (0, "locked"), (1, "locked")]:
                    self.assertEqual(services.phase(self.exam, boundary + timedelta(microseconds=offset)), expected)

    def test_real_lock_waits(self):
        applicant, applicant_client = self.student("applicant")
        holder, owner = self.enroll("holder")
        self.enroll("successor")
        publisher = self.teacher_client(self.teacher)
        vacancy = self.session("开考")
        for command in ("stale", "register", "withdraw", "remove"):
            with self.subTest(command=command):
                exam = vacancy if command in ("stale", "register") else self.exam
                def schedule_boundary(seconds):
                    boundary = services.database_now() + timedelta(seconds=seconds)
                    start = timezone.localtime(boundary + timedelta(days=int(command != "register")))
                    ExamSession.objects.filter(pk=exam.pk).update(
                        date=start.date(), start_time=start.time(), end_time=start.time().max)
                    return boundary

                schedule_boundary(60)
                if command in ("stale", "register"):
                    actor, student = applicant_client, applicant
                    url = reverse("registration_apply", args=[exam.pk])
                    page = actor.get(reverse("session_detail", args=[exam.pk]))
                    data = self.payload(actor)
                    if command == "register":
                        self.assertContains(page, "确认报名")
                        data["confirmation"] = page.context["confirmation"]
                    else:
                        self.assertNotContains(page, "确认报名")
                else:
                    student = holder.student
                    actor = owner if command == "withdraw" else publisher
                    name = "registration_withdraw" if command == "withdraw" else "admin:exams_examsession_remove"
                    url = reverse(name, args=[exam.pk, holder.pk])
                    data = self.payload(actor)
                initial = self.roster(exam)
                boundary = schedule_boundary(5)
                response = self.blocked_post(actor, url, data, student, boundary)
                if command == "stale":
                    self.assertContains(response, "确认报名")
                else:
                    self.assertContains(response, "已开考" if command == "register" else "名单已锁定", status_code=400)
                self.assertEqual(self.roster(exam), initial)
