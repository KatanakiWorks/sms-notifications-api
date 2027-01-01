"""Lancer : python -m tests.test_interface (base temporaire, mode console : aucun SMS ne part)."""
import os
import tempfile

os.environ.update(DATA_DIR=tempfile.mkdtemp(), API_KEY="cle-de-test", SMS_PROVIDER="console")

from fastapi.testclient import TestClient  # noqa: E402
from app.main import app, settings  # noqa: E402

CLE = {"X-API-Key": "cle-de-test"}

with TestClient(app) as c:
    page = c.get("/app")
    assert page.status_code == 200 and "Écris un SMS" in page.text
    assert "cle-de-test" not in page.text
    assert c.get("/").json()["docs"] == "/docs"

    assert c.get("/api/config").status_code == 403
    assert c.get("/api/config", headers=CLE).json() == {"test": True, "sender": ""}
    settings.SMS_PROVIDER, settings.MOOV_NIGER_SENDER = "moov_niger", "MaBoutique"
    assert c.get("/api/config", headers=CLE).json() == {"test": False, "sender": "MaBoutique"}

print("ok")
