from django.urls import path
from . import views as v

urlpatterns = [
    path("auth/login/", v.login),
    path("auth/register/", v.register),
    path("ingest/", v.ingest),
    path("titik/", v.titik_list),
    path("titik/<int:pk>/status/", v.titik_status),
    path("dashboard/", v.dashboard),
    path("riwayat/", v.riwayat),
    path("grafik/", v.grafik),
    path("sesi/<int:pk>/sinyal/", v.sinyal),
    path("ringkasan/", v.ringkasan),
    path("rekap/export/", v.rekap_export),
]
