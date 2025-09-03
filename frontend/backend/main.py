from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from typing import Optional, Tuple, Dict, Any
import os
import time
import httpx


class TTLCache:
    def __init__(self, ttl_seconds: int = 300, maxsize: int = 1024) -> None:
        self.ttl_seconds = ttl_seconds
        self.maxsize = maxsize
        self._store: Dict[str, Tuple[float, Any]] = {}

    def get(self, key: str) -> Optional[Any]:
        item = self._store.get(key)
        if not item:
            return None
        expires_at, value = item
        if time.time() > expires_at:
            self._store.pop(key, None)
            return None
        return value

    def set(self, key: str, value: Any) -> None:
        # naive maxsize trim
        if len(self._store) >= self.maxsize:
            # remove oldest
            oldest_key = min(self._store.items(), key=lambda kv: kv[1][0])[0]
            self._store.pop(oldest_key, None)
        self._store[key] = (time.time() + self.ttl_seconds, value)


app = FastAPI(title="SoftWater Routing API", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

http_client = httpx.AsyncClient(timeout=httpx.Timeout(10.0, read=20.0))
cache = TTLCache(ttl_seconds=600, maxsize=2048)


@app.get("/health")
async def health() -> dict:
    return {"status": "ok"}


@app.get("/geocode")
async def geocode(q: str, provider: str = "nominatim", token: Optional[str] = None) -> dict:
    """Return top geocoding result with lat/lng and display name."""
    cache_key = f"geocode:{provider}:{q}"
    cached = cache.get(cache_key)
    if cached:
        return cached

    if provider == "mapbox":
        if not token:
            raise HTTPException(status_code=400, detail="Mapbox token required")
        url = f"https://api.mapbox.com/geocoding/v5/mapbox.places/{httpx.utils.quote(q)}.json?limit=1&access_token={token}"
        r = await http_client.get(url)
        data = r.json()
        features = data.get("features", [])
        if not features:
            raise HTTPException(status_code=404, detail="Place not found")
        f = features[0]
        lng, lat = f["center"]
        result = {"lat": lat, "lng": lng, "name": f.get("place_name", q)}
    else:
        # default to nominatim
        url = f"https://nominatim.openstreetmap.org/search?format=json&q={httpx.utils.quote(q)}"
        r = await http_client.get(url, headers={"Accept": "application/json", "User-Agent": "softwater-app/0.1"})
        arr = r.json()
        if not isinstance(arr, list) or not arr:
            raise HTTPException(status_code=404, detail="Place not found")
        top = arr[0]
        result = {"lat": float(top["lat"]), "lng": float(top["lon"]), "name": top.get("display_name", q)}

    cache.set(cache_key, result)
    return result


@app.get("/route")
async def route(
    start: str,
    end: str,
    provider: str = "osrm",
    alternatives: bool = True,
    token: Optional[str] = None,
):
    """Return candidate routes between two points.

    start/end: "lat,lng"
    """
    cache_key = f"route:{provider}:{start}:{end}:{alternatives}:{bool(token)}"
    cached = cache.get(cache_key)
    if cached:
        return cached

    try:
        s_lat, s_lng = [float(x.strip()) for x in start.split(",")]
        e_lat, e_lng = [float(x.strip()) for x in end.split(",")]
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid start/end format. Use 'lat,lng'")

    if provider == "mapbox":
        if not token:
            raise HTTPException(status_code=400, detail="Mapbox token required")
        coords = f"{s_lng},{s_lat};{e_lng},{e_lat}"
        url = (
            f"https://api.mapbox.com/directions/v5/mapbox/driving/{coords}?alternatives={'true' if alternatives else 'false'}"
            f"&geometries=geojson&overview=full&access_token={token}"
        )
        r = await http_client.get(url)
        data = r.json()
        routes = data.get("routes", [])
        if not routes:
            raise HTTPException(status_code=502, detail="Routing failed")
        # normalize shape
        result = {
            "routes": [
                {
                    "distance": rt["distance"],
                    "duration": rt["duration"],
                    "geometry": rt["geometry"],
                }
                for rt in routes
            ]
        }
    elif provider == "ors":
        if not token:
            raise HTTPException(status_code=400, detail="OpenRouteService API key required")
        url = "https://api.openrouteservice.org/v2/directions/driving-car"
        body = {
            "coordinates": [[s_lng, s_lat], [e_lng, e_lat]],
            "options": {"avoid_features": []},
        }
        headers = {"Authorization": token, "Content-Type": "application/json"}
        r = await http_client.post(url, json=body, headers=headers)
        data = r.json()
        routes = data.get("routes", [])
        if not routes:
            raise HTTPException(status_code=502, detail="Routing failed")
        result = {
            "routes": [
                {
                    "distance": rt.get("summary", {}).get("distance", 0),
                    "duration": rt.get("summary", {}).get("duration", 0),
                    "geometry": rt.get("geometry"),
                }
                for rt in routes
            ]
        }
    else:
        # OSRM public demo
        url = (
            f"https://router.project-osrm.org/route/v1/driving/{s_lng},{s_lat};{e_lng},{e_lat}?overview=full&geometries=geojson"
            f"&alternatives={'true' if alternatives else 'false'}&steps=false"
        )
        r = await http_client.get(url)
        data = r.json()
        routes = data.get("routes", [])
        if not routes:
            raise HTTPException(status_code=502, detail="Routing failed")
        result = {"routes": routes}

    cache.set(cache_key, result)
    return result


@app.on_event("shutdown")
async def shutdown_event() -> None:
    await http_client.aclose()


