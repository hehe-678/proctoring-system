from decimal import Decimal

from django.conf import settings
from django.db import models
from django.db.models.functions import Mod
from django.db.models.lookups import Exact


class ExamSession(models.Model):
    publisher = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, editable=False)
    name = models.CharField(max_length=200)
    cancelled_at = models.DateTimeField(null=True, editable=False)
    date = models.DateField()
    start_time = models.TimeField()
    end_time = models.TimeField()
    location = models.CharField(max_length=200)
    arrival_minutes = models.PositiveIntegerField()
    level = models.CharField(max_length=8, choices=[("doctoral", "仅博士"), ("both", "硕博均可")])
    standard_units = models.PositiveIntegerField(editable=False)
    student_places = models.PositiveSmallIntegerField(default=1, editable=False)

    @property
    def standard_hours(self):
        return Decimal(self.standard_units) / 4

    def __str__(self):
        return self.name

    class Meta:
        constraints = [
            models.CheckConstraint(condition=models.Q(standard_units__gte=2), name="exam_min_units"),
            models.CheckConstraint(condition=Exact(Mod("standard_units", 2), 0), name="exam_even_units"),
            models.CheckConstraint(condition=models.Q(student_places=1), name="exam_one_place"),
            models.CheckConstraint(condition=models.Q(end_time__gt=models.F("start_time")), name="exam_time_order"),
        ]
