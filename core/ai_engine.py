"""Realtime inference adapter for the trained RoadMon v7 XGBoost model.

The MQTT and HTTP device contracts stay unchanged. This adapter joins incoming
sensor packets into the 4 second context required by the offline v7 pipeline,
then classifies the most recent 2 second window.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from django.conf import settings
from scipy.signal import butter, sosfiltfilt
from scipy.stats import kurtosis, skew


MODEL_VERSI = "xgboost-v7"
SENSOR = ["ax", "ay", "az", "gx", "gy", "gz"]
_BUFFER: dict[int, np.ndarray] = {}
_BUFFER_START: dict[int, float] = {}


@lru_cache(maxsize=1)
def _package():
    model_path = Path(settings.BASE_DIR) / "ai_model_v7" / "model" / "model_deteksi_jalan_v7.joblib"
    return joblib.load(model_path)


def _feature_block(values: np.ndarray) -> dict[str, np.ndarray]:
    x = np.asarray(values, dtype=np.float64)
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


def _features(window: np.ndarray, speed: float) -> tuple[pd.DataFrame, float]:
    features: dict[str, np.ndarray] = {}
    for axis_index, axis in enumerate(SENSOR):
        for name, values in _feature_block(window[:, axis_index, :]).items():
            features[f"{axis}_{name}"] = values
    peak_ax = np.abs(window[:, 0, :]).max(axis=1)
    peak_az = np.abs(window[:, 2, :]).max(axis=1)
    rms_az = np.sqrt((window[:, 2, :].astype(np.float64) ** 2).mean(axis=1))
    features["spd_mean"] = np.asarray([speed], dtype=np.float64)
    features["xz_ratio"] = peak_ax / (peak_az + 1e-6)
    features["peak_to_rms_az"] = peak_az / (rms_az + 1e-6)
    return pd.DataFrame(features).astype(np.float32), float(peak_az[0])


def _append_packet(pb, package) -> np.ndarray | None:
    """Maintain a short per-device buffer; accept contiguous or overlapping packets."""
    fs = int(pb.fs_hz or package["config"]["FS"])
    if fs != int(package["config"]["FS"]):
        return None
    try:
        acc = np.asarray(pb.acc, dtype=np.float64)
        gyr = np.asarray(pb.gyr, dtype=np.float64)
    except (TypeError, ValueError):
        return None
    if acc.ndim != 2 or gyr.ndim != 2 or acc.shape[1] != 3 or gyr.shape[1] != 3 or len(acc) != len(gyr):
        return None
    packet = np.column_stack((acc, gyr))
    if not np.isfinite(packet).all():
        return None

    key = int(pb.sesi.perangkat_id)
    start = pb.waktu_mulai.timestamp()
    prior = _BUFFER.get(key)
    if prior is None:
        merged, merged_start = packet, start
    else:
        old_start = _BUFFER_START[key]
        offset = int(round((start - old_start) * fs))
        if offset < 0 or offset > len(prior) + int(0.1 * fs):
            merged, merged_start = packet, start
        elif offset >= len(prior):
            merged, merged_start = np.concatenate((prior, packet), axis=0), old_start
        else:
            # Replace overlap with the newer packet and retain any buffered tail.
            packet_end = offset + len(packet)
            merged = np.concatenate((prior[:offset], packet, prior[packet_end:]), axis=0)
            merged_start = old_start

    keep = int((package["config"].get("WIN", 200) + package["config"].get("HPF_CONTEXT_S", 2) * fs))
    if len(merged) > keep:
        removed = len(merged) - keep
        merged, merged_start = merged[removed:], merged_start + removed / fs
    _BUFFER[key], _BUFFER_START[key] = merged, merged_start
    return merged


def keparahan(puncak_g: float) -> str:
    ringan, sedang = settings.AMBANG_KEPARAHAN_G
    return "ringan" if puncak_g < ringan else "sedang" if puncak_g <= sedang else "parah"


def classify(pb):
    package = _package()
    cfg = package["config"]
    speed = float(pb.kecepatan_kmh) if pb.kecepatan_kmh is not None else 0.0
    if not np.isfinite(speed) or speed < cfg["MIN_SPEED_KMH"]:
        return None

    samples = _append_packet(pb, package)
    fs, win = int(cfg["FS"]), int(cfg["WIN"])
    context = int(cfg.get("HPF_CONTEXT_S", 2.0) * fs)
    if samples is None or len(samples) < win + context:
        return None
    if np.abs(samples[:, :3]).max() > cfg["ACC_MAX_G"] or np.abs(samples[:, 3:]).max() > cfg["GYRO_MAX_DPS"]:
        return None
    if (samples[-win:].std(axis=0) < cfg["EPS_FLAT"]).any():
        return None

    sos = butter(cfg["HPF_ORDE"], cfg["HPF_HZ"], btype="highpass", fs=fs, output="sos")
    filtered = sosfiltfilt(sos, samples, axis=0)[-win:]
    features, peak_az = _features(filtered.T[None, :, :].astype(np.float32), speed)
    scaled = package["scaler"].transform(features[package["fitur"]])
    probabilities = package["model"].predict_proba(scaled)[0]
    classes = package["kelas"]
    hole_index = classes.index("lubang")
    if probabilities[hole_index] >= float(cfg["THR_LUBANG"]):
        chosen = hole_index
    else:
        alternatives = probabilities.copy()
        alternatives[hole_index] = -np.inf
        chosen = int(alternatives.argmax())

    normalized_peak = peak_az * np.clip(
        cfg["REF_SPEED"] / max(speed, 1e-6), cfg["FAKTOR_NORM_MIN"], cfg["FAKTOR_NORM_MAX"]
    )
    return {
        "kelas": classes[chosen],
        "keyakinan": float(probabilities[chosen]),
        "puncak_az_g": float(normalized_peak),
        "model_versi": MODEL_VERSI,
    }
