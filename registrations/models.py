from django.conf import settings
from django.db import models


class StudentProfile(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    level = models.CharField(max_length=8, choices=[("masters", "硕士"), ("doctoral", "博士")])
    absence_count = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=models.Q(level__in=["masters", "doctoral"]), name="student_valid_level")
        ]


class Registration(models.Model):
    class Status(models.TextChoices):
        ACCEPTED = "accepted", "录用"
        WAITLISTED = "waitlisted", "候补"
        ENDED = "ended", "候补结束（名单已锁定）"
        WITHDRAWN = "withdrawn", "已退出"
        REVOKED = "revoked", "候补已撤销（与录用场次冲突）"

    session = models.ForeignKey("exams.ExamSession", on_delete=models.PROTECT)
    student = models.ForeignKey(StudentProfile, on_delete=models.PROTECT)
    sequence = models.PositiveIntegerField()
    status = models.CharField(max_length=12, choices=Status.choices)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["session", "sequence"], name="registration_session_sequence"),
            models.UniqueConstraint(fields=["session"], condition=models.Q(status="accepted"), name="registration_one_accepted"),
            models.UniqueConstraint(fields=["session", "student"], condition=models.Q(status__in=["accepted", "waitlisted"]), name="registration_one_active"),
        ]
