from django.contrib import admin
from django.contrib.auth.views import LoginView, LogoutView
from django.urls import path

from registrations import views

urlpatterns = [
    path("admin/", admin.site.urls),
    path("student/login/", LoginView.as_view(template_name="registrations/login.html"), name="login"),
    path("student/logout/", LogoutView.as_view(next_page="login"), name="logout"),
    path("student/", views.catalog, name="session_catalog"),
    path("student/sessions/<int:pk>/", views.session_detail, name="session_detail"),
    path("student/sessions/<int:pk>/apply/", views.apply, name="registration_apply"),
    path("student/registrations/", views.results, name="registration_results"),
    path("student/registrations/<int:pk>/", views.results, name="registration_result"),
    path("student/sessions/<int:session_id>/registrations/<int:pk>/withdraw/", views.withdraw_seat, name="registration_withdraw"),
]
