from decimal import Decimal

from django import forms
from django.contrib import admin
from .models import ExamSession


class PublishForm(forms.ModelForm):
    hours = forms.DecimalField(label="标准学时", min_value=Decimal("0.5"), max_value=Decimal("536870911.5"), max_digits=24)

    class Meta:
        model = ExamSession
        fields = ("name", "date", "start_time", "end_time", "location", "arrival_minutes", "level", "hours")

    def clean_hours(self):
        hours = self.cleaned_data["hours"]
        if hours % Decimal("0.5"):
            raise forms.ValidationError("标准学时须为 0.5 的整数倍。")
        self.instance.standard_units = int(hours * 4)
        return hours


@admin.register(ExamSession)
class ExamSessionAdmin(admin.ModelAdmin):
    form = PublishForm
    list_display = ("name", "date", "level", "standard_hours", "student_places")

    def get_fields(self, request, obj=None):
        if obj is None:
            return PublishForm.Meta.fields
        return (*PublishForm.Meta.fields[:-1], "publisher", "standard_hours", "student_places")

    def get_readonly_fields(self, request, obj=None):
        return self.get_fields(request, obj) if obj else ()

    def get_queryset(self, request):
        return super().get_queryset(request).filter(publisher=request.user)

    def save_model(self, request, obj, form, change):
        obj.publisher = request.user
        super().save_model(request, obj, form, change)

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
