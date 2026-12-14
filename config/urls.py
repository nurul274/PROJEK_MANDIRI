from django.conf import settings
from django.contrib import admin
from django.urls import include, path, re_path
from django.views.static import serve

FE = {"document_root": settings.FRONTEND_DIR}
urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/v1/", include("core.urls")),
    path("", serve, {"path": "index.html", **FE}),   # PWA dilayani dari root
    re_path(r"^(?P<path>.+)$", serve, FE),           # sw.js, manifest, app.js, icons
]
