from django.urls import path

from . import views

app_name = "body"

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("record/", views.record, name="record"),
    path("record/<str:day>/", views.record, name="record_day"),
    path("record/<str:day>/delete/<str:kind>/", views.delete_daily, name="delete_daily"),
    path("exercise/<int:pk>/delete/", views.delete_exercise, name="delete_exercise"),
]
