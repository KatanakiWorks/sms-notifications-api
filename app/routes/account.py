import hashlib
import secrets
import time
from typing import Optional
from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel, Field
from ..config import settings
from ..models.database import db_session

router = APIRouter(prefix="/account", tags=["Compte"])

MAX_FAILURES = 5
LOCK_SECONDS = 15 * 60
SESSION_SECONDS = 90 * 24 * 3600


class Credentials(BaseModel):
    phone: str = Field(..., pattern=r"^\+\d{8,15}$", description="Format international: +22790123456")
    code: str = Field(..., pattern=r"^[0-9]{6}$", description="Code secret à 6 chiffres")


def _hash_code(code: str, salt: str) -> str:
    return hashlib.scrypt(code.encode(), salt=bytes.fromhex(salt), n=2**14, r=8, p=1).hex()


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _open_session(conn) -> dict:
    token = secrets.token_urlsafe(32)
    conn.execute("DELETE FROM sessions WHERE expires_at < ?", (time.time(),))
    conn.execute("INSERT INTO sessions (token_hash, expires_at) VALUES (?, ?)",
                 (_hash_token(token), time.time() + SESSION_SECONDS))
    return {"token": token}


def valid_session(token: Optional[str]) -> bool:
    if not token:
        return False
    with db_session() as conn:
        return conn.execute("SELECT 1 FROM sessions WHERE token_hash = ? AND expires_at > ?",
                            (_hash_token(token), time.time())).fetchone() is not None


@router.post("/", status_code=201)
def set_account(data: Credentials, x_api_key: str = Header(default="")):
    """Crée le compte de la boutique, ou le remplace si le code est oublié. Exige la vraie clé API, pas une session."""
    if not secrets.compare_digest(x_api_key.encode(), settings.API_KEY.encode()):
        raise HTTPException(status_code=401, detail="La clé d'installation n'est pas la bonne.")
    if len(set(data.code)) == 1 or data.code in "01234567890" or data.code in "09876543210":
        raise HTTPException(status_code=400, detail="Ce code est trop facile à deviner. Choisis-en un autre.")
    salt = secrets.token_hex(16)
    with db_session() as conn:
        conn.execute("INSERT OR REPLACE INTO account (id, phone, salt, code_hash) VALUES (1, ?, ?, ?)",
                     (data.phone, salt, _hash_code(data.code, salt)))
        conn.execute("DELETE FROM sessions")
        return _open_session(conn)


@router.post("/login")
def login(data: Credentials):
    session = None
    with db_session() as conn:
        # L'essai est compté avant la vérification : des essais simultanés ne contournent pas la limite.
        conn.execute("UPDATE account SET failures = 0, locked_until = 0 WHERE locked_until > 0 AND locked_until <= ?",
                     (time.time(),))
        counted = conn.execute("UPDATE account SET failures = failures + 1 WHERE phone = ? AND failures < ?",
                               (data.phone, MAX_FAILURES)).rowcount
        account = conn.execute("SELECT * FROM account WHERE phone = ?", (data.phone,)).fetchone()
        if counted:
            if secrets.compare_digest(account["code_hash"], _hash_code(data.code, account["salt"])):
                conn.execute("UPDATE account SET failures = 0")
                session = _open_session(conn)
            elif account["failures"] >= MAX_FAILURES:
                conn.execute("UPDATE account SET locked_until = ?", (time.time() + LOCK_SECONDS,))
    # Les erreurs sont levées ici : dans le bloc, elles annuleraient le comptage.
    if session:
        return session
    if account and not counted:
        raise HTTPException(status_code=429, detail="Trop d'essais. Attends 15 minutes, puis réessaie.")
    raise HTTPException(status_code=401, detail="Le numéro ou le code n'est pas le bon.")


@router.post("/logout")
def logout(x_api_key: str = Header(default="")):
    with db_session() as conn:
        conn.execute("DELETE FROM sessions WHERE token_hash = ?", (_hash_token(x_api_key),))
    return {"message": "Déconnecté"}
