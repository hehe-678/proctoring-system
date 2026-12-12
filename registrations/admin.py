from django.contrib import admin

from .models import StudentProfile


@admin.register(StudentProfile)
class StudentProfileAdmin(admin.ModelAdmin):
    list_display = ("user", "level", "absence_count")
    search_fields = ("user__username",)

    def get_readonly_fields(self, request, obj=None):
        return ("user", "absence_count") if obj is not None else ()

    def save_model(self, request, obj, form, change):
        if change:
            obj.save(update_fields=["level"])
        else:
            super().save_model(request, obj, form, change)
