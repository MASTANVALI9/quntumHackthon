SoftWater Backend (FastAPI)

Setup

```bash
python -m venv .venv
. .venv/Scripts/activate  # Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn main:app --reload --host 0.0.0.0 --port 8000
```

Endpoints

- GET /health
- GET /geocode?q=place[&provider=nominatim|mapbox&token=...]
- GET /route?start=lat,lng&end=lat,lng[&provider=osrm|mapbox|ors&alternatives=true&token=...]

Use Mapbox/OpenRouteService token for better accuracy and multiple routes.

