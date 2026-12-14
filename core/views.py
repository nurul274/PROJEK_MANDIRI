import csv
from django.conf import settings
from django.contrib.auth import authenticate, get_user_model
from django.db.models import Count, Max
from django.http import HttpResponse
from rest_framework.authtoken.models import Token
from rest_framework.decorators import api_view, authentication_classes, permission_classes, throttle_classes
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import AnonRateThrottle

from .ingest import PaketTidakValid, hash_key, simpan_paket
from .models import Deteksi, Perangkat, Pembacaan, RiwayatPenanganan, STATUS, Titik


def peran(u):
    return "admin" if u.is_superuser else (u.groups.values_list("name", flat=True).first() or "petugas")


def izinkan(request, *roles):
    if peran(request.user) not in roles:
        raise PermissionDenied("Peran tidak berwenang")


def titik_dict(t):
    return {"id": t.id, "lat": t.lat, "lon": t.lon, "jenis": t.jenis, "keparahan": t.keparahan,
            "jumlah_deteksi": t.jumlah_deteksi, "puncak_az_g": round(t.puncak_az_g, 2),
            "status": t.status, "diperbarui": t.diperbarui.isoformat()}


POLINELA = (-5.358532, 105.230266)


def _bbox_rajabasa(qs, lat_field, lon_field):
    # Area filter around Polinela and Rajabasa; raw GPS remains the source of truth.
    lat, lon = POLINELA
    return qs.filter(**{
        f"{lat_field}__range": (lat - 0.045, lat + 0.045),
        f"{lon_field}__range": (lon - 0.045, lon + 0.045),
    })


def _filter_deteksi(request):
    qs = Deteksi.objects.select_related("pembacaan", "pembacaan__sesi", "titik").all()
    if request.GET.get("dari"):
        qs = qs.filter(waktu__date__gte=request.GET["dari"])
    if request.GET.get("sampai"):
        qs = qs.filter(waktu__date__lte=request.GET["sampai"])
    if request.GET.get("jenis"):
        qs = qs.filter(kelas=request.GET["jenis"])
    if request.GET.get("keparahan"):
        qs = qs.filter(keparahan=request.GET["keparahan"])
    if request.GET.get("status"):
        qs = qs.filter(titik__status=request.GET["status"])
    if request.GET.get("wilayah") == "rajabasa":
        qs = _bbox_rajabasa(qs, "lat", "lon")
    return qs


def _filter_titik(request):
    qs = Titik.objects.filter(jumlah_deteksi__gte=settings.MIN_DETEKSI)
    if request.GET.get("dari"):
        qs = qs.filter(diperbarui__date__gte=request.GET["dari"])
    if request.GET.get("sampai"):
        qs = qs.filter(diperbarui__date__lte=request.GET["sampai"])
    for key in ("keparahan", "status", "jenis"):
        if request.GET.get(key):
            qs = qs.filter(**{key: request.GET[key]})
    if request.GET.get("wilayah") == "rajabasa":
        qs = _bbox_rajabasa(qs, "lat", "lon")
    return qs.order_by("-diperbarui")


def _deteksi_dict(d):
    return {
        "id": d.id, "waktu": d.waktu.isoformat(), "lat": d.lat, "lon": d.lon,
        "jenis": d.kelas, "keparahan": d.keparahan, "keyakinan": round(d.keyakinan, 3),
        "puncak_az_g": round(d.puncak_az_g, 2), "status": d.titik.status if d.titik else "",
        "titik_id": d.titik_id, "perangkat": d.pembacaan.sesi.perangkat.kode,
        "sesi_id": d.pembacaan.sesi_id, "model_versi": d.model_versi,
    }


def _ruas_data(detections):
    by_session = {}
    for d in detections.order_by("pembacaan__sesi_id", "waktu")[:10000]:
        if d.lat is None or d.lon is None:
            continue
        by_session.setdefault(d.pembacaan.sesi_id, []).append(d)
    segments = []
    for rows in by_session.values():
        for a, b in zip(rows, rows[1:]):
            if (b.waktu - a.waktu).total_seconds() > 10:
                continue
            # Do not draw a line across GPS jumps or missing stretches.
            if abs(a.lat - b.lat) > 0.004 or abs(a.lon - b.lon) > 0.004:
                continue
            worst = max((a, b), key=lambda d: ({"mulus": 0, "bergelombang": 1, "lubang": 2}.get(d.kelas, 0),
                                                {"ringan": 1, "sedang": 2, "parah": 3}.get(d.keparahan, 0)))
            segments.append({"coordinates": [[a.lat, a.lon], [b.lat, b.lon]],
                             "jenis": worst.kelas, "keparahan": worst.keparahan or "ringan"})
    return segments[-3000:]


# ---------- UC-01 Login ----------
@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
@throttle_classes([AnonRateThrottle])
def login(request):
    u = authenticate(username=request.data.get("email", ""), password=request.data.get("password", ""))
    if not u:  # pesan generik, tidak membocorkan bagian yang salah
        return Response({"detail": "Email atau kata sandi salah"}, status=401)
    token, _ = Token.objects.get_or_create(user=u)
    return Response({"token": token.key, "peran": peran(u), "nama": u.get_full_name() or u.username})


@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
@throttle_classes([AnonRateThrottle])
def register(request):
    """Create a self-service read-only account; never grant staff privileges."""
    from django.contrib.auth.models import Group
    from django.db import IntegrityError, transaction
    from django.core.validators import validate_email
    from django.core.exceptions import ValidationError

    email = str(request.data.get("email", "")).strip().lower()
    name = " ".join(str(request.data.get("nama", "")).split())
    password = str(request.data.get("password", ""))
    confirm = str(request.data.get("konfirmasi_password", ""))
    if not name or len(name) > 150:
        return Response({"detail": "Nama wajib diisi (maksimal 150 karakter)."}, status=400)
    try:
        validate_email(email)
    except ValidationError:
        return Response({"detail": "Format email tidak valid."}, status=400)
    if len(email) > 150:
        return Response({"detail": "Email terlalu panjang."}, status=400)
    if len(password) < 8:
        return Response({"detail": "Kata sandi minimal 8 karakter."}, status=400)
    if password != confirm:
        return Response({"detail": "Konfirmasi kata sandi tidak sama."}, status=400)
    User = get_user_model()
    if User.objects.filter(username__iexact=email).exists():
        return Response({"detail": "Email sudah terdaftar. Silakan masuk."}, status=409)

    first_name, _, last_name = name.partition(" ")
    try:
        with transaction.atomic():
            user = User.objects.create_user(username=email, email=email, password=password,
                                            first_name=first_name, last_name=last_name)
            viewer, _ = Group.objects.get_or_create(name="pengamat")
            user.groups.add(viewer)
            token, _ = Token.objects.get_or_create(user=user)
    except IntegrityError:
        return Response({"detail": "Email sudah terdaftar. Silakan masuk."}, status=409)
    return Response({"token": token.key, "peran": "pengamat", "nama": user.get_full_name() or email}, status=201)


# ---------- UC-02 Ingest cadangan (sinkronisasi ulang MicroSD) ----------
@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def ingest(request):
    """Header: X-API-Key. Body: satu paket JSON atau list paket (batch dari SD)."""
    paket = request.data if isinstance(request.data, list) else [request.data]
    key, diterima, ditolak = request.headers.get("X-API-Key", ""), 0, []
    for i, p in enumerate(paket):
        kode = p.get("device", "") if isinstance(p, dict) else ""
        perangkat = Perangkat.objects.filter(kode=kode, api_key_hash=hash_key(key)).first()
        if not perangkat:
            return Response({"detail": "Perangkat atau kunci API tidak valid"}, status=401)
        try:
            simpan_paket(perangkat, p, sumber="sd_sync")
            diterima += 1
        except PaketTidakValid as e:
            ditolak.append({"index": i, "alasan": str(e)})
    return Response({"diterima": diterima, "ditolak": ditolak}, status=201 if diterima else 400)


# ---------- UC-04 Peta ----------
@api_view(["GET"])
def titik_list(request):
    return Response([titik_dict(t) for t in _filter_titik(request)[:2000]])


@api_view(["GET"])
def dashboard(request):
    detections = _filter_deteksi(request)
    points = _filter_titik(request)
    dist = dict(detections.values_list("kelas").annotate(n=Count("id")))
    signal_reading = Pembacaan.objects.select_related("sesi").order_by("-waktu_mulai").first()
    signal = None
    if signal_reading:
        az = [float(sample[2]) for sample in signal_reading.acc if len(sample) >= 3]
        if az:
            center = sum(az) / len(az)
            signal = {"waktu": signal_reading.waktu_mulai.isoformat(), "fs": signal_reading.fs_hz,
                      "az": [round(value - center, 4) for value in az[-200:]],
                      "ambang_g": 2.0, "lat": signal_reading.lat, "lon": signal_reading.lon}
    last_event = detections.aggregate(last=Max("waktu"))["last"]
    node = [{"kode": p.kode, "online": p.online, "terakhir_terlihat": p.terakhir_terlihat.isoformat() if p.terakhir_terlihat else None,
             "baterai": p.baterai, "lat": p.last_lat, "lon": p.last_lon} for p in Perangkat.objects.all()]
    return Response({
        "total_deteksi": detections.count(),
        "lubang_parah": points.filter(jenis="lubang", keparahan="parah").count(),
        "bergelombang": detections.filter(kelas="bergelombang").count(),
        "total_titik": points.count(),
        "terakhir": last_event.isoformat() if last_event else None,
        "distribusi": {k: dist.get(k, 0) for k in ("mulus", "bergelombang", "lubang")},
        "titik": [titik_dict(t) for t in points[:2000]],
        "ruas": _ruas_data(detections),
        "riwayat": [_deteksi_dict(d) for d in detections.order_by("-waktu")[:30]],
        "terparah": [titik_dict(t) for t in points.filter(jenis="lubang").order_by("-puncak_az_g")[:5]],
        "sinyal": signal,
        "node": node,
        "pusat_peta": {"lat": -5.358532, "lon": 105.230266, "nama": "Politeknik Negeri Lampung, Rajabasa"},
    })


@api_view(["GET"])
def riwayat(request):
    detections = _filter_deteksi(request).order_by("-waktu")[:1000]
    return Response([_deteksi_dict(d) for d in detections])


@api_view(["GET"])
def grafik(request):
    detections = _filter_deteksi(request)
    by_day = list(detections.values("waktu__date", "kelas").annotate(jumlah=Count("id")).order_by("waktu__date"))
    return Response({"distribusi": dict(detections.values_list("kelas").annotate(n=Count("id"))), "harian": by_day})


# ---------- UC-06 Status penanganan ----------
@api_view(["PATCH"])
def titik_status(request, pk):
    izinkan(request, "petugas", "pengelola", "admin")
    status = request.data.get("status")
    if status not in dict(STATUS):
        return Response({"detail": "Status tidak valid"}, status=400)
    try:
        t = Titik.objects.get(pk=pk)
    except Titik.DoesNotExist:
        return Response({"detail": "Titik tidak ditemukan"}, status=404)
    t.status = status
    t.save()
    RiwayatPenanganan.objects.create(titik=t, pengguna=request.user, status_baru=status,
                                     catatan=str(request.data.get("catatan", ""))[:200])
    return Response(titik_dict(t))


@api_view(["GET"])
def sinyal(request, pk):
    izinkan(request, "pengelola", "admin")
    qs = Pembacaan.objects.filter(sesi_id=pk).order_by("-waktu_mulai")[:50]
    return Response([{"t": p.waktu_mulai.isoformat(), "fs": p.fs_hz, "acc": p.acc, "gyr": p.gyr} for p in qs])


@api_view(["GET"])
def ringkasan(request):
    from django.conf import settings
    titik = Titik.objects.filter(jumlah_deteksi__gte=settings.MIN_DETEKSI)
    dist = dict(Deteksi.objects.values_list("kelas").annotate(n=Count("id")))
    return Response({
        "total_deteksi": Deteksi.objects.count(),
        "total_titik": titik.count(),
        "lubang_parah": titik.filter(keparahan="parah").count(),
        "distribusi": {k: dist.get(k, 0) for k in ("mulus", "polisi_tidur", "lubang", "bergelombang")},
        "node": [{"kode": p.kode, "online": p.online, "terakhir_terlihat": p.terakhir_terlihat,
                  "baterai": p.baterai, "lat": p.last_lat, "lon": p.last_lon} for p in Perangkat.objects.all()],
    })


@api_view(["GET"])
def rekap_export(request):
    izinkan(request, "pengelola", "admin")
    resp = HttpResponse(content_type="text/csv")
    resp["Content-Disposition"] = 'attachment; filename="rekap_titik.csv"'
    w = csv.writer(resp)
    w.writerow(["id", "waktu", "lat", "lon", "jenis", "keparahan", "keyakinan", "puncak_az_g", "status", "perangkat", "model_versi"])
    for d in _filter_deteksi(request).order_by("-waktu")[:10000]:
        item = _deteksi_dict(d)
        w.writerow([item["id"], item["waktu"], item["lat"], item["lon"], item["jenis"], item["keparahan"],
                    item["keyakinan"], item["puncak_az_g"], item["status"], item["perangkat"], item["model_versi"]])
    return resp
