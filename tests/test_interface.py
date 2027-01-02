"""Lancer : python -m tests.test_interface (base temporaire, mode console : aucun SMS ne part)."""
import os
import tempfile
from concurrent.futures import ThreadPoolExecutor

os.environ.update(DATA_DIR=tempfile.mkdtemp(), API_KEY="cle-de-test", SMS_PROVIDER="console")

from fastapi.testclient import TestClient  # noqa: E402
from app.main import app, settings  # noqa: E402
from app.models.database import db_session  # noqa: E402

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

    # Compte : numéro + code secret
    bon, faux = {"phone": "+22790123456", "code": "482915"}, {"phone": "+22790123456", "code": "111112"}
    login = lambda d: c.post("/api/account/login", json=d)  # noqa: E731
    lire = lambda jeton: c.get("/api/clients/", headers={"X-API-Key": jeton}).status_code  # noqa: E731
    assert login(bon).status_code == 401
    assert c.post("/api/account/", json=bon).status_code == 401
    assert c.post("/api/account/", json=bon, headers={"X-API-Key": "mauvaise"}).status_code == 401
    for facile in ("000000", "123456", "654321"):
        assert c.post("/api/account/", json={**bon, "code": facile}, headers=CLE).status_code == 400
    jeton = c.post("/api/account/", json=bon, headers=CLE).json()["token"]
    assert lire(jeton) == 200 and lire("") == 403 and lire("cle-de-test") == 200
    # une session ne permet ni de changer le code, ni d'utiliser /api/send
    assert c.post("/api/account/", json=bon, headers={"X-API-Key": jeton}).status_code == 401
    assert c.post("/api/send", json={"to": "+22790123456", "text": "x"}, headers={"Authorization": f"Bearer {jeton}"}).status_code == 403
    with db_session() as conn:
        assert "482915" not in str([tuple(r) for r in conn.execute("SELECT * FROM account")])
        assert jeton not in str([tuple(r) for r in conn.execute("SELECT * FROM sessions")])

    # 5 essais au plus, même simultanés ; le bon code est bloqué aussi, puis repasse après le délai
    with ThreadPoolExecutor(12) as ex:
        codes = sorted(r.status_code for r in ex.map(login, [faux] * 12))
    assert codes == [401] * 5 + [429] * 7, codes
    assert login(bon).status_code == 429 and lire(jeton) == 200
    with db_session() as conn:
        conn.execute("UPDATE account SET locked_until = 1")
    second = login(bon).json()["token"]
    assert c.post("/api/account/logout", headers={"X-API-Key": second}).status_code == 200
    assert lire(second) == 403 and lire(jeton) == 200
    c.post("/api/account/", json={**bon, "code": "730264"}, headers=CLE)
    assert lire(jeton) == 403 and login(bon).status_code == 401
    with db_session() as conn:
        conn.execute("UPDATE sessions SET expires_at = 1")
    assert lire(login({**bon, "code": "730264"}).json()["token"]) == 200

print("ok")
