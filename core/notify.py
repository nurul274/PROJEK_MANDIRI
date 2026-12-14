import json, urllib.request
from django.conf import settings
from .models import Notifikasi


def kirim_parah(titik):
    pesan = (f"⚠️ {titik.get_jenis_display()} PARAH terdeteksi\n"
             f"Lokasi: https://maps.google.com/?q={titik.lat},{titik.lon}")
    status = "dilewati"
    if settings.TELEGRAM_TOKEN and settings.TELEGRAM_CHAT_ID:
        try:
            req = urllib.request.Request(
                f"https://api.telegram.org/bot{settings.TELEGRAM_TOKEN}/sendMessage",
                data=json.dumps({"chat_id": settings.TELEGRAM_CHAT_ID, "text": pesan}).encode(),
                headers={"Content-Type": "application/json"})
            urllib.request.urlopen(req, timeout=8)
            status = "terkirim"
        except Exception:
            status = "gagal"
    Notifikasi.objects.create(titik=titik, tujuan=settings.TELEGRAM_CHAT_ID, status_kirim=status)
