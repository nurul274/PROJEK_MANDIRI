import datetime, hashlib, math
from django.conf import settings
from django.db import transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from . import ai_engine, notify
from .models import Deteksi, Pembacaan, Sesi, Titik

URUT = {"ringan": 0, "sedang": 1, "parah": 2}


class PaketTidakValid(ValueError):
    pass


def hash_key(k: str) -> str:
    return hashlib.sha256(k.encode()).hexdigest()


def _validasi(p):
    try:
        acc, gyr = p["acc"], p["gyr"]
        assert isinstance(acc, list) and acc and all(len(s) == 3 for s in acc)
        assert isinstance(gyr, list) and all(len(s) == 3 for s in gyr)
        try:
            t0 = parse_datetime(str(p.get("t0", "")))
        except ValueError:
            t0 = None
        if t0 is None or t0.year < 2020:
            t0 = timezone.now()   # jam alat belum sinkron
        if timezone.is_naive(t0):
            t0 = timezone.make_aware(t0, datetime.timezone.utc)
        return t0, int(p.get("fs", 100))
    except (KeyError, TypeError, ValueError, AssertionError) as e:
        raise PaketTidakValid(f"Skema paket tidak valid: {e!r}")


def _jarak_m(a1, o1, a2, o2):
    r, f1, f2 = 6371000, math.radians(a1), math.radians(a2)
    h = math.sin((f2 - f1) / 2) ** 2 + math.cos(f1) * math.cos(f2) * math.sin(math.radians(o2 - o1) / 2) ** 2
    return 2 * r * math.asin(math.sqrt(h))


def _tetapkan_titik(d):
    d_lat = settings.CLUSTER_JARAK_M / 111_000 * 2
    d_lon = d_lat / max(math.cos(math.radians(d.lat)), 0.01)
    kandidat = Titik.objects.filter(jenis=d.kelas, lat__range=(d.lat - d_lat, d.lat + d_lat),
                                    lon__range=(d.lon - d_lon, d.lon + d_lon))
    dekat = [(t, _jarak_m(t.lat, t.lon, d.lat, d.lon)) for t in kandidat]
    dekat = [x for x in dekat if x[1] <= settings.CLUSTER_JARAK_M]
    if dekat:
        t = min(dekat, key=lambda x: x[1])[0]
        n, sebelumnya = t.jumlah_deteksi, t.keparahan
        t.lat, t.lon = (t.lat * n + d.lat) / (n + 1), (t.lon * n + d.lon) / (n + 1)
        t.jumlah_deteksi = n + 1
        t.puncak_az_g = max(t.puncak_az_g, d.puncak_az_g)
        if URUT[d.keparahan] > URUT[t.keparahan]:
            t.keparahan = d.keparahan
        t.save()
        baru_parah = t.keparahan == "parah" and sebelumnya != "parah"
    else:
        t = Titik.objects.create(lat=d.lat, lon=d.lon, jenis=d.kelas, keparahan=d.keparahan,
                                 puncak_az_g=d.puncak_az_g)
        baru_parah = t.keparahan == "parah"
    d.titik = t
    d.save(update_fields=["titik"])
    if baru_parah:
        notify.kirim_parah(t)


@transaction.atomic
def simpan_paket(perangkat, p, sumber="realtime"):
    """Dipakai bersama oleh subscriber MQTT dan endpoint /ingest/ (satu jalur, dua pintu)."""
    t0, fs = _validasi(p)
    gps = dict(p.get("gps") or {})
    if gps.get("valid") is False or (not gps.get("lat") and not gps.get("lon")):
        gps["lat"] = gps["lon"] = None
        if settings.TEST_LAT and settings.TEST_LON:   # hanya untuk uji dalam ruangan
            gps["lat"], gps["lon"] = float(settings.TEST_LAT), float(settings.TEST_LON)
    sesi, _ = Sesi.objects.get_or_create(perangkat=perangkat, tanggal=t0.date())
    pb = Pembacaan.objects.create(
        sesi=sesi, waktu_mulai=t0, fs_hz=fs, acc=p["acc"], gyr=p["gyr"], lat=gps.get("lat"),
        lon=gps.get("lon"), kecepatan_kmh=gps.get("spd_kmh"), sumber=sumber, trigger=p.get("trigger", ""))
    perangkat.terakhir_terlihat = timezone.now()
    perangkat.online = True
    if gps.get("lat") is not None:
        perangkat.last_lat, perangkat.last_lon = gps["lat"], gps["lon"]
    perangkat.save()

    hasil = ai_engine.classify(pb)            # <-- tim AI menyambung di sini
    if hasil:
        ker = ai_engine.keparahan(hasil["puncak_az_g"]) if hasil["kelas"] != "mulus" else ""
        d = Deteksi.objects.create(
            pembacaan=pb, waktu=t0, lat=pb.lat, lon=pb.lon, kelas=hasil["kelas"],
            keyakinan=hasil["keyakinan"], puncak_az_g=hasil["puncak_az_g"], keparahan=ker,
            model_versi=hasil["model_versi"])
        if hasil["kelas"] != "mulus" and d.lat is not None:
            _tetapkan_titik(d)
    return pb
