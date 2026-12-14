"""Serviço de autenticação do protótipo (papel do backend do ATLAS).

Emite tokens JWT assinados com RS256 e publica a chave pública em /auth/jwks,
para que os gateways validem os tokens localmente, sem consultar este serviço
a cada mensagem.
"""
import base64
import hashlib
import hmac
import os
import sqlite3
import threading
import time
import uuid
from pathlib import Path

import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import FastAPI, HTTPException
from jwt.algorithms import RSAAlgorithm
from pydantic import BaseModel, Field

DATA_DIR = Path(os.getenv("DATA_DIR", "/data"))
TOKEN_TTL = int(os.getenv("TOKEN_TTL_SECONDS", "28800"))
PBKDF2_ITERATIONS = int(os.getenv("PBKDF2_ITERATIONS", "60000"))
KID = "atlas-1"

DATA_DIR.mkdir(parents=True, exist_ok=True)

# ---------------------------------------------------------------------------
# Chave de assinatura (criada na primeira execução e mantida no volume)
# ---------------------------------------------------------------------------
_key_path = DATA_DIR / "jwt_private.pem"
if _key_path.exists():
    _private_key = serialization.load_pem_private_key(_key_path.read_bytes(), password=None)
else:
    _private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    _key_path.write_bytes(
        _private_key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
_public_jwk = RSAAlgorithm.to_jwk(_private_key.public_key(), as_dict=True)
_public_jwk.update({"kid": KID, "alg": "RS256", "use": "sig"})

# ---------------------------------------------------------------------------
# Usuários (SQLite no protótipo; no ATLAS seria o PostgreSQL)
# ---------------------------------------------------------------------------
_db_lock = threading.Lock()
_db = sqlite3.connect(DATA_DIR / "users.db", check_same_thread=False)
_db.execute(
    "CREATE TABLE IF NOT EXISTS users ("
    " id TEXT PRIMARY KEY, username TEXT UNIQUE NOT NULL,"
    " salt BLOB NOT NULL, pwhash BLOB NOT NULL)"
)
_db.commit()


def _hash(password: str, salt: bytes) -> bytes:
    return hashlib.pbkdf2_hmac("sha256", password.encode(), salt, PBKDF2_ITERATIONS)


app = FastAPI(title="ATLAS auth")


class Credentials(BaseModel):
    username: str = Field(min_length=2, max_length=64)
    password: str = Field(min_length=3, max_length=128)


@app.get("/auth/health")
def health():
    return {"status": "ok"}


@app.post("/auth/register", status_code=201)
def register(c: Credentials):
    salt = os.urandom(16)
    uid = str(uuid.uuid4())
    with _db_lock:
        try:
            _db.execute(
                "INSERT INTO users (id, username, salt, pwhash) VALUES (?, ?, ?, ?)",
                (uid, c.username, salt, _hash(c.password, salt)),
            )
            _db.commit()
        except sqlite3.IntegrityError:
            raise HTTPException(409, "usuário já existe")
    return {"user_id": uid}


@app.post("/auth/login")
def login(c: Credentials):
    with _db_lock:
        row = _db.execute(
            "SELECT id, salt, pwhash FROM users WHERE username = ?", (c.username,)
        ).fetchone()
    if not row or not hmac.compare_digest(_hash(c.password, row[1]), row[2]):
        raise HTTPException(401, "credenciais inválidas")
    now = int(time.time())
    token = jwt.encode(
        {"sub": row[0], "name": c.username, "iat": now, "exp": now + TOKEN_TTL},
        _private_key,
        algorithm="RS256",
        headers={"kid": KID},
    )
    return {"access_token": token, "user_id": row[0], "expires_in": TOKEN_TTL}


@app.get("/auth/jwks")
def jwks():
    return {"keys": [_public_jwk]}


@app.get("/auth/users/{username}")
def user_by_name(username: str):
    with _db_lock:
        row = _db.execute("SELECT id FROM users WHERE username = ?", (username,)).fetchone()
    if not row:
        raise HTTPException(404, "usuário não encontrado")
    return {"user_id": row[0], "username": username}


@app.get("/auth/user-ids/{user_id}")
def user_by_id(user_id: str):
    with _db_lock:
        row = _db.execute("SELECT username FROM users WHERE id = ?", (user_id,)).fetchone()
    if not row:
        raise HTTPException(404, "usuário não encontrado")
    return {"user_id": user_id, "username": row[0]}
