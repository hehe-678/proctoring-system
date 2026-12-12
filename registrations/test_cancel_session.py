from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from queue import Queue
from time import monotonic, sleep

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.db import connection, connections, transaction
from django.test import TransactionTestCase
from django.urls import reverse
from django.utils import timezone

from exams.models import ExamSession
from . import services
from .models import Registration
from .test_handoff import HandoffFixtures
from .test_locked_vacancy import BlockedPostFixture, clock_at


class CancelSessionTests(BlockedPostFixture, HandoffFixtures, TransactionTestCase):
    def setUp(self):
        super().setUp()
        self.publisher = self.teacher_client(self.teacher)
        self.detail = reverse("admin:exams_examsession_change", args=[self.exam.pk])
        self.cancel = reverse("admin:exams_examsession_cancel", args=[self.exam.pk])
        self.assertContains(self.publisher.get(self.detail), f'action="{self.cancel}"')
        self.data = self.csrf(self.publisher)

    def csrf(self, client):
        return {"csrfmiddlewaretoken": client.cookies["csrftoken"].value}

    def test_start_boundary_and_owner(self):
        self.enroll("holder")
        self.enroll("queue")
        foreign = self.teacher_client(get_user_model().objects.create_user("other-teacher"))
        foreign.get(reverse("login"))
        initial = self.roster(self.exam)
        start = timezone.make_aware(services.start_at(self.exam))
        self.assertEqual(self.publisher.get(self.cancel).status_code, 405)
        self.assertEqual(self.publisher.post(self.cancel).status_code, 403)
        self.assertEqual(foreign.post(self.cancel, self.csrf(foreign)).status_code, 404)
        self.exam.refresh_from_db()
        self.assertIsNone(self.exam.cancelled_at)
        self.assertEqual(self.roster(self.exam), initial)
        for offset in (0, 1, -1):
            instant = start + timedelta(microseconds=offset)
            with clock_at(instant):
                response = self.publisher.post(self.cancel, self.data)
            self.exam.refresh_from_db()
            self.assertEqual(response.status_code, 302 if offset < 0 else 400)
            self.assertEqual(self.exam.cancelled_at, instant if offset < 0 else None)
            self.assertEqual(self.roster(self.exam), initial)
        self.assertContains(self.publisher.post(self.cancel, self.data), "已取消", status_code=400)
        self.exam.refresh_from_db()
        self.assertEqual(self.exam.cancelled_at, start - timedelta(microseconds=1))
        self.assertEqual(self.roster(self.exam), initial)

    def test_lock_wait_across_start(self):
        self.enroll("holder")
        waiter, _ = self.enroll("queue")
        initial = self.roster(self.exam)
        for row in (self.exam, waiter):
            with self.subTest(lock=row._meta.label):
                boundary = services.database_now() + timedelta(seconds=12)
                start = timezone.localtime(boundary)
                ExamSession.objects.filter(pk=self.exam.pk).update(
                    date=start.date(), start_time=start.time(), end_time=start.time().max)
                response = self.blocked_post(self.publisher, self.cancel, self.data, row, boundary)
                self.assertContains(response, "已开考", status_code=400)
                self.exam.refresh_from_db()
                self.assertIsNone(self.exam.cancelled_at)
                self.assertEqual(self.roster(self.exam), initial)

    def test_other_acceptance_waiting_on_cancellation_preserves_history(self):
        self.enroll("original-holder")
        waiter, actor = self.enroll("original-waiter")
        other = self.session("重叠空场")
        form = self.form(actor, other)
        initial = self.roster(self.exam)
        workers = Queue()

        def submit():
            def observe(execute, sql, params, many, context):
                if "FOR UPDATE" in sql and Registration._meta.db_table in sql:
                    workers.put(connection.connection.info.backend_pid)
                return execute(sql, params, many, context)
            try:
                with connection.execute_wrapper(observe):
                    return actor.post(*form)
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=1) as pool:
            with transaction.atomic():
                self.assertEqual(self.publisher.post(self.cancel, self.data).status_code, 302)
                blocker = connection.connection.info.backend_pid
                job = pool.submit(submit)
                worker = workers.get(timeout=10)
                with connection.cursor() as cursor:
                    deadline = monotonic() + 10
                    while monotonic() < deadline:
                        cursor.execute("SELECT pg_blocking_pids(%s)", [worker])
                        if blocker in cursor.fetchone()[0]:
                            break
                        sleep(0.01)
                    else:
                        self.fail("未观察到跨场录用等待取消事务")
            self.assertEqual(job.result(timeout=15).status_code, 302)
        self.assertEqual(Registration.objects.get(session=other, status="accepted").student_id, waiter.student_id)
        self.assertEqual(self.roster(self.exam), initial)

    def test_stale_forms_release_and_private_history(self):
        holder, owner = self.enroll("original-holder")
        waiter, queued = self.enroll("original-waiter")
        _, outsider = self.student("outsider")
        foreign = self.teacher_client(get_user_model().objects.create_user("other-teacher"))
        initial = self.roster(self.exam)
        other = self.session("重叠场")
        self.assertContains(self.apply(owner, other), "时间重叠", status_code=400)
        removal = reverse("admin:exams_examsession_remove", args=[self.exam.pk, holder.pk])
        self.assertContains(self.publisher.get(self.detail), f'action="{removal}"')
        forms = [(owner, *self.withdrawal(owner, holder)), (self.publisher, removal, self.data)]
        for actor in (owner, queued, outsider):
            forms.append((actor, *self.form(actor, self.exam)))
        self.assertRedirects(self.publisher.post(self.cancel, self.data), self.detail)
        for actor, url, data in forms:
            self.assertContains(actor.post(url, data), "已取消", status_code=400)
        self.assertEqual(self.apply(owner, other).status_code, 302)
        self.assertEqual(Registration.objects.get(session=other).student_id, holder.student_id)
        self.assertEqual(self.roster(self.exam), initial)
        teacher_page = self.publisher.get(self.detail)
        for record, actor in ((holder, owner), (waiter, queued)):
            result = reverse("registration_result", args=[record.pk])
            label = f"{record.get_status_display()} · 场内序号 {record.sequence}"
            self.assertContains(teacher_page, f"{record.student.user} · {label}")
            page = actor.get(result)
            self.assertContains(page, f"已取消 · {label}")
            self.assertNotContains(page, reverse("registration_withdraw", args=[self.exam.pk, record.pk]))
            self.assertEqual(outsider.get(result).status_code, 404)
            self.assertNotContains(foreign.get(self.detail, follow=True), str(record.student.user))
            record.student.refresh_from_db()
            self.assertEqual(record.student.absence_count, 0)
        catalog = outsider.get(reverse("session_catalog"))
        self.assertNotContains(catalog, reverse("session_detail", args=[self.exam.pk]))
        self.assertNotContains(catalog, "original-")
        page = outsider.get(reverse("session_detail", args=[self.exam.pk]))
        self.assertContains(page, "已取消")
        self.assertNotContains(page, "original-")
        self.assertNotContains(page, f'action="{reverse("registration_apply", args=[self.exam.pk])}"')

    def test_stale_locked_vacancy_confirmation(self):
        _, actor = self.student("applicant")
        start = timezone.make_aware(services.start_at(self.exam))
        with clock_at(start - timedelta(hours=1)):
            page = actor.get(reverse("session_detail", args=[self.exam.pk]))
            self.assertContains(page, "确认报名")
            data = self.csrf(actor) | {"confirmation": page.context["confirmation"]}
            self.assertEqual(self.publisher.post(self.cancel, self.data).status_code, 302)
            response = actor.post(reverse("registration_apply", args=[self.exam.pk]), data)
            self.assertContains(response, "已取消", status_code=400)
            self.assertEqual(self.roster(self.exam), [])

    def test_publish_and_rerank_preserving_cancelled_waitlist(self):
        self.enroll("holder")
        old, actor = self.enroll("waiter")
        initial = self.roster(self.exam)
        self.assertEqual(self.publisher.post(self.cancel, self.data).status_code, 302)
        self.teacher.user_permissions.add(Permission.objects.get(codename="add_examsession"))
        add = reverse("admin:exams_examsession_add")
        self.assertEqual(self.publisher.get(add).status_code, 200)
        date = self.exam.date + timedelta(days=1)
        response = self.publisher.post(add, self.data | dict(
            name="改期新场", date=date.isoformat(), start_time="09:00", end_time="10:00",
            location="新考场", arrival_minutes=15, level="both", hours="1.5"))
        self.assertEqual(response.status_code, 302)
        new = ExamSession.objects.get(date=date, publisher=self.teacher)
        self.assertNotEqual(new.pk, self.exam.pk)
        self.assertEqual(self.apply(actor, new).status_code, 302)
        self.assertEqual(self.roster(new)[0][1:], (old.student_id, 1, "accepted"))
        # 新录用也不能清理已取消的重叠场次候补。
        self.assertEqual(self.apply(actor, self.session("同日场")).status_code, 302)
        self.assertEqual(self.roster(self.exam), initial)
        history = actor.get(reverse("registration_results"))
        self.assertNotContains(history, "第一场")
        self.assertContains(history, "改期新场 · 录用 · 场内序号 1")
        history = actor.get(reverse("registration_results"), {"include_cancelled": "1"})
        self.assertContains(history, "第一场 · 已取消 · 候补 · 场内序号 2")
        self.assertContains(history, "改期新场 · 录用 · 场内序号 1")

    def competing_cancellation(self, handoff):
        for cancel_first in (False, True):
            with self.subTest(cancel_first=cancel_first):
                exam = self.session(f"竞争场-{cancel_first}")
                cancel_url = reverse("admin:exams_examsession_cancel", args=[exam.pk])
                cancel_post = (self.publisher, cancel_url, self.data)
                if handoff:
                    holder, owner = self.enroll(f"holder-{cancel_first}", exam)
                    successor, candidate = self.enroll(f"next-{cancel_first}", exam)
                    operation = (owner, *self.withdrawal(owner, holder))
                else:
                    profile, candidate = self.student(f"applicant-{cancel_first}")
                    operation = (candidate, *self.form(candidate, exam))
                first, second = (cancel_post, operation) if cancel_first else (operation, cancel_post)
                waiting = Queue()

                def second_post():
                    def observe(execute, sql, params, many, context):
                        if "FOR UPDATE" in sql and ExamSession._meta.db_table in sql:
                            waiting.put(connection.connection.info.backend_pid)
                        return execute(sql, params, many, context)
                    try:
                        with connection.execute_wrapper(observe):
                            return second[0].post(*second[1:])
                    finally:
                        connections.close_all()

                with ThreadPoolExecutor(max_workers=1) as pool:
                    with transaction.atomic():
                        self.assertEqual(first[0].post(*first[1:]).status_code, 302)
                        after_first = self.roster(exam)
                        blocker = connection.connection.info.backend_pid
                        job = pool.submit(second_post)
                        waiter = waiting.get(timeout=10)
                        with connection.cursor() as cursor:
                            deadline = monotonic() + 10
                            while monotonic() < deadline:
                                cursor.execute("SELECT pg_blocking_pids(%s)", [waiter])
                                if blocker in cursor.fetchone()[0]:
                                    break
                                sleep(0.01)
                            else:
                                self.fail("未观察到第二个请求等待首个事务")
                    response = job.result(timeout=15)
                if cancel_first:
                    self.assertContains(response, "已取消", status_code=400)
                else:
                    self.assertEqual(response.status_code, 302)
                exam.refresh_from_db()
                self.assertIsNotNone(exam.cancelled_at)
                self.assertEqual(self.roster(exam), after_first)
                if handoff:
                    statuses = ("accepted", "waitlisted") if cancel_first else ("withdrawn", "accepted")
                    self.assertEqual(after_first, [self.row(holder, statuses[0]), self.row(successor, statuses[1])])
                    released = owner if cancel_first else candidate
                else:
                    self.assertEqual([r[1:] for r in after_first], [] if cancel_first else [(profile.pk, 1, "accepted")])
                    released = candidate
                other = self.session(f"重叠空场-{cancel_first}")
                self.assertEqual(self.apply(released, other).status_code, 302)
                self.assertEqual(Registration.objects.get(session=other).status, "accepted")

    def test_registration_and_cancel_commit_orders(self):
        self.competing_cancellation(handoff=False)

    def test_promotion_and_cancel_commit_orders(self):
        self.competing_cancellation(handoff=True)
