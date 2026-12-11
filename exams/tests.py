from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.db import IntegrityError, connection, transaction
from django.test import TestCase
from django.urls import reverse
from django.utils import formats
from django.utils.html import escape

from .models import ExamSession



class PublishingTests(TestCase):
    def setUp(self):
        users = get_user_model().objects
        self.teacher = users.create_user("teacher", password="teacher-a-test", is_staff=True)
        self.other = users.create_user("other", password="teacher-b-test", is_staff=True)
        perms = Permission.objects.filter(content_type__app_label="exams", codename__in=["add_examsession", "view_examsession"])
        for teacher in (self.teacher, self.other):
            teacher.user_permissions.add(*perms)
        self.student = users.create_user("student")
        self.login_teacher(self.teacher, "teacher-a-test")
        self.add_url = reverse("admin:exams_examsession_add")
        self.list_url = reverse("admin:exams_examsession_changelist")
        self.data = dict(name="Calculus", date="2027-01-11", start_time="10:00", end_time="12:00",
                         location="Room 9", arrival_minutes=15, level="doctoral", hours="0.5")

    def login_teacher(self, teacher, password):
        self.assertFalse(teacher.is_superuser)
        response = self.client.post(reverse("admin:login"), {
            "username": teacher.username, "password": password, "next": reverse("admin:index"),
        })
        self.assertRedirects(response, reverse("admin:index"))

    def test_publish_and_read(self):
        self.assertNotIn("publisher", self.client.get(self.add_url).context["adminform"].form.fields)
        response = self.client.post(self.add_url, self.data | {"hours": "0.25"})
        self.assertIn("hours", response.context["adminform"].form.errors)
        self.assertFalse(ExamSession.objects.exists())
        for name, level, hours, units in [("Calculus", "doctoral", "0.5", 2), ("Algebra", "both", "1.5", 6)]:
            data = self.data | dict(name=name, level=level, hours=hours, publisher=self.other.pk, student_places=9)
            self.assertEqual(self.client.post(self.add_url, data).status_code, 302)
            obj = ExamSession.objects.get(name=name)
            self.assertEqual((obj.publisher, obj.student_places, obj.standard_units), (self.teacher, 1, units))
            self.assertEqual((str(obj.date), obj.start_time.isoformat(timespec="minutes"), obj.end_time.isoformat(timespec="minutes"),
                              obj.location, obj.arrival_minutes, obj.level), ("2027-01-11", "10:00", "12:00", "Room 9", 15, level))
            self.assertContains(self.client.get(self.list_url), name)
            url = reverse("admin:exams_examsession_change", args=[obj.pk])
            detail = self.client.get(url)
            for expected in (formats.date_format(obj.date), formats.time_format(obj.start_time),
                             formats.time_format(obj.end_time), "15", "1"):
                self.assertContains(detail, f'<div class="readonly">{escape(expected)}</div>', html=True)
            self.assertEqual(set(detail.context["adminform"].readonly_fields), {
                "name", "date", "start_time", "end_time", "location", "arrival_minutes",
                "level", "publisher", "standard_hours", "student_places",
            })
            for value in [name, hours, obj.location, obj.get_level_display(), self.teacher.username]:
                self.assertContains(detail, value)
            self.assertEqual(self.client.post(url, data).status_code, 403)

    def test_scope_and_database_constraint(self):
        self.client.post(self.add_url, self.data)
        obj = ExamSession.objects.get()
        self.assertEqual(connection.vendor, "postgresql")
        for invalid_units in (0, 3):
            with self.subTest(units=invalid_units), self.assertRaises(IntegrityError), transaction.atomic():
                ExamSession.objects.filter(pk=obj.pk).update(standard_units=invalid_units)
        obj.refresh_from_db()
        self.assertEqual(obj.standard_units, 2)
        self.client.logout()
        self.login_teacher(self.other, "teacher-b-test")
        self.assertNotContains(self.client.get(self.list_url), obj.name)
        url = reverse("admin:exams_examsession_change", args=[obj.pk])
        denied = self.client.get(url, follow=True)
        self.assertTrue(denied.redirect_chain)
        self.assertNotContains(denied, obj.name)
        self.assertNotContains(denied, obj.location)
        self.client.force_login(self.student)
        self.assertEqual(self.client.post(self.add_url, self.data).status_code, 302)
        self.assertEqual(ExamSession.objects.count(), 1)

