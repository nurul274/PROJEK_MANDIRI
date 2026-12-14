# Model Deteksi Kondisi Jalan v7

Paket ini berisi model XGBoost v7 yang sudah dilatih dan skrip untuk mencoba prediksi dari satu file CSV rekaman lapangan. Model dijalankan di komputer/server dengan Python; ESP32 tidak memuat file `.joblib` secara langsung.

## Isi paket

- `model/model_deteksi_jalan_v7.joblib` — model, scaler, daftar fitur, kelas, dan konfigurasi ambang.
- `prediksi_csv_v7.py` — preprocessing dan prediksi per window.
- `template_data_lapangan.csv` dan `FORMAT_DATA_LAPANGAN.txt` — format/satuan input.
- `hasil/` — metrik, audit sumber, dan evaluasi tambahan v7.
- `requirements-ai.txt` — dependensi Python untuk menjalankan model.

## Menjalankan prediksi

Dijalankan dari folder utama repository. Contoh pada Windows PowerShell:

```powershell
python -m venv .venv-ai
.\.venv-ai\Scripts\python.exe -m pip install -r ai_model_v7/requirements-ai.txt
.\.venv-ai\Scripts\python.exe ai_model_v7/prediksi_csv_v7.py path\ke\sesi.csv
```

Di Linux/macOS, ganti executable Python dengan `.venv-ai/bin/python` dan gunakan path CSV sesuai sistem operasi. Hasil default ditulis sebagai `<nama_sesi>_prediksi_v7.csv` di samping file input. Opsi `--output` memilih lokasi lain. Jika akselerometer merekam m/s², tambahkan `--acc-unit ms2`; default-nya g.

CSV harus memiliki kolom `t,ax,ay,az,gx,gy,gz,speed,lat,lon`; `label` opsional dan tidak dipakai untuk prediksi. Satu file berisi satu sesi. `t` boleh dalam detik atau milidetik; akselerometer dalam g, giroskop dalam derajat/detik, kecepatan dalam km/jam, dan GPS dalam derajat desimal. Orientasi sumbu harus dicatat dan dijaga konsisten. Detail ada di `FORMAT_DATA_LAPANGAN.txt`.

Skrip menyeragamkan sinyal ke 100 Hz, memakai window 2 detik dengan langkah 1 detik, menerapkan filter dan menghitung fitur sesuai pipeline v7. Kecepatan di bawah 5 km/jam diabaikan. Keluaran berisi prediksi `mulus`, `lubang`, atau `bergelombang`, probabilitas kelas, koordinat, dan estimasi keparahan. Deteksi lubang memakai ambang probabilitas 0,33.

Jika lubang sering terlewat, coba ambang lebih rendah pada salinan CSV yang sama:

```powershell
python ai_model_v7/prediksi_csv_v7.py path\ke\sesi.csv --ambang-lubang 0.25
```

Ambang lebih rendah membuat deteksi lubang lebih sensitif, tetapi bisa menambah alarm palsu. Nilai bawaan tetap 0,33; angka 0,25 adalah opsi percobaan, bukan ambang yang sudah divalidasi untuk perangkat/lintasan lokal. Ambang hanya mengubah kapan suatu window diklasifikasikan sebagai `lubang`; probabilitas dan pilihan antara `mulus`/`bergelombang` tetap memakai model yang sama.

## Memakai keluaran di GIS

Impor CSV hasil sebagai layer titik dengan `lon` sebagai X, `lat` sebagai Y, dan CRS EPSG:4326. Saring `status = ok` dan pilih kelas yang ingin ditampilkan. Setiap baris adalah prediksi satu window, bukan titik kerusakan yang sudah terverifikasi. Paket ini belum menggabungkan window berdekatan menjadi kejadian/lokasi berulang dan belum menulis ke database aplikasi.

## Batas penggunaan

V7 adalah prototipe untuk percobaan dan evaluasi lapangan, bukan model yang sudah lolos kriteria deployment. Pada data uji publik, recall lubang 88,14%, macro-F1 75,86%, presisi lubang 45,14%, false alarm pada jalan mulus 25,76%, dan FPR lubang pada semua jendela bukan lubang 14,84%. Audit sumber juga menemukan FPR lubang 88,66% pada subset RoadSens; subset PVS tidak memiliki contoh lubang berlabel eksplisit. Evaluasi kejadian menunjukkan kandidat alarm palsu masih banyak. Lihat JSON di `hasil/` untuk rinciannya.

Karena itu, perlakukan keluaran sebagai **kandidat** untuk ditinjau, bukan laporan otomatis kerusakan. Uji dan verifikasi dengan rekaman lokal berlabel dari pemasangan perangkat akhir.

## Hubungan dengan aplikasi RoadMon

Paket ini mendukung uji CSV offline dan digunakan oleh `core/ai_engine.py` untuk inferensi realtime. Jalur MQTT/HTTP dan format paket alat tetap sama. Adapter realtime menggabungkan sampel yang berurutan hingga memiliki konteks filter 2 detik dan window model 2 detik. Bila paket hanya berisi kejadian terpisah tanpa aliran sampel berurutan, buffer belum cukup untuk menjalankan v7. Hasil peta adalah kandidat deteksi yang perlu diverifikasi pada data lokal.
