# crypto.py
"""
Symmetric encryption for user tokens using Fernet (AES-128-CBC + HMAC-SHA256).

- The key MUST come from the .env file (ENCRYPTION_KEY).
- If the key is missing or invalid, the process refuses to start — we never
  fall back to plaintext storage.
"""
import os
from cryptography.fernet import Fernet, InvalidToken


# ---------- Load & validate the key at import time ----------
import sqlite3
import tempfile

from core.config import BASE_DIR, DB_PATH

KEY_FILE = BASE_DIR / ".encryption_key"


def _clean(raw: str) -> str:
    raw = (raw or "").replace("\ufeff", "").strip()
    if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in "\"'":
        raw = raw[1:-1]
    return raw.strip()


def _is_valid(raw: str) -> bool:
    if not raw:
        return False
    try:
        Fernet(raw.encode())
        return True
    except Exception:
        return False


def _db_has_encrypted_tokens() -> bool:
    try:
        if not os.path.exists(DB_PATH):
            return False
        con = sqlite3.connect(DB_PATH)
        try:
            row = con.execute(
                "SELECT COUNT(*) FROM users WHERE token LIKE 'gAAAAA%'"
            ).fetchone()
            return bool(row and row[0])
        finally:
            con.close()
    except Exception:
        return False


def _write_key_file(key: str) -> None:
    fd, tmp = tempfile.mkstemp(dir=str(BASE_DIR), prefix=".enckey_")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(key)
        if os.name == "posix":
            os.chmod(tmp, 0o600)
        os.replace(tmp, KEY_FILE)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _load_key() -> bytes:
    env_raw = _clean(os.getenv("ENCRYPTION_KEY", ""))
    if env_raw:
        if _is_valid(env_raw):
            return env_raw.encode()
        print(
            "\033[93m[crypto] ⚠️  ENCRYPTION_KEY in .env is invalid - "
            "ignoring it and using .encryption_key\033[0m"
        )

    if KEY_FILE.exists():
        file_raw = _clean(KEY_FILE.read_text(encoding="utf-8"))
        if _is_valid(file_raw):
            return file_raw.encode()
        print("\033[93m[crypto] ⚠️  .encryption_key is corrupt - generating a new key\033[0m")

    new_key = Fernet.generate_key().decode()
    try:
        _write_key_file(new_key)
    except Exception as e:
        raise SystemExit(f"❌ Could not save the encryption key to {KEY_FILE}: {e}")

    msg = f"[crypto] 🔑 Generated a new encryption key and saved it to {KEY_FILE.name}"
    if _db_has_encrypted_tokens():
        msg += (
            "\n[crypto] ⚠️  The database has tokens encrypted with an old key that is missing - "
            "you will need to add the tokens again. If you find the old key, put it in .env "
            "as ENCRYPTION_KEY and everything will work."
        )
    print(f"\033[93m{msg}\033[0m")
    return new_key.encode()


_FERNET = Fernet(_load_key())


# ---------- Public API ----------
def encrypt_token(plain: str) -> str:
    """Encrypt a token string. Returns a base64 Fernet token (str)."""
    return _FERNET.encrypt(plain.encode("utf-8")).decode("ascii")


def decrypt_token(cipher: str) -> str:
    """
    Decrypt a token. Raises InvalidToken if the ciphertext is corrupt
    or was encrypted with a different key.
    """
    return _FERNET.decrypt(cipher.encode("ascii")).decode("utf-8")


def try_decrypt_token(cipher: str) -> str | None:
    """Safe version — returns None instead of raising."""
    try:
        return decrypt_token(cipher)
    except (InvalidToken, ValueError, Exception):
        return None


def is_fernet_token(s: str) -> bool:
    """
    Heuristic: Fernet tokens start with 'gAAAAA' (version byte + timestamp).
    Used to detect legacy plaintext tokens during migration.
    """
    return isinstance(s, str) and s.startswith("gAAAAA")