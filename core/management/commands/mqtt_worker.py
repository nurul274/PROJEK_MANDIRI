"""Subscriber MQTT: roadmon/<device>/{telemetry,event,status}  (SRS 4.5.3)."""
import json, logging
import paho.mqtt.client as mqtt
from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import close_old_connections
from django.utils import timezone
from core.ingest import PaketTidakValid, simpan_paket
from core.models import Perangkat

log = logging.getLogger("mqtt_worker")


def on_connect(client, userdata, flags, reason_code, properties=None):
    log.warning("Terhubung ke broker (kode=%s)", reason_code)
    client.subscribe([("roadmon/+/telemetry", 0), ("roadmon/+/event", 1), ("roadmon/+/status", 1)])


def on_message(client, userdata, msg):
    close_old_connections()
    try:
        _, device, jenis = msg.topic.split("/")
        perangkat = Perangkat.objects.filter(kode=device).first()
        if not perangkat:
            return log.warning("Perangkat tak dikenal: %s", device)
        raw = msg.payload.decode()
        if jenis == "status":
            perangkat.online = raw.strip().lower() == "online"
            perangkat.save(update_fields=["online"])
            return
        data = json.loads(raw)
        if jenis == "telemetry":
            gps = data.get("gps") or {}
            perangkat.terakhir_terlihat, perangkat.online = timezone.now(), True
            perangkat.baterai = data.get("bat", perangkat.baterai)
            if gps.get("valid", True) and gps.get("lat"):
                perangkat.last_lat, perangkat.last_lon = gps["lat"], gps["lon"]
            perangkat.save()
        elif jenis == "event":
            data["device"] = device
            simpan_paket(perangkat, data, sumber="realtime")
            log.warning("Event dari %s disimpan", device)
    except (PaketTidakValid, ValueError, KeyError) as e:
        log.error("Pesan ditolak di %s: %s", msg.topic, e)
    except Exception:
        log.exception("Gagal memproses pesan")


class Command(BaseCommand):
    help = "Menjalankan subscriber MQTT yang menyimpan data node ke database"

    def handle(self, *args, **opts):
        c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="roadmon-server")
        if settings.MQTT_USER:
            c.username_pw_set(settings.MQTT_USER, settings.MQTT_PASS)
        c.on_connect, c.on_message = on_connect, on_message
        c.connect(settings.MQTT_HOST, settings.MQTT_PORT, 60)
        c.loop_forever()
