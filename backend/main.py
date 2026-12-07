import asyncio
from pathlib import Path
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.staticfiles import StaticFiles

try:
    from cachetools import TTLCache
except ImportError:
    class TTLCache(dict):
        def __init__(self, maxsize: int, ttl: float):
            super().__init__()
            self.maxsize = maxsize
            self.ttl = ttl
            self._expires: dict[str, float] = {}

        def __contains__(self, key: object) -> bool:
            exp = self._expires.get(key)  # type: ignore[arg-type]
            if exp is None:
                return False
            if time.monotonic() > exp:
                self.pop(key, None)  # type: ignore[arg-type]
                self._expires.pop(key, None)  # type: ignore[arg-type]
                return False
            return super().__contains__(key)

        def __setitem__(self, key, value) -> None:
            if len(self) >= self.maxsize and key not in self:
                oldest = next(iter(self), None)
                if oldest is not None:
                    self.pop(oldest, None)
                    self._expires.pop(oldest, None)
            super().__setitem__(key, value)
            self._expires[key] = time.monotonic() + self.ttl

try:
    import httpx
except ImportError:
    httpx = None  # type: ignore[assignment]

app = FastAPI(title="BMKG Radar WMS Proxy")

BMKG_WMS_BASE = "https://www.bmkg.go.id/cuaca/radar/wms"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
    "Accept": "*/*",
}

# Cache daftar layer selama 3 menit (180 detik)
capabilities_cache = TTLCache(maxsize=2, ttl=180)
# Cache gambar tile PNG selama 1 jam (3600 detik), maksimal 5000 tile
tile_cache = TTLCache(maxsize=5000, ttl=3600)

FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"


async def _fetch_upstream(params: dict[str, str]) -> bytes:
    if httpx is not None:
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.get(BMKG_WMS_BASE, params=params, headers=HEADERS)
                resp.raise_for_status()
                return resp.content
        except httpx.HTTPError as exc:
            raise HTTPException(status_code=502, detail=f"BMKG WMS error: {exc}") from exc

    query = urllib.parse.urlencode(params)
    req = urllib.request.Request(f"{BMKG_WMS_BASE}?{query}", headers=HEADERS)

    def _sync_get() -> bytes:
        with urllib.request.urlopen(req, timeout=15.0) as resp:
            return resp.read()

    try:
        return await asyncio.to_thread(_sync_get)
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise HTTPException(status_code=502, detail=f"BMKG WMS error: {exc}") from exc


@app.get("/api/capabilities")
async def get_capabilities():
    if "layers" in capabilities_cache:
        return {"layers": capabilities_cache["layers"]}

    params = {"service": "WMS", "version": "1.1.1", "request": "GetCapabilities"}
    raw_bytes = await _fetch_upstream(params)

    try:
        root = ET.fromstring(raw_bytes.decode("utf-8", errors="replace"))
    except ET.ParseError as exc:
        raise HTTPException(status_code=502, detail="Invalid XML from BMKG WMS") from exc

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
        return Response(
            content=tile_cache[query_key],
            media_type="image/png",
            headers={"Cache-Control": "public, max-age=3600"},
        )

    content = await _fetch_upstream(dict(request.query_params))

    tile_cache[query_key] = content
    return Response(
        content=content,
        media_type="image/png",
        headers={"Cache-Control": "public, max-age=3600"},
    )


# Sajikan file frontend statis
app.mount("/", StaticFiles(directory=str(FRONTEND_DIR), html=True), name="frontend")
