from django.contrib import admin
from django.contrib.auth.views import LogoutView
from django.urls import include, path

from body.views import DeviceLoginView

admin.site.site_header = "BodyLog 管理"
admin.site.site_title = "BodyLog"
admin.site.index_title = "データ管理"

urlpatterns = [
    path("admin/", admin.site.urls),
    path("login/", DeviceLoginView.as_view(), name="login"),
    path("logout/", LogoutView.as_view(), name="logout"),
    path("", include("body.urls")),
]
