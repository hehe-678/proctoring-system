from decimal import Decimal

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
        RESTRICTED = "restricted", "报名已撤销（累计缺席两次）"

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


class Attendance(models.Model):
    class Arrival(models.TextChoices):
        ON_TIME = "on_time", "开考时已到"
        LATE = "late", "开考后到场"
        ABSENT = "absent", "全程未到"

    class Departure(models.TextChoices):
        FINISHED = "finished", "完成全场"
        EARLY = "early", "早退"
        NONE = "none", "未到场"

    registration = models.OneToOneField(Registration, on_delete=models.PROTECT, primary_key=True)
    arrival = models.CharField(max_length=8, choices=Arrival.choices)
    departure = models.CharField(max_length=8, choices=Departure.choices)
    advance_notice = models.BooleanField()

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=(models.Q(arrival="absent", departure="none") |
                           models.Q(arrival__in=["on_time", "late"], departure__in=["finished", "early"])),
                name="attendance_consistent_facts",
            )
        ]


class AttendanceCredit(models.Model):
    class Reason(models.TextChoices):
        FULL = "full", "正常履约（全额）"
        LATE = "late", "迟到（半额）"
        EARLY = "early", "早退（半额）"
        ABSENT = "absent", "全程未到（缺席）"
        BOTH = "both", "迟到且早退（缺席）"
        NEXT = "next", "首次缺席后下一场计零"

    attendance = models.OneToOneField(Attendance, on_delete=models.CASCADE, primary_key=True, related_name="credit")
    units = models.PositiveIntegerField()
    reason = models.CharField(max_length=8, choices=Reason.choices)

    @property
    def hours(self):
        return Decimal(self.units) / 4
