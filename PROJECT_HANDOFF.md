Project Handoff: BMKG Radar Cuaca Viewer (DWT Style)
Dokumen ini berisi spesifikasi teknis, arsitektur sistem, kode produksi, dan panduan deployment untuk membangun aplikasi web pemantau radar cuaca BMKG bergaya DWT (Digital Weather for Traffic) sesuai standar produksi (best practice).

1. Ringkasan Proyek & Fitur Utama
Aplikasi ini menampilkan citra mosaik radar cuaca nasional BMKG (sidarma_mosaic_cmax) di atas peta interaktif berbasis Leaflet dengan kemampuan pemutaran animasi historis hingga 48 jam (2 hari) ke belakang.

Antarmuka Bergaya DWT: Panel kontrol glassmorphism gelap dengan timeline player (Play/Pause, slider waktu, penunjuk waktu WIB) dan legenda warna reflektifitas radar (CMAX dBZ 5 – 60+).

Animasi Historis Hingga 48 Jam: Mendukung hingga 288 frame (interval 10 menit) dengan teknik lazy-loading dan pre-fetching 1 frame ke depan agar hemat memori browser.

Multi-Base Map + Hybrid Labels: Pilihan peta dasar gratis tanpa API Key (Esri Dark Gray + Label, Esri Light Gray + Label, Esri Street, Esri Satelit + Label) dalam burger menu di pojok kanan atas, dengan zIndex khusus agar label jalan tetap terbaca di atas awan hujan.

Kepatuhan Atribusi BMKG: Watermark logo resmi BMKG transparan (opacity: 0.3) di pojok kiri bawah beserta kredit sumber data resmi.

Backend Proxy & Caching: Mencegah pemblokiran CORS, menghindari rate-limiting langsung ke server BMKG, dan mempercepat pemuatan tile saat diakses banyak pengguna.

2. Arsitektur Sistem
Plaintext
[Browser Client (Leaflet UI)]
        │
        ├── GET /api/capabilities  ──► [FastAPI Proxy + TTLCache (3 menit)] ──► BMKG WMS GetCapabilities
        │
        └── GET /api/wms?...       ──► [FastAPI Proxy + TTLCache (1 jam)]   ──► BMKG WMS GetMap (PNG)
3. Struktur Direktori
Plaintext
bmkg-radar-viewer/
├── backend/
│   ├── main.py              # FastAPI server (proxy WMS + in-memory cache)
│   └── requirements.txt     # Daftar dependensi Python
├── frontend/
│   └── index.html           # Kode antarmuka Leaflet DWT Style
├── Dockerfile               # Definisi image container
├── docker-compose.yml       # Orkestrasi layanan (siap deploy di Portainer)
└── PROJECT_HANDOFF.md       # Dokumentasi handoff ini
4. Kode Konfigurasi & Backend
A. backend/requirements.txt
Plaintext
fastapi==0.115.0
uvicorn[standard]==0.30.6
httpx==0.27.2
cachetools==5.5.0
B. backend/main.py
Python
import re
import xml.etree.ElementTree as ET
from fastapi import FastAPI, Request, Response
from fastapi.staticfiles import StaticFiles
from cachetools import TTLCache
import httpx

app = FastAPI(title="BMKG Radar WMS Proxy")

BMKG_WMS_BASE = "https://www.bmkg.go.id/cuaca/radar/wms"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
    "Accept": "*/*"
}

# Cache daftar layer selama 3 menit (180 detik)
capabilities_cache = TTLCache(maxsize=2, ttl=180)
# Cache gambar tile PNG selama 1 jam (3600 detik), maksimal 5000 tile
tile_cache = TTLCache(maxsize=5000, ttl=3600)


@app.get("/api/capabilities")
async def get_capabilities():
    if "layers" in capabilities_cache:
        return {"layers": capabilities_cache["layers"]}

    params = {"service": "WMS", "version": "1.1.1", "request": "GetCapabilities"}
    async with httpx.AsyncClient(timeout=15.0) as client:
        resp = await client.get(BMKG_WMS_BASE, params=params, headers=HEADERS)
        resp.raise_for_status()

    root = ET.fromstring(resp.text)
    pattern = re.compile(r"^sidarma_mosaic_cmax:Indonesia_\d{12}$")
    matched = sorted({
        elem.text.strip()
        for elem in root.findall(".//Layer/Name")
        if elem.text and pattern.match(elem.text.strip())
    })

    # Ambil maksimal 288 frame terakhir (48 jam @ interval 10 menit)
    recent_48h = matched[-288:]
    capabilities_cache["layers"] = recent_48h
    return {"layers": recent_48h}


@app.get("/api/wms")
async def proxy_wms_tile(request: Request):
    query_key = str(request.query_params)
    if query_key in tile_cache:
        return Response(content=tile_cache[query_key], media_type="image/png")

    async with httpx.AsyncClient(timeout=15.0) as client:
        resp = await client.get(
            BMKG_WMS_BASE,
            params=dict(request.query_params),
            headers=HEADERS
        )
        resp.raise_for_status()

    tile_cache[query_key] = resp.content
    return Response(
        content=resp.content,
        media_type="image/png",
        headers={"Cache-Control": "public, max-age=3600"}
    )


# Sajikan file frontend statis
app.mount("/", StaticFiles(directory="../frontend", html=True), name="frontend")
C. Dockerfile
Dockerfile
FROM python:3.11-slim

WORKDIR /app

COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY backend/ /app/backend/
COPY frontend/ /app/frontend/

WORKDIR /app/backend
EXPOSE 8080

CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8080"]
D. docker-compose.yml
YAML
services:
  bmkg-radar:
    build: .
    container_name: bmkg-radar-viewer
    restart: unless-stopped
    ports:
      - "8080:8080"
5. Panduan Menjalankan & Deployment
Pengembangan Lokal (Tanpa Docker)
Masuk ke direktori backend dan pasang dependensi:

Bash
cd backend
pip install -r requirements.txt
Jalankan server FastAPI:

Bash
uvicorn main:app --reload --port 8080
Buka http://localhost:8080 di browser.

Produksi (Docker / Portainer Stack)
Pastikan file frontend/index.html sudah diisi dengan kode frontend terbaru (yang memiliki logo BMKG opacity: 0.3 dan dukungan 48 jam).

Jalankan menggunakan Docker Compose atau tempel isi docker-compose.yml ke menu Stacks di Portainer:

Bash
docker compose up -d --build
Aplikasi dapat diakses pada port 8080.

6. Checklist Operasional & Batasan Teknis
Retensi Data Server BMKG: Meskipun sistem mendukung hingga 288 frame (48 jam), jumlah frame historis aktual yang tampil di mode Live WMS bergantung pada kebijakan penyimpanan layer di server WMS BMKG pada waktu tersebut.

Kepatuhan Ketentuan BMKG: Pastikan logo BMKG (opacity: 0.3 di kiri bawah) dan teks atribusi sumber data tetap terlihat jelas sesuai aturan penggunaan data Radar Cuaca BMKG.

Pembaruan Otomatis Layar Monitoring: Untuk layar monitoring 24 jam nonstop, tambahkan setInterval(initRadarAnimation, 5 * 60 * 1000) di sisi frontend agar daftar frame otomatis diperbarui setiap 5 menit tanpa reload manual.

Skalabilitas Multi-Worker: Jika menjalankan Uvicorn dengan lebih dari 1 worker (--workers > 1), ganti TTLCache in-memory dengan Redis agar cache tile terbagi rata antar proses worker.