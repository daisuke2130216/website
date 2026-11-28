from django.urls import path

from . import views

app_name = "body"

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("import/", views.import_body, name="import"),
]
