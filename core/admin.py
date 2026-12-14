from django.contrib import admin
from . import models
for m in (models.Perangkat, models.Titik, models.Deteksi, models.Sesi, models.Notifikasi):
    admin.site.register(m)
