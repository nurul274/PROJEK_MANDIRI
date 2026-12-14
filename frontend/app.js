const API = "/api/v1", $ = selector => document.querySelector(selector);
const WARNA = { mulus: "#279b60", ringan: "#edbf16", sedang: "#ef741c", parah: "#d93636", bergelombang: "#ef741c", lubang: "#d93636" };
const NAMA = { mulus: "Jalan mulus", lubang: "Lubang", bergelombang: "Bergelombang", polisi_tidur: "Polisi tidur" };
const LABEL_STATUS = { belum: "Belum ditangani", proses: "Dijadwalkan", selesai: "Selesai" };
let token = localStorage.getItem("token"), peran = localStorage.getItem("peran");
let map, roadsLayer, pointsLayer, signalChart, typeChart, dailyChart, timer, promptInstall, latestData;
let showRoads = true, showPoints = true, activeView = "peta";
const canManage = () => ["petugas", "pengelola", "admin"].includes(peran);

const esc = value => String(value ?? "").replace(/[&<>"']/g, char => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[char]));
const fmtTime = value => value ? new Intl.DateTimeFormat("id-ID", { hour: "2-digit", minute: "2-digit", timeZone: "Asia/Jakarta" }).format(new Date(value)) + " WIB" : "—";
const fmtDate = value => value ? new Intl.DateTimeFormat("id-ID", { dateStyle: "medium", timeStyle: "short", timeZone: "Asia/Jakarta" }).format(new Date(value)) : "—";
const fmtCoord = (lat, lon) => lat == null || lon == null ? "Lokasi GPS tidak tersedia" : `${Number(lat).toFixed(5)}, ${Number(lon).toFixed(5)}`;
const qFilter = () => {
  const query = new URLSearchParams();
  for (const [key, selector] of [["dari", "#f-dari"], ["sampai", "#f-sampai"], ["wilayah", "#f-wilayah"], ["keparahan", "#f-keparahan"], ["status", "#f-status"]]) {
    const value = $(selector)?.value;
    if (value) query.set(key, value);
  }
  return query;
};

async function api(path, options = {}) {
  const response = await fetch(API + path, { ...options, headers: { ...(options.body ? { "Content-Type": "application/json" } : {}), ...(token ? { Authorization: "Token " + token } : {}), ...options.headers } });
  if (response.status === 401 && token) { keluar(); throw new Error("Sesi berakhir, silakan masuk kembali."); }
  if (!response.ok) throw new Error((await response.json().catch(() => ({}))).detail || `Permintaan gagal (${response.status})`);
  return response;
}

function initDates() {
  const now = new Date();
  const localISO = date => {
    const offset = date.getTimezoneOffset() * 60000;
    return new Date(date.getTime() - offset).toISOString().slice(0, 10);
  };
  const from = new Date(now);
  from.setDate(from.getDate() - 13);
  $("#f-dari").value = localISO(from);
  $("#f-sampai").value = localISO(now);
}

function makeMap(center) {
  if (map) return;
  map = L.map("map", { zoomControl: true }).setView([center?.lat ?? -5.358532, center?.lon ?? 105.230266], 15);
  L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", { maxZoom: 20, attribution: "&copy; OpenStreetMap contributors" }).addTo(map);
  roadsLayer = L.layerGroup().addTo(map);
  pointsLayer = L.layerGroup().addTo(map);
  signalChart = new Chart($("#signal-chart"), {
    type: "line",
    data: { labels: [], datasets: [
      { label: "a_z", data: [], borderColor: "#142c4d", borderWidth: 1.5, pointRadius: 0, tension: .18 },
      { label: "Ambang 2 g", data: [], borderColor: "#ee7777", borderDash: [5, 4], borderWidth: 1, pointRadius: 0 }
    ] },
    options: { responsive: true, maintainAspectRatio: false, plugins: { legend: { display: false } }, scales: { x: { display: false }, y: { ticks: { font: { size: 8 } }, grid: { color: "#edf0f4" } } } }
  });
  typeChart = new Chart($("#type-chart"), {
    type: "bar", data: { labels: ["Jalan mulus", "Bergelombang", "Lubang"], datasets: [{ data: [0, 0, 0], backgroundColor: [WARNA.mulus, WARNA.bergelombang, WARNA.lubang], borderRadius: 5 }] },
    options: { responsive: true, plugins: { legend: { display: false } }, scales: { y: { beginAtZero: true, ticks: { precision: 0 } } } }
  });
  dailyChart = new Chart($("#daily-chart"), {
    type: "line", data: { labels: [], datasets: [
      { label: "Mulus", data: [], borderColor: WARNA.mulus, backgroundColor: WARNA.mulus, tension: .25 },
      { label: "Bergelombang", data: [], borderColor: WARNA.bergelombang, backgroundColor: WARNA.bergelombang, tension: .25 },
      { label: "Lubang", data: [], borderColor: WARNA.lubang, backgroundColor: WARNA.lubang, tension: .25 }
    ] }, options: { responsive: true, plugins: { legend: { position: "bottom" } }, scales: { y: { beginAtZero: true, ticks: { precision: 0 } } } }
  });
}

// Login / session
function simpanSesi(result) {
  token = result.token; peran = result.peran;
  localStorage.setItem("token", token); localStorage.setItem("peran", peran); localStorage.setItem("nama", result.nama);
  mulai();
}
function tampilkanFormAkun(form) {
  $("#form-login").hidden = form !== "login";
  $("#form-register").hidden = form !== "register";
}
$("#show-register").onclick = () => tampilkanFormAkun("register");
$("#show-login").onclick = () => tampilkanFormAkun("login");
$("#form-login").onsubmit = async event => {
  event.preventDefault(); $("#login-err").textContent = "";
  try {
    const result = await (await api("/auth/login/", { method: "POST", body: JSON.stringify({ email: $("#email").value, password: $("#password").value }) })).json();
    simpanSesi(result);
  } catch (error) { $("#login-err").textContent = error.message; }
};
$("#form-register").onsubmit = async event => {
  event.preventDefault(); $("#register-err").textContent = "";
  try {
    const result = await (await api("/auth/register/", { method: "POST", body: JSON.stringify({
      nama: $("#reg-nama").value, email: $("#reg-email").value,
      password: $("#reg-password").value, konfirmasi_password: $("#reg-confirm").value
    }) })).json();
    simpanSesi(result);
  } catch (error) { $("#register-err").textContent = error.message; }
};
function keluar() {
  localStorage.clear(); token = null; clearInterval(timer);
  if (window.caches) caches.keys().then(keys => keys.forEach(key => caches.delete(key)));
  $("#app").hidden = true; $("#login").hidden = false;
}
$("#logout").onclick = keluar;

function mulai() {
  $("#login").hidden = true; $("#app").hidden = false;
  $("#user").textContent = `${localStorage.getItem("nama") || "Pengguna"} · ${peran || "petugas"}`;
  $("#export").hidden = !["pengelola", "admin"].includes(peran);
  document.querySelectorAll(".export-view").forEach(button => { button.hidden = !["pengelola", "admin"].includes(peran); });
  initDates();
  refresh(); clearInterval(timer); timer = setInterval(refresh, 10000);
}

function severityColor(point) {
  if (point.jenis === "mulus") return WARNA.mulus;
  return WARNA[point.keparahan] || WARNA.bergelombang;
}

function markerPopup(point) {
  const options = Object.entries(LABEL_STATUS).map(([value, label]) => `<option value="${value}" ${point.status === value ? "selected" : ""}>${label}</option>`).join("");
  const mapsLink = point.lat == null ? "" : `<a target="_blank" rel="noopener" href="https://www.google.com/maps?q=${point.lat},${point.lon}">Buka lokasi di peta</a>`;
  const statusControl = canManage() ? `<hr><label>Status penanganan<select class="popup-select" onchange="ubahStatus(${point.id},this.value)">${options}</select></label>` : `<hr><span class="status-badge ${esc(point.status)}">${esc(LABEL_STATUS[point.status] || point.status)}</span>`;
  return `<div class="popup-title">${esc(NAMA[point.jenis] || point.jenis)} — ${esc(point.keparahan || "belum dinilai")}</div>
    <div class="popup-meta">Puncak ${Number(point.puncak_az_g || 0).toFixed(2)} g · ${point.jumlah_deteksi} deteksi<br>${esc(fmtCoord(point.lat, point.lon))}<br>Update ${esc(fmtDate(point.diperbarui))}</div>
    ${mapsLink}${statusControl}`;
}

function drawMap(data) {
  if (!map) makeMap(data.pusat_peta);
  roadsLayer.clearLayers(); pointsLayer.clearLayers();
  for (const segment of data.ruas || []) {
    const point = { jenis: segment.jenis, keparahan: segment.keparahan };
    L.polyline(segment.coordinates, { color: severityColor(point), weight: segment.jenis === "mulus" ? 4 : 5, opacity: .86, lineCap: "round" }).addTo(roadsLayer);
  }
  for (const point of data.titik || []) {
    if (point.lat == null || point.lon == null) continue;
    const color = severityColor(point);
    const radius = point.keparahan === "parah" ? 8 : point.keparahan === "sedang" ? 7 : 6;
    L.circleMarker([point.lat, point.lon], { radius, color, fillColor: color, fillOpacity: .87, weight: 2 })
      .bindPopup(markerPopup(point)).addTo(pointsLayer);
  }
  if (showRoads && !map.hasLayer(roadsLayer)) map.addLayer(roadsLayer);
  if (!showRoads && map.hasLayer(roadsLayer)) map.removeLayer(roadsLayer);
  if (showPoints && !map.hasLayer(pointsLayer)) map.addLayer(pointsLayer);
  if (!showPoints && map.hasLayer(pointsLayer)) map.removeLayer(pointsLayer);
  setTimeout(() => map.invalidateSize(), 80);
}

function renderDistribution(distribution = {}) {
  const rows = [["mulus", "Jalan mulus"], ["bergelombang", "Bergelombang"], ["lubang", "Lubang"]];
  const max = Math.max(1, ...rows.map(([key]) => distribution[key] || 0));
  $("#distribution").innerHTML = rows.map(([key, label]) => `<div class="distribution-row"><div class="distribution-head"><span>${label}</span><b>${distribution[key] || 0}</b></div><div class="bar-track"><div class="bar-fill" style="width:${Math.max(1, (distribution[key] || 0) / max * 100)}%;background:${WARNA[key]}"></div></div></div>`).join("");
}

function renderSevere(points = []) {
  const list = $("#severe-list");
  if (!points.length) { list.innerHTML = '<li class="empty-row">Belum ada titik lubang pada filter ini.</li>'; return; }
  list.innerHTML = points.map((point, index) => `<li class="severe-item"><span class="severe-rank">${index + 1}</span><span><span class="severe-location">${esc(fmtCoord(point.lat, point.lon))}</span><span class="severe-detail">${Number(point.puncak_az_g).toFixed(1)} g · ${point.jumlah_deteksi} deteksi</span></span><span class="status-badge ${esc(point.status)}">${esc(LABEL_STATUS[point.status] || point.status)}</span></li>`).join("");
}

function renderHistory(rows = []) {
  const body = $("#history-rows");
  if (!rows.length) { body.innerHTML = '<tr><td colspan="7" class="empty-row">Belum ada deteksi pada filter ini.</td></tr>'; return; }
  body.innerHTML = rows.map(row => `<tr><td>${esc(fmtDate(row.waktu))}</td><td>${esc(NAMA[row.jenis] || row.jenis)}</td><td><span class="severity-pill ${esc(row.keparahan)}">${esc(row.keparahan || "—")}</span></td><td>${Math.round((row.keyakinan || 0) * 100)}%</td><td>${esc(fmtCoord(row.lat, row.lon))}</td><td>${esc(LABEL_STATUS[row.status] || row.status || "—")}</td><td>${esc(row.model_versi || "—")}</td></tr>`).join("");
}

function renderStatus(points = []) {
  const body = $("#status-rows");
  if (!points.length) { body.innerHTML = '<tr><td colspan="6" class="empty-row">Belum ada titik kerusakan pada filter ini.</td></tr>'; return; }
  body.innerHTML = points.map(point => `<tr><td>${esc(fmtCoord(point.lat, point.lon))}</td><td>${esc(NAMA[point.jenis] || point.jenis)}</td><td><span class="severity-pill ${esc(point.keparahan)}">${esc(point.keparahan)}</span></td><td>${point.jumlah_deteksi}</td><td>${canManage() ? `<select class="table-status" onchange="ubahStatus(${point.id},this.value)">${Object.entries(LABEL_STATUS).map(([value,label]) => `<option value="${value}" ${point.status === value ? "selected" : ""}>${label}</option>`).join("")}</select>` : `<span class="status-badge ${esc(point.status)}">${esc(LABEL_STATUS[point.status] || point.status)}</span>`}</td><td>${esc(fmtDate(point.diperbarui))}</td></tr>`).join("");
}

function renderSignal(signal) {
  if (!signal?.az?.length) { $("#signal-time").textContent = "Belum ada data sensor"; return; }
  $("#signal-time").textContent = fmtTime(signal.waktu);
  signalChart.data.labels = signal.az.map((_, index) => index);
  signalChart.data.datasets[0].data = signal.az;
  signalChart.data.datasets[1].data = signal.az.map(() => signal.ambang_g || 2);
  signalChart.update("none");
}

function renderDashboard(data) {
  latestData = data;
  drawMap(data);
  $("#c-deteksi").textContent = data.total_deteksi ?? 0;
  $("#c-parah").textContent = data.lubang_parah ?? 0;
  $("#c-gelombang").textContent = data.bergelombang ?? 0;
  $("#c-update").textContent = fmtTime(data.terakhir);
  $("#footer-updated").textContent = `Diperbarui ${fmtTime(data.terakhir)}`;
  $("#map-caption").textContent = data.pusat_peta?.nama || "Rajabasa · Politeknik Negeri Lampung";
  renderSignal(data.sinyal); renderDistribution(data.distribusi); renderSevere(data.terparah);
  renderHistory(data.riwayat); renderStatus(data.titik);
  const isOnline = (data.node || []).some(node => node.online);
  $("#side-connection").textContent = isOnline ? "Perangkat online" : "Menunggu perangkat";
  $(".live-dot").classList.toggle("online", isOnline);
  $("#net").hidden = true;
}

async function refresh() {
  if (!token) return;
  try {
    const data = await (await api("/dashboard/?" + qFilter())).json();
    renderDashboard(data);
    if (activeView === "riwayat") await loadHistory();
    if (activeView === "grafik") await loadGraphs(data);
  } catch (error) {
    $("#net").hidden = false; $("#side-connection").textContent = "Tidak terhubung";
    $(".live-dot").classList.remove("online");
  }
}

async function loadHistory() {
  const rows = await (await api("/riwayat/?" + qFilter())).json();
  renderHistory(rows);
}

async function loadGraphs(data = latestData) {
  if (!data) return;
  const distribution = data.distribusi || {};
  typeChart.data.datasets[0].data = [distribution.mulus || 0, distribution.bergelombang || 0, distribution.lubang || 0];
  typeChart.update();
  const result = await (await api("/grafik/?" + qFilter())).json();
  const days = [...new Set((result.harian || []).map(row => row["waktu__date"]))].sort();
  dailyChart.data.labels = days.map(day => new Intl.DateTimeFormat("id-ID", { day: "2-digit", month: "short", timeZone: "UTC" }).format(new Date(day)));
  for (const [index, type] of ["mulus", "bergelombang", "lubang"].entries()) {
    dailyChart.data.datasets[index].data = days.map(day => result.harian.filter(row => row["waktu__date"] === day && row.kelas === type).reduce((sum, row) => sum + row.jumlah, 0));
  }
  dailyChart.update();
}

async function setView(view) {
  activeView = view;
  document.querySelectorAll(".nav-item").forEach(button => button.classList.toggle("active", button.dataset.view === view));
  document.querySelectorAll(".view").forEach(section => { section.hidden = section.id !== `view-${view}`; });
  if (view === "riwayat") await loadHistory().catch(() => {});
  if (view === "grafik") await loadGraphs().catch(() => {});
  if (view === "peta" && map) setTimeout(() => map.invalidateSize(), 80);
}
document.querySelectorAll(".nav-item").forEach(button => button.addEventListener("click", () => setView(button.dataset.view)));

window.ubahStatus = async (id, status) => {
  try {
    await api(`/titik/${id}/status/`, { method: "PATCH", body: JSON.stringify({ status }) });
    await refresh();
  } catch (error) { alert("Gagal memperbarui status: " + error.message); }
};

for (const selector of ["#f-dari", "#f-sampai", "#f-wilayah", "#f-keparahan", "#f-status"]) $(selector).addEventListener("change", refresh);
for (const selector of ["#export", ".export-view"]) document.querySelectorAll(selector).forEach(button => button.addEventListener("click", async () => {
  try {
    const response = await api("/rekap/export/?" + qFilter());
    const blob = await response.blob();
    const anchor = Object.assign(document.createElement("a"), { href: URL.createObjectURL(blob), download: "rekap_kondisi_jalan.csv" });
    anchor.click(); URL.revokeObjectURL(anchor.href);
  } catch (error) { alert("Gagal mengekspor: " + error.message); }
}));

$("#toggle-ruas").onclick = event => { showRoads = !showRoads; event.currentTarget.classList.toggle("active", showRoads); if (latestData) drawMap(latestData); };
$("#toggle-titik").onclick = event => { showPoints = !showPoints; event.currentTarget.classList.toggle("active", showPoints); if (latestData) drawMap(latestData); };

if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js");
window.addEventListener("beforeinstallprompt", event => { event.preventDefault(); promptInstall = event; $("#install").hidden = false; });
$("#install").onclick = async () => { if (promptInstall) { promptInstall.prompt(); await promptInstall.userChoice; } $("#install").hidden = true; };
window.addEventListener("offline", () => { $("#net").hidden = false; $("#side-connection").textContent = "Tidak terhubung"; });
window.addEventListener("online", refresh);

if (token) mulai(); else $("#login").hidden = false;
