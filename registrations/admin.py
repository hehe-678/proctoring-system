from django.contrib import admin

from .models import StudentProfile


@admin.register(StudentProfile)
class StudentProfileAdmin(admin.ModelAdmin):
    list_display = ("user", "level", "absence_count")
    search_fields = ("user__username",)

    def get_readonly_fields(self, request, obj=None):
        return ("user",) if obj is not None else ()
