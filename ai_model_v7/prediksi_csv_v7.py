"""Jalankan inferensi model jalan v7 pada satu CSV sesi sensor.

Output berisi satu baris per window 2 detik (langkah 1 detik), siap ditinjau
atau diimpor sebagai titik kandidat ke GIS. Skrip ini tidak melakukan clustering.
"""

from __future__ import annotations

import argparse
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from scipy.signal import butter, sosfiltfilt
from scipy.stats import kurtosis, skew


SENSOR = ["ax", "ay", "az", "gx", "gy", "gz"]
REQUIRED = ["t", *SENSOR, "speed", "lat", "lon"]


def resample_100hz(df: pd.DataFrame, fs: int) -> pd.DataFrame:
    df = df.drop_duplicates("t").sort_values("t").reset_index(drop=True).copy()
    if len(df) < 2:
        raise ValueError("CSV harus berisi minimal dua baris data.")
    for col in ["lat", "lon", "speed"]:
        df[col] = df[col].ffill().bfill()
    t = df["t"].to_numpy(dtype=float)
    t = t - t[0]
    if not np.isfinite(t).all() or t[-1] <= 0:
        raise ValueError("Kolom t harus meningkat dan mencakup durasi lebih dari nol.")
    t_new = np.arange(0, t[-1], 1.0 / fs)
    values = {col: np.interp(t_new, t, df[col].to_numpy(dtype=float))
              for col in SENSOR + ["speed", "lat", "lon"]}
    values["t"] = t_new
    return pd.DataFrame(values)


def feature_block(x: np.ndarray) -> dict[str, np.ndarray]:
    x = np.asarray(x, dtype=np.float64)
    mean = x.mean(axis=1)
    centered = x - mean[:, None]
    diff = np.diff(x, axis=1)
    sign = np.sign(diff)
    denom = (centered ** 2).sum(axis=1) + 1e-12
    out = {
        "mean": mean,
        "std": x.std(axis=1),
        "rms": np.sqrt((x ** 2).mean(axis=1)),
        "mad": np.median(np.abs(x - np.median(x, axis=1, keepdims=True)), axis=1),
        "min": x.min(axis=1),
        "max": x.max(axis=1),
        "ptp": x.max(axis=1) - x.min(axis=1),
        "skew": np.nan_to_num(skew(x, axis=1)),
        "kurt": np.nan_to_num(kurtosis(x, axis=1)),
        "zcr": ((x[:, :-1] * x[:, 1:]) < 0).mean(axis=1),
        "tp_pos": ((sign[:, :-1] > 0) & (sign[:, 1:] < 0)).sum(axis=1),
        "tp_neg": ((sign[:, :-1] < 0) & (sign[:, 1:] > 0)).sum(axis=1),
    }
    for lag in range(1, 6):
        out[f"ac{lag}"] = (centered[:, :-lag] * centered[:, lag:]).sum(axis=1) / denom
    return out


def extract_features(window: np.ndarray, speed: float) -> tuple[pd.DataFrame, float]:
    # window is filtered sensor data with shape (1 window, 6 axes, samples).
    f: dict[str, np.ndarray] = {}
    for axis_index, axis in enumerate(SENSOR):
        for name, values in feature_block(window[:, axis_index, :]).items():
            f[f"{axis}_{name}"] = values
    peak_ax = np.abs(window[:, 0, :]).max(axis=1)
    peak_az = np.abs(window[:, 2, :]).max(axis=1)
    rms_az = np.sqrt((window[:, 2, :].astype(np.float64) ** 2).mean(axis=1))
    f["spd_mean"] = np.asarray([speed], dtype=np.float64)
    f["xz_ratio"] = peak_ax / (peak_az + 1e-6)
    f["peak_to_rms_az"] = peak_az / (rms_az + 1e-6)
    return pd.DataFrame(f).astype(np.float32), float(peak_az[0])


def predict_csv(
    input_path: Path,
    model_path: Path,
    acc_unit: str,
    hole_threshold: float | None = None,
) -> pd.DataFrame:
    package = joblib.load(model_path)
    cfg = package["config"]
    threshold = float(cfg["THR_LUBANG"] if hole_threshold is None else hole_threshold)
    if not 0.0 <= threshold <= 1.0:
        raise ValueError("Ambang lubang harus berada di antara 0 dan 1.")
    df = pd.read_csv(input_path)
    missing = [col for col in REQUIRED if col not in df.columns]
    if missing:
        raise ValueError(f"Kolom CSV belum lengkap: {', '.join(missing)}")
    df = df[REQUIRED].copy()
    df = df.apply(pd.to_numeric, errors="coerce")
    df = df.dropna(subset=REQUIRED)
    if len(df) < 2:
        raise ValueError("Tidak ada cukup baris numerik setelah membersihkan CSV.")

    # Format lapangan memperbolehkan t dalam detik atau milidetik.
    if np.nanmedian(np.diff(df["t"].to_numpy(dtype=float))) >= 1:
        df["t"] = df["t"].astype(float) / 1000.0
    data = resample_100hz(df, int(cfg["FS"]))
    raw = data[SENSOR].to_numpy(dtype=float)
    if acc_unit == "ms2":
        raw[:, :3] /= 9.80665

    fs = int(cfg["FS"])
    win = int(cfg["WIN"])
    stride = int(cfg["STRIDE"])
    context = int(cfg.get("HPF_CONTEXT_S", 2.0) * fs)
    sos = butter(cfg["HPF_ORDE"], cfg["HPF_HZ"], btype="highpass", fs=fs, output="sos")
    classes = package["kelas"]
    hole_index = classes.index("lubang")
    rows = []

    for start in range(0, len(data) - win + 1, stride):
        end = start + win
        speed = float(data["speed"].iloc[start:end].mean())
        lat = float(data["lat"].iloc[start:end].mean())
        lon = float(data["lon"].iloc[start:end].mean())
        record = {
            "t0_s": float(data["t"].iloc[start]),
            "lat": lat,
            "lon": lon,
            "speed_kmh": speed,
            "status": "ok",
            "ambang_lubang_dipakai": threshold,
            "kelas": None,
            "keyakinan_kelas": None,
            "p_mulus": None,
            "p_lubang": None,
            "p_bergelombang": None,
            "keparahan": None,
        }
        if speed < cfg["MIN_SPEED_KMH"]:
            record["status"] = f"diabaikan: kecepatan < {cfg['MIN_SPEED_KMH']} km/jam"
            rows.append(record)
            continue

        raw_window = raw[max(0, start - context):end]
        if not np.isfinite(raw_window).all():
            record["status"] = "diabaikan: sinyal NaN/Inf"
            rows.append(record)
            continue
        if np.abs(raw_window[:, :3]).max() > cfg["ACC_MAX_G"]:
            record["status"] = "ditolak: akselerasi di luar rentang"
            rows.append(record)
            continue
        if np.abs(raw_window[:, 3:]).max() > cfg["GYRO_MAX_DPS"]:
            record["status"] = "ditolak: giroskop di luar rentang"
            rows.append(record)
            continue
        if (raw_window[-win:].std(axis=0) < cfg["EPS_FLAT"]).any():
            record["status"] = "ditolak: sinyal datar"
            rows.append(record)
            continue

        filtered = sosfiltfilt(sos, raw_window, axis=0)[-win:]
        features, peak_az = extract_features(filtered.T[None, :, :].astype(np.float32), speed)
        x = features[package["fitur"]]
        scaled = package["scaler"].transform(x)
        probabilities = package["model"].predict_proba(scaled)[0]
        non_hole = probabilities.copy()
        non_hole[hole_index] = -np.inf
        chosen = hole_index if probabilities[hole_index] >= threshold else int(non_hole.argmax())
        road_class = classes[chosen]
        normalized_peak = peak_az * np.clip(
            cfg["REF_SPEED"] / max(speed, 1e-6), cfg["FAKTOR_NORM_MIN"], cfg["FAKTOR_NORM_MAX"]
        )
        if road_class == "mulus":
            severity = None
        elif normalized_peak < cfg["AMBANG_SEDANG"]:
            severity = "ringan"
        elif normalized_peak <= cfg["AMBANG_PARAH"]:
            severity = "sedang"
        else:
            severity = "parah"

        record.update({
            "kelas": road_class,
            "keyakinan_kelas": float(probabilities[chosen]),
            "p_mulus": float(probabilities[classes.index("mulus")]),
            "p_lubang": float(probabilities[hole_index]),
            "p_bergelombang": float(probabilities[classes.index("bergelombang")]),
            "peak_az_g": peak_az,
            "keparahan": severity,
        })
        rows.append(record)
    return pd.DataFrame(rows)


def main() -> None:
    root = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(description="Prediksi kondisi jalan dengan model v7 dari CSV sesi.")
    parser.add_argument("input", type=Path, help="CSV satu sesi dengan kolom sesuai template lapangan")
    parser.add_argument("--model", type=Path, default=root / "model" / "model_deteksi_jalan_v7.joblib")
    parser.add_argument("--output", type=Path, default=None, help="CSV keluaran; default: <input>_prediksi_v7.csv")
    parser.add_argument("--acc-unit", choices=["g", "ms2"], default="g", help="Satuan akselerometer di CSV")
    parser.add_argument(
        "--ambang-lubang", type=float, default=None, metavar="0..1",
        help="Ambang P(lubang); angka lebih rendah lebih sensitif dan biasanya menambah alarm palsu. Default: ambang model.",
    )
    args = parser.parse_args()
    output_path = args.output or args.input.with_name(f"{args.input.stem}_prediksi_v7.csv")
    result = predict_csv(args.input, args.model, args.acc_unit, args.ambang_lubang)
    result.to_csv(output_path, index=False)
    ok = int((result["status"] == "ok").sum())
    print(f"Selesai: {len(result)} window; {ok} diprediksi; hasil: {output_path}")
    print("Perhatian: baris keluaran adalah titik kandidat per window, belum hasil clustering titik kerusakan.")


if __name__ == "__main__":
    main()
