#!/usr/bin/env python3
"""Simulator alat (tanpa library tambahan): kirim paket seperti ESP32 ke /api/v1/ingest/.
Contoh: python tools/simulate_node.py --key KUNCI --kelas lubang --n 3
"""
import argparse, json, math, random, urllib.request
from datetime import datetime, timezone

ap = argparse.ArgumentParser()
ap.add_argument("--url", default="http://localhost:8000/api/v1/ingest/")
ap.add_argument("--key", required=True)
ap.add_argument("--device", default="NODE-01")
ap.add_argument("--kelas", choices=["mulus", "lubang", "bergelombang"], default="lubang")
ap.add_argument("--lat", type=float, default=-5.4204)
ap.add_argument("--lon", type=float, default=105.2611)
ap.add_argument("--puncak", type=float, default=2.6, help="puncak az (g) untuk lubang")
ap.add_argument("--n", type=int, default=1)
a = ap.parse_args()


def paket():
    az = [1.0 + random.gauss(0, 0.03) for _ in range(100)]
    if a.kelas == "lubang":
        az[50] += a.puncak
        az[51] -= a.puncak * 0.6
    elif a.kelas == "bergelombang":
        az = [1.0 + 0.7 * math.sin(i * 0.9) + random.gauss(0, 0.03) for i in range(100)]
    return {"device": a.device, "t0": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "fs": 100,
            "trigger": "az", "gps": {"lat": a.lat + random.gauss(0, 0.00002), "lon": a.lon + random.gauss(0, 0.00002),
                                    "spd_kmh": 28.4},
            "acc": [[random.gauss(0, 0.02), random.gauss(0, 0.02), v] for v in az],
            "gyr": [[random.gauss(0, 0.4)] * 3 for _ in range(100)]}


body = json.dumps([paket() for _ in range(a.n)]).encode()
req = urllib.request.Request(a.url, data=body, headers={"Content-Type": "application/json", "X-API-Key": a.key})
try:
    print(urllib.request.urlopen(req).read().decode())
except urllib.error.HTTPError as e:
    print(e.code, e.read().decode())
