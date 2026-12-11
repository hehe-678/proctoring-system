from django.conf import settings
from django.db import models


class TrainingAttempt(models.Model):
    student = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    semester = models.CharField(max_length=100)
    score = models.PositiveSmallIntegerField()

    class Meta:
        constraints = [
            models.CheckConstraint(condition=models.Q(score__lte=100), name="training_score_max")
        ]

    @classmethod
    def is_qualified(cls, student):
        return cls.objects.filter(student=student, score__gte=90).exists()
