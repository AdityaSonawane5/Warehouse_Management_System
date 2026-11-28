"""Root URL configuration."""
from django.contrib import admin
from django.urls import include, path

from warehouse.views import HealthCheckView

urlpatterns = [
    path("admin/", admin.site.urls),
    path("health/", HealthCheckView.as_view(), name="health-check"),
    path("api/", include("warehouse.urls")),
]
