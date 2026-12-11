from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase

from training.models import TrainingAttempt


class TrainingQualificationTests(TestCase):
    def test_retakes_and_later_semester(self):
        student = get_user_model().objects.create(username="student")
        for score in [89, 75, 89]:
            call_command("record_training_score", student.username, "autumn", score)
            self.assertFalse(TrainingAttempt.is_qualified(student))
        call_command("record_training_score", student.username, "autumn", 90)
        self.assertTrue(TrainingAttempt.is_qualified(student))
        call_command("record_training_score", student.username, "spring", 89)
        self.assertTrue(TrainingAttempt.is_qualified(student))
        self.assertEqual(
            list(TrainingAttempt.objects.order_by("pk").values_list("semester", "score")),
            [("autumn", 89), ("autumn", 75), ("autumn", 89), ("autumn", 90), ("spring", 89)],
        )

    def test_first_pass_is_specific_to_student(self):
        student = get_user_model().objects.create(username="first")
        other = get_user_model().objects.create(username="other")
        call_command("record_training_score", student.username, "autumn", 91)
        self.assertTrue(TrainingAttempt.is_qualified(student))
        self.assertFalse(TrainingAttempt.is_qualified(other))
