import json
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from io import StringIO
from queue import Queue
from threading import Event
from time import monotonic, sleep

from django.core.management import call_command, CommandError
from django.db import connection, connections, transaction
from django.test import TransactionTestCase

from .management.commands.reconcile_absences import apply_reviewed, inspect_rosters
from .models import Attendance, AttendanceCredit, Registration
from .test_attendance import AttendanceFixtures
from .test_locked_vacancy import clock_at


class ReconciliationTests(AttendanceFixtures, TransactionTestCase):
    def setUp(self):
        super().setUp()
        self.student_row = self.record.student
        for days, arrival, departure, reason in [
            (-5, "absent", "none", "absent"), (-4, "on_time", "finished", "next"), (-3, "late", "early", "both"),
        ]:
            exam = self.session(str(days), date=self.exam.date + timedelta(days=days))
            row = self.add(exam, self.student_row, 1, "accepted")
            facts = Attendance.objects.create(registration=row, arrival=arrival, departure=departure, advance_notice=False)
            AttendanceCredit.objects.create(attendance=facts, units=0, reason=reason)
        self.student_row.absence_count = 2
        self.student_row.save(update_fields=["absence_count"])
        self.database = connection.settings_dict["NAME"]

    def add(self, session, student, sequence, status):
        return Registration.objects.create(session=session, student=student, sequence=sequence, status=status)

    def test_read_only_counts_and_mismatch(self):
        other, _ = self.student("other", absences=2)
        opened = self.session("open", date=self.exam.date + timedelta(days=3))
        self.add(opened, self.student_row, 1, "accepted")
        self.add(opened, other, 2, "waitlisted")
        queue = self.session("queue", date=self.exam.date + timedelta(days=4))
        self.add(queue, self.student_row, 2, "waitlisted")
        locked = self.session("locked", date=self.exam.date + timedelta(days=1))
        self.add(locked, self.student_row, 1, "accepted")
        out = StringIO()
        with clock_at(self.end):
            call_command("reconcile_absences", expected_database=self.database, stdout=out)
        report = json.loads(out.getvalue())
        self.assertTrue(report["read_only"])
        self.assertEqual(report["database"], self.database)
        self.assertEqual([report[k] for k in ("affected_students", "release_accepted", "withdraw_waitlist", "keep_locked")],
                         [1, 1, 1, 1])
        self.assertEqual(report["students"][0]["actual_absences"], 2)
        self.assertEqual(report["mismatches"], [{"student_id": other.pk, "actual_absences": 0, "stored_count": 2}])
        self.assertFalse(Registration.objects.filter(status="restricted").exists())

    def test_approved_rows_idempotence_and_vacancy(self):
        bad, _ = self.student("ineligible", absences=2)
        good, _ = self.student("eligible")
        opened = self.session("open", date=self.exam.date + timedelta(days=3))
        original = self.add(opened, self.student_row, 1, "accepted")
        skipped = self.add(opened, bad, 2, "waitlisted")
        next_up = self.add(opened, good, 3, "waitlisted")
        empty = self.session("empty", date=self.exam.date + timedelta(days=4))
        only = self.add(empty, self.student_row, 1, "accepted")
        queue = self.session("queue", date=self.exam.date + timedelta(days=5))
        wait = self.add(queue, self.student_row, 2, "waitlisted")
        unapproved = self.session("outside list", date=self.exam.date + timedelta(days=6))
        untouched = self.add(unapproved, self.student_row, 1, "accepted")
        for _ in range(2):
            with clock_at(self.end):
                apply_reviewed(self.database, self.student_row.pk, [wait.pk], [original.pk, only.pk])
            self.assertEqual(self.roster(opened), [self.row(original, "restricted"), self.row(skipped, "waitlisted"),
                                                  self.row(next_up, "accepted")])
            self.assertEqual(self.roster(empty), [self.row(only, "restricted")])
            self.assertEqual(self.roster(queue), [self.row(wait, "restricted")])
            self.assertEqual(self.roster(unapproved), [self.row(untouched, "accepted")])

    def test_changed_facts_block_execution(self):
        with clock_at(self.end - timedelta(days=2)):
            self.assertEqual(inspect_rosters()["affected_students"], 1)
            Attendance.objects.filter(registration__student=self.student_row, arrival="late").update(
                arrival="on_time", departure="finished")
            with self.assertRaises(CommandError):
                apply_reviewed(self.database, self.student_row.pk, [], [self.record.pk])
        self.assertEqual(self.roster(self.exam), [self.row(self.record, "accepted")])

    def test_lock_wait_moves_approved_seat_into_locked_period(self):
        boundary = self.end - timedelta(hours=25)
        before = boundary - timedelta(microseconds=1)
        with clock_at(before):
            self.assertEqual(inspect_rosters()["release_accepted"], 1)
        pids = Queue()
        crossed = Event()

        def run():
            def observe(execute, sql, params, many, context):
                if "FOR UPDATE" in sql and '"exams_examsession"' in sql:
                    pids.put(connection.connection.info.backend_pid)
                if sql == "SELECT clock_timestamp()":
                    return execute("SELECT %s::timestamptz", [boundary if crossed.is_set() else before], many, context)
                return execute(sql, params, many, context)
            try:
                with connection.execute_wrapper(observe):
                    apply_reviewed(self.database, self.student_row.pk, [], [self.record.pk])
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=1) as pool:
            with transaction.atomic():
                Registration.objects.select_for_update().get(pk=self.record.pk)
                blocker = connection.connection.info.backend_pid
                job = pool.submit(run)
                waiter = pids.get(timeout=10)
                deadline = monotonic() + 10
                with connection.cursor() as cursor:
                    while True:
                        cursor.execute("SELECT pg_blocking_pids(%s)", [waiter])
                        if blocker in cursor.fetchone()[0]:
                            break
                        self.assertLess(monotonic(), deadline)
                        sleep(0.01)
                crossed.set()
            job.result(timeout=15)
        self.assertEqual(self.roster(self.exam), [self.row(self.record, "accepted")])
