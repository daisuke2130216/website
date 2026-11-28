from django.urls import path

from . import views

app_name = "helpdesk"

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("tickets/", views.ticket_list, name="ticket_list"),
    path("tickets/export.csv", views.ticket_export, name="ticket_export"),
    path("tickets/<str:number>/", views.ticket_detail, name="ticket_detail"),
    path("api/summary/", views.api_summary, name="api_summary"),
]
