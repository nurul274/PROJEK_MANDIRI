from django.conf import settings
from django.db import models

JENIS = [("mulus", "Jalan mulus"), ("polisi_tidur", "Polisi tidur"),
         ("lubang", "Lubang"), ("bergelombang", "Jalan bergelombang")]
KEPARAHAN = [("ringan", "Ringan"), ("sedang", "Sedang"), ("parah", "Parah")]
STATUS = [("belum", "Belum ditangani"), ("proses", "Dalam proses"), ("selesai", "Selesai")]


class Perangkat(models.Model):
    kode = models.CharField(max_length=50, unique=True)
    kendaraan_uji = models.CharField(max_length=50, blank=True)
    api_key_hash = models.CharField(max_length=128)
    terakhir_terlihat = models.DateTimeField(null=True, blank=True)
    online = models.BooleanField(default=False)
    last_lat = models.FloatField(null=True, blank=True)
    last_lon = models.FloatField(null=True, blank=True)
    baterai = models.FloatField(null=True, blank=True)

    def __str__(self): return self.kode


class Sesi(models.Model):
    perangkat = models.ForeignKey(Perangkat, on_delete=models.CASCADE)
    tanggal = models.DateField()
    jenis = models.CharField(max_length=12, default="operasional")  # latih / operasional

    class Meta: unique_together = ("perangkat", "tanggal")


class Pembacaan(models.Model):
    """Satu paket sensor dari node (jendela ~1-2 detik @100 Hz)."""
    sesi = models.ForeignKey(Sesi, on_delete=models.CASCADE)
    waktu_mulai = models.DateTimeField(db_index=True)
    fs_hz = models.IntegerField(default=100)
    acc = models.JSONField()          # [[ax,ay,az], ...] satuan g
    gyr = models.JSONField()          # [[gx,gy,gz], ...] satuan deg/s
    lat = models.FloatField(null=True, blank=True)
    lon = models.FloatField(null=True, blank=True)
    kecepatan_kmh = models.FloatField(null=True, blank=True)
    sumber = models.CharField(max_length=10, default="realtime")  # realtime / sd_sync
    trigger = models.CharField(max_length=20, blank=True)         # az / tombol


class Titik(models.Model):
    lat = models.FloatField()
    lon = models.FloatField()
    jenis = models.CharField(max_length=14, choices=JENIS)
    keparahan = models.CharField(max_length=8, choices=KEPARAHAN, default="ringan")
    jumlah_deteksi = models.IntegerField(default=1)
    puncak_az_g = models.FloatField(default=0)
    status = models.CharField(max_length=8, choices=STATUS, default="belum")
    diperbarui = models.DateTimeField(auto_now=True)


class Deteksi(models.Model):
    pembacaan = models.ForeignKey(Pembacaan, on_delete=models.CASCADE)
    titik = models.ForeignKey(Titik, null=True, blank=True, on_delete=models.SET_NULL)
    waktu = models.DateTimeField()
    lat = models.FloatField(null=True, blank=True)
    lon = models.FloatField(null=True, blank=True)
    kelas = models.CharField(max_length=14, choices=JENIS)
    keyakinan = models.FloatField(default=0)
    puncak_az_g = models.FloatField(default=0)
    keparahan = models.CharField(max_length=8, choices=KEPARAHAN, blank=True)
    model_versi = models.CharField(max_length=40, blank=True)


class RiwayatPenanganan(models.Model):
    titik = models.ForeignKey(Titik, on_delete=models.CASCADE)
    pengguna = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    status_baru = models.CharField(max_length=8, choices=STATUS)
    catatan = models.CharField(max_length=200, blank=True)
    waktu = models.DateTimeField(auto_now_add=True)


class Notifikasi(models.Model):
    titik = models.ForeignKey(Titik, on_delete=models.CASCADE)
    kanal = models.CharField(max_length=20, default="telegram")
    tujuan = models.CharField(max_length=80, blank=True)
    status_kirim = models.CharField(max_length=12)
    waktu = models.DateTimeField(auto_now_add=True)
