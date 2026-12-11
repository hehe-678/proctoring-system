from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError

from training.models import TrainingAttempt


class Command(BaseCommand):
    help = "Record one student's exam attempt using their username, semester and score."

    def add_arguments(self, parser):
        parser.add_argument("student")
        parser.add_argument("semester")
        parser.add_argument("score", type=int)

    def handle(self, *args, **options):
        User = get_user_model()
        try:
            student = User.objects.get_by_natural_key(options["student"])
        except User.DoesNotExist:
            raise CommandError("Unknown student username.") from None
        attempt = TrainingAttempt(student=student, semester=options["semester"].strip(), score=options["score"])
        try:
            attempt.full_clean()
        except ValidationError as exc:
            raise CommandError(str(exc)) from exc
        attempt.save()
