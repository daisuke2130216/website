from django.contrib import admin
from django.urls import include, path

admin.site.site_header = "ServiceDesk Insight 管理"
admin.site.site_title = "ServiceDesk Insight"
admin.site.index_title = "データ管理"

urlpatterns = [
    path("admin/", admin.site.urls),
    path("", include("helpdesk.urls")),
]
