from concurrent.futures import ThreadPoolExecutor
from datetime import time, timedelta
from queue import Queue
from threading import Event
from time import monotonic, sleep
from unittest.mock import patch

from django.db import OperationalError, connection, connections, transaction
from django.test import TransactionTestCase
from django.urls import reverse
from psycopg.errors import DeadlockDetected

from . import services
from .models import Attendance, Registration
from .test_attendance import AttendanceFixtures
from .test_locked_vacancy import clock_at


class SecondAbsenceTests(AttendanceFixtures, TransactionTestCase):
    def setUp(self):
        super().setUp()
        self.student_profile = self.record.student
        self.absent = self.data | {"arrival": "absent", "departure": "none"}
        self.first = self.arrangement(-180)
        self.confirm(self.first, self.absent)
        self.check_count(1)
        self.assertEqual(Attendance.objects.get(pk=self.first.pk).credit.reason, "absent")

    def arrangement(self, days, **fields):
        exam = self.session(str(days), date=self.exam.date + timedelta(days=days), **fields)
        return self.add(exam, self.student_profile, 1, "accepted")

    def add(self, session, student, sequence, status):
        return Registration.objects.create(session=session, student=student, sequence=sequence, status=status)

    def confirm(self, record, data, now=None):
        url = reverse("admin:exams_examsession_attendance", args=[record.session_id, record.pk])
        with clock_at(now or self.end):
            self.assertEqual(self.publisher.post(url, data).status_code, 302)

    def check_count(self, expected):
        self.student_profile.refresh_from_db()
        self.assertEqual(self.student_profile.absence_count, expected)

    def test_queues_history_and_locked_obligations(self):
        normal = self.arrangement(-90)
        self.confirm(normal, self.data)
        self.check_count(1)
        credit = Attendance.objects.get(pk=normal.pk).credit
        self.assertEqual((credit.units, credit.reason), (0, "next"))
        open_seat = self.arrangement(3)
        empty = self.arrangement(4)
        exact = self.arrangement(1, start_time=time(10), end_time=time(11))
        inside = self.arrangement(1)
        cancelled = self.arrangement(8, cancelled_at=self.end)
        # Use a separate start time to keep the two retained obligations adjacent.
        exact.session.arrival_minutes = 0
        exact.session.save(update_fields=["arrival_minutes"])
        bad, _ = self.student("bad", absences=2)
        next_up, successor = self.student("successor")
        other, outsider = self.student("other")
        skipped = self.add(open_seat.session, bad, 2, "waitlisted")
        promoted = self.add(open_seat.session, next_up, 3, "waitlisted")
        conflict = self.session("conflict", date=open_seat.session.date)
        occupant = self.add(conflict, other, 1, "accepted")
        conflicting = self.add(conflict, next_up, 2, "waitlisted")
        queue = self.session("queue", date=self.exam.date + timedelta(days=5))
        holder = self.add(queue, bad, 1, "accepted")
        self.assertEqual(self.apply(self.owner, queue).status_code, 302)
        waiting = queue.registration_set.get(student=self.student_profile)
        tail = self.add(queue, other, 3, "waitlisted")
        locked_queue = self.session("locked queue", date=self.exam.date, start_time=time(15), end_time=time(16))
        locked_holder = self.add(locked_queue, other, 1, "accepted")
        locked_waiter = self.add(locked_queue, self.student_profile, 2, "waitlisted")
        for _ in range(2):
            self.confirm(self.record, self.absent)
            self.check_count(2)
            self.assertEqual(Attendance.objects.get(pk=self.record.pk).credit.reason, "absent")
            self.assertEqual(self.roster(open_seat.session), [
                self.row(open_seat, "restricted"), self.row(skipped, "waitlisted"), self.row(promoted, "accepted")])
            self.assertEqual(self.roster(conflict), [self.row(occupant, "accepted"), self.row(conflicting, "revoked")])
            self.assertEqual(self.roster(queue), [
                self.row(holder, "accepted"), self.row(waiting, "restricted"), self.row(tail, "waitlisted")])
            self.assertEqual(self.roster(locked_queue), [
                self.row(locked_holder, "accepted"), self.row(locked_waiter, "restricted")])
        self.assertContains(self.owner.get(reverse("registration_result", args=[waiting.pk])), "累计缺席两次")
        self.assertContains(successor.get(reverse("registration_result", args=[conflicting.pk])), "与录用场次冲突")
        self.assertEqual(self.roster(empty.session), [self.row(empty, "restricted")])
        self.assertContains(self.apply(self.owner, empty.session), "累计缺席已达两次", status_code=400)
        self.assertEqual(self.apply(outsider, empty.session).status_code, 302)
        self.assertEqual(empty.session.registration_set.get(sequence=2).status, "accepted")
        for r in (exact, inside, cancelled):
            self.assertEqual(self.roster(r.session), [self.row(r, "accepted")])
        self.confirm(exact, self.data, self.end + timedelta(days=2))
        self.assertEqual(Attendance.objects.get(pk=exact.pk).credit.units, 6)

    def test_failure_rolls_back_second_fact_and_handoffs(self):
        released = self.arrangement(3)
        queued, _ = self.student("queued")
        waiting = self.add(released.session, queued, 2, "waitlisted")
        later = self.arrangement(4)
        later_waiting = self.add(later.session, queued, 2, "waitlisted")
        completed = []
        release = services.release_seat

        def fail_second(original, *args, **kwargs):
            if completed:
                self.assertEqual(completed, [released.pk])
                self.assertEqual(self.roster(released.session), [
                    self.row(released, "restricted"), self.row(waiting, "accepted")])
                raise RuntimeError("injected")
            release(original, *args, **kwargs)
            completed.append(original.pk)

        with patch.object(services, "release_seat", fail_second):
            with self.assertRaisesRegex(RuntimeError, "injected"):
                self.confirm(self.record, self.absent)
        self.check_count(1)
        self.assertFalse(Attendance.objects.filter(pk=self.record.pk).exists())
        self.assertEqual(self.roster(released.session), [self.row(released, "accepted"), self.row(waiting, "waitlisted")])
        self.assertEqual(self.roster(later.session), [self.row(later, "accepted"), self.row(later_waiting, "waitlisted")])

    def test_retry_exhaustion_returns_service_unavailable(self):
        vacancy = self.session("vacancy", date=self.exam.date + timedelta(days=3))
        url, data = self.form(self.owner, vacancy)

        def deadlock(*args, **kwargs):
            raise OperationalError("deadlock") from DeadlockDetected()

        for actor, endpoint, payload, operation in [
            (self.publisher, self.url, self.absent, "restrict_future_registrations"),
            (self.owner, url, data, "ineligible_reason"),
        ]:
            with clock_at(self.end), patch.object(services, operation, side_effect=deadlock) as attempts:
                response = actor.post(endpoint, payload)
            self.assertContains(response, "请稍后重试", status_code=503)
            self.assertEqual(attempts.call_count, 3)
        self.check_count(1)
        self.assertFalse(Attendance.objects.filter(pk=self.record.pk).exists())
        self.assertFalse(vacancy.registration_set.exists())

    def test_boundary_is_decided_after_registration_locks(self):
        boundary = self.end + timedelta(hours=1)
        retained = self.arrangement(1, start_time=time(11), end_time=time(12))
        candidate, _ = self.student("candidate")
        waiting = self.add(retained.session, candidate, 2, "waitlisted")
        other = self.session("conflicting waitlist", date=retained.session.date,
                             start_time=time(11), end_time=time(12))
        occupant, _ = self.student("occupant")
        self.add(other, occupant, 1, "accepted")
        conflict = self.add(other, candidate, 2, "waitlisted")
        pids = Queue()
        crossed = Event()

        def confirm():
            def observe(execute, sql, params, many, context):
                if sql == "SELECT clock_timestamp()":
                    now = boundary if crossed.is_set() else boundary - timedelta(microseconds=1)
                    return execute("SELECT %s::timestamptz", [now], many, context)
                if sql.startswith('SELECT "registrations_registration"."id"') and "FOR UPDATE" in sql:
                    pids.put(connection.connection.info.backend_pid)
                return execute(sql, params, many, context)

            try:
                with connection.execute_wrapper(observe):
                    return self.publisher.post(self.url, self.absent)
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=1) as pool:
            with transaction.atomic():
                Registration.objects.select_for_update().get(pk=conflict.pk)
                blocker = connection.connection.info.backend_pid
                job = pool.submit(confirm)
                waiter = pids.get(timeout=10)
                self.assertNotEqual(waiter, blocker)
                with connection.cursor() as cursor:
                    deadline = monotonic() + 10
                    while True:
                        cursor.execute("SELECT pg_blocking_pids(%s)", [waiter])
                        if blocker in cursor.fetchone()[0]:
                            break
                        self.assertLess(monotonic(), deadline, "confirmation did not wait on conflicting waitlist")
                        sleep(0.01)
                crossed.set()
            self.assertEqual(job.result(timeout=15).status_code, 302)
        self.assertEqual(self.roster(retained.session), [self.row(retained, "accepted"), self.row(waiting, "waitlisted")])
        conflict.refresh_from_db()
        self.assertEqual(conflict.status, "waitlisted")

    def concurrent_confirmation(self, registration_first):
        vacancy = self.session("vacancy", date=self.exam.date + timedelta(days=3))
        url, data = self.form(self.owner, vacancy)
        submit_registration = (self.owner, url, data)
        submit_attendance = (self.publisher, self.url, self.absent)
        first, second = ((submit_registration, submit_attendance) if registration_first
                         else (submit_attendance, submit_registration))
        locked, competing = Event(), Event()

        def run(request, goes_first):
            client, endpoint, form = request
            pid = None

            def lock_student(execute, sql, params, many, context):
                nonlocal pid
                if pid is not None or "FOR UPDATE" not in sql or '"registrations_studentprofile"' not in sql:
                    return execute(sql, params, many, context)
                pid = connection.connection.info.backend_pid
                if goes_first:
                    result = execute(sql, params, many, context)
                    locked.set()
                    self.assertTrue(competing.wait(10))
                    return result
                competing.set()
                return execute(sql, params, many, context)

            try:
                with connection.execute_wrapper(lock_student), clock_at(self.end):
                    response = client.post(endpoint, form)
                return pid, response
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            a = pool.submit(run, first, True)
            self.assertTrue(locked.wait(10))
            b = pool.submit(run, second, False)
            pid_a, response_a = a.result(timeout=15)
            pid_b, response_b = b.result(timeout=15)
        self.assertNotEqual(pid_a, pid_b)
        self.assertEqual(response_a.status_code, 302)
        if registration_first:
            self.assertEqual(response_b.status_code, 302)
            record = vacancy.registration_set.get()
            self.assertEqual((record.student_id, record.sequence, record.status), (self.student_profile.pk, 1, "restricted"))
        else:
            self.assertContains(response_b, "累计缺席已达两次", status_code=400)
            self.assertFalse(vacancy.registration_set.exists())
        self.check_count(2)
        self.assertEqual(Attendance.objects.get(pk=self.record.pk).credit.reason, "absent")

    def test_confirmation_commits_first(self):
        self.concurrent_confirmation(False)

    def test_registration_commits_first(self):
        self.concurrent_confirmation(True)
