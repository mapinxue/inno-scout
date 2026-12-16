from __future__ import annotations

import hashlib
import hmac
import secrets
import sqlite3
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pyotp
import segno

PBKDF2_ITERATIONS = 260_000
MAX_FAILED_ATTEMPTS = 5
LOCKOUT_MINUTES = 15
CHALLENGE_TTL_MINUTES = 5
RECOVERY_CODE_COUNT = 8
VALID_ROLES = ("admin", "member", "viewer")


class AuthError(Exception):
    """认证、权限或 2FA 校验异常。"""

    def __init__(self, message: str, status_code: int = 401) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


@dataclass
class UserInfo:
    id: int
    username: str
    totp_enabled: bool
    role: str = "admin"
    is_active: bool = True
    display_name: str = ""

    def to_public_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "username": self.username,
            "display_name": self.display_name,
            "role": self.role,
            "is_active": self.is_active,
            "totp_enabled": self.totp_enabled,
        }


def _hash_secret(plain: str, salt_hex: str | None = None) -> str:
    salt = bytes.fromhex(salt_hex) if salt_hex else secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", plain.encode("utf-8"), salt, PBKDF2_ITERATIONS)
    return f"{salt.hex()}${dk.hex()}"


def _verify_secret(plain: str, stored: str) -> bool:
    try:
        salt_hex, expected_hex = stored.split("$", 1)
    except ValueError:
        return False
    computed = _hash_secret(plain, salt_hex=salt_hex).split("$", 1)[1]
    return hmac.compare_digest(computed, expected_hex)


def _sha256_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _normalize_code(code: str) -> str:
    return code.strip().replace(" ", "").replace("-", "").upper()


class AuthService:
    """多用户 RBAC 认证 + TOTP 2FA + 一次性恢复码 + SQLite 持久化会话。"""

    def __init__(
        self,
        db_path: Path,
        *,
        admin_username: str,
        admin_password: str,
        session_ttl_hours: int = 168,
        totp_issuer: str = "inno-scout",
    ) -> None:
        self.db_path = db_path
        self.session_ttl_hours = session_ttl_hours
        self.totp_issuer = totp_issuer
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()
        self._ensure_admin_user(admin_username, admin_password)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    username TEXT UNIQUE NOT NULL,
                    display_name TEXT NOT NULL DEFAULT '',
                    role TEXT NOT NULL DEFAULT 'member',
                    is_active INTEGER NOT NULL DEFAULT 1,
                    password_hash TEXT NOT NULL,
                    totp_secret TEXT,
                    pending_totp_secret TEXT,
                    totp_enabled INTEGER NOT NULL DEFAULT 0,
                    last_totp_step INTEGER NOT NULL DEFAULT 0,
                    failed_attempts INTEGER NOT NULL DEFAULT 0,
                    locked_until TEXT,
                    created_at TEXT NOT NULL
                )
                """
            )
            # 兼容旧库自动迁移，确保已有首个用户默认保持 admin 角色
            existing_cols = {
                row["name"]
                for row in conn.execute("PRAGMA table_info(users)").fetchall()
            }
            if "display_name" not in existing_cols:
                conn.execute("ALTER TABLE users ADD COLUMN display_name TEXT NOT NULL DEFAULT ''")
            if "role" not in existing_cols:
                conn.execute("ALTER TABLE users ADD COLUMN role TEXT NOT NULL DEFAULT 'admin'")
            if "is_active" not in existing_cols:
                conn.execute("ALTER TABLE users ADD COLUMN is_active INTEGER NOT NULL DEFAULT 1")

            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS sessions (
                    token_hash TEXT PRIMARY KEY,
                    user_id INTEGER NOT NULL,
                    expires_at TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS auth_challenges (
                    token_hash TEXT PRIMARY KEY,
                    user_id INTEGER NOT NULL,
                    expires_at TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS recovery_codes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    code_hash TEXT NOT NULL,
                    used_at TEXT
                )
                """
            )

    def _ensure_admin_user(self, username: str, password: str) -> None:
        clean_user = username.strip() or "admin"
        with self._connect() as conn:
            existing = conn.execute("SELECT id FROM users LIMIT 1").fetchone()
            if existing is None:
                conn.execute(
                    """
                    INSERT INTO users (username, display_name, role, is_active, password_hash, created_at)
                    VALUES (?, ?, 'admin', 1, ?, ?)
                    """,
                    (clean_user, "Administrator", _hash_secret(password), datetime.now(UTC).isoformat()),
                )

    @staticmethod
    def _row_to_user_dict(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": int(row["id"]),
            "username": str(row["username"]),
            "display_name": str(row["display_name"] or ""),
            "role": str(row["role"] or "member"),
            "is_active": bool(row["is_active"]),
            "totp_enabled": bool(row["totp_enabled"]),
            "locked_until": row["locked_until"],
            "created_at": str(row["created_at"]),
        }

    def _check_lockout(self, user_row: sqlite3.Row) -> None:
        locked_until_raw = user_row["locked_until"]
        if not locked_until_raw:
            return
        locked_until = datetime.fromisoformat(locked_until_raw)
        if locked_until > datetime.now(UTC):
            remaining = int((locked_until - datetime.now(UTC)).total_seconds() // 60) + 1
            raise AuthError(f"登录尝试次数过多，请 {remaining} 分钟后再试", status_code=429)

    def _record_failure(self, conn: sqlite3.Connection, user_row: sqlite3.Row) -> None:
        attempts = int(user_row["failed_attempts"]) + 1
        locked_until = None
        if attempts >= MAX_FAILED_ATTEMPTS:
            locked_until = (datetime.now(UTC) + timedelta(minutes=LOCKOUT_MINUTES)).isoformat()
            attempts = 0
        conn.execute(
            "UPDATE users SET failed_attempts = ?, locked_until = ? WHERE id = ?",
            (attempts, locked_until, user_row["id"]),
        )

    def _reset_failures(self, conn: sqlite3.Connection, user_id: int) -> None:
        conn.execute(
            "UPDATE users SET failed_attempts = 0, locked_until = NULL WHERE id = ?",
            (user_id,),
        )

    def _create_session(self, conn: sqlite3.Connection, user_id: int) -> str:
        raw_token = secrets.token_urlsafe(32)
        now = datetime.now(UTC)
        expires_at = now + timedelta(hours=self.session_ttl_hours)
        conn.execute(
            """
            INSERT INTO sessions (token_hash, user_id, expires_at, created_at)
            VALUES (?, ?, ?, ?)
            """,
            (_sha256_token(raw_token), user_id, expires_at.isoformat(), now.isoformat()),
        )
        return raw_token

    def _create_challenge(self, conn: sqlite3.Connection, user_id: int) -> str:
        raw_token = secrets.token_urlsafe(32)
        now = datetime.now(UTC)
        expires_at = now + timedelta(minutes=CHALLENGE_TTL_MINUTES)
        conn.execute(
            """
            INSERT INTO auth_challenges (token_hash, user_id, expires_at, created_at)
            VALUES (?, ?, ?, ?)
            """,
            (_sha256_token(raw_token), user_id, expires_at.isoformat(), now.isoformat()),
        )
        return raw_token

    def login_step1(self, username: str, password: str) -> dict[str, object]:
        with self._connect() as conn:
            user = conn.execute(
                "SELECT * FROM users WHERE username = ?",
                (username.strip(),),
            ).fetchone()
            if user is None:
                raise AuthError("用户名或密码错误", status_code=401)

            if not bool(user["is_active"]):
                raise AuthError("该账户已被管理员停用", status_code=403)

            self._check_lockout(user)

            if not _verify_secret(password, user["password_hash"]):
                self._record_failure(conn, user)
                raise AuthError("用户名或密码错误", status_code=401)

            self._reset_failures(conn, int(user["id"]))

            if bool(user["totp_enabled"]):
                challenge_token = self._create_challenge(conn, int(user["id"]))
                return {
                    "requires_2fa": True,
                    "challenge_token": challenge_token,
                    "username": user["username"],
                }

            session_token = self._create_session(conn, int(user["id"]))
            return {
                "requires_2fa": False,
                "session_token": session_token,
                "user": {
                    "id": int(user["id"]),
                    "username": user["username"],
                    "display_name": user["display_name"] or "",
                    "role": user["role"] or "member",
                    "totp_enabled": False,
                },
            }

    def _verify_totp_or_recovery(
        self,
        conn: sqlite3.Connection,
        user: sqlite3.Row,
        code: str,
    ) -> bool:
        clean = _normalize_code(code)
        secret = user["totp_secret"] or ""

        if len(clean) == 6 and clean.isdigit() and secret:
            totp = pyotp.TOTP(secret)
            current_step = int(time.time() // totp.interval)
            last_step = int(user["last_totp_step"] or 0)
            for offset in (-1, 0, 1):
                candidate_step = current_step + offset
                if candidate_step <= last_step:
                    continue
                expected = totp.at(candidate_step * totp.interval)
                if hmac.compare_digest(clean, expected):
                    conn.execute(
                        "UPDATE users SET last_totp_step = ? WHERE id = ?",
                        (candidate_step, user["id"]),
                    )
                    return True

        if len(clean) == 8:
            rows = conn.execute(
                "SELECT id, code_hash FROM recovery_codes WHERE user_id = ? AND used_at IS NULL",
                (user["id"],),
            ).fetchall()
            for row in rows:
                if _verify_secret(clean, row["code_hash"]):
                    conn.execute(
                        "UPDATE recovery_codes SET used_at = ? WHERE id = ?",
                        (datetime.now(UTC).isoformat(), row["id"]),
                    )
                    return True

        return False

    def verify_2fa(self, challenge_token: str, code: str) -> dict[str, object]:
        token_hash = _sha256_token(challenge_token.strip())
        with self._connect() as conn:
            challenge = conn.execute(
                "SELECT * FROM auth_challenges WHERE token_hash = ?",
                (token_hash,),
            ).fetchone()
            if challenge is None:
                raise AuthError("2FA 验证会话无效或已过期，请重新登录", status_code=401)

            if datetime.fromisoformat(challenge["expires_at"]) <= datetime.now(UTC):
                conn.execute("DELETE FROM auth_challenges WHERE token_hash = ?", (token_hash,))
                raise AuthError("2FA 验证已超时，请重新登录", status_code=401)

            user = conn.execute(
                "SELECT * FROM users WHERE id = ?",
                (challenge["user_id"],),
            ).fetchone()
            if user is None:
                raise AuthError("用户不存在", status_code=401)
            if not bool(user["is_active"]):
                raise AuthError("该账户已被管理员停用", status_code=403)

            self._check_lockout(user)

            if not self._verify_totp_or_recovery(conn, user, code):
                self._record_failure(conn, user)
                raise AuthError("验证码或恢复码不正确", status_code=401)

            self._reset_failures(conn, int(user["id"]))
            conn.execute("DELETE FROM auth_challenges WHERE token_hash = ?", (token_hash,))
            session_token = self._create_session(conn, int(user["id"]))
            return {
                "session_token": session_token,
                "user": {
                    "id": int(user["id"]),
                    "username": user["username"],
                    "display_name": user["display_name"] or "",
                    "role": user["role"] or "member",
                    "totp_enabled": True,
                },
            }

    def get_user_by_session(self, session_token: str) -> UserInfo | None:
        if not session_token:
            return None
        token_hash = _sha256_token(session_token.strip())
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT s.expires_at, u.id, u.username, u.display_name, u.role, u.is_active, u.totp_enabled
                FROM sessions s
                JOIN users u ON u.id = s.user_id
                WHERE s.token_hash = ?
                """,
                (token_hash,),
            ).fetchone()
            if row is None:
                return None
            if not bool(row["is_active"]) or datetime.fromisoformat(row["expires_at"]) <= datetime.now(UTC):
                conn.execute("DELETE FROM sessions WHERE token_hash = ?", (token_hash,))
                return None
            return UserInfo(
                id=int(row["id"]),
                username=str(row["username"]),
                display_name=str(row["display_name"] or ""),
                role=str(row["role"] or "member"),
                is_active=bool(row["is_active"]),
                totp_enabled=bool(row["totp_enabled"]),
            )

    def logout(self, session_token: str) -> None:
        if not session_token:
            return
        with self._connect() as conn:
            conn.execute(
                "DELETE FROM sessions WHERE token_hash = ?",
                (_sha256_token(session_token.strip()),),
            )

    def begin_2fa_setup(self, user_id: int) -> dict[str, str]:
        with self._connect() as conn:
            user = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
            if user is None:
                raise AuthError("用户不存在", status_code=404)

            secret = pyotp.random_base32()
            conn.execute(
                "UPDATE users SET pending_totp_secret = ? WHERE id = ?",
                (secret, user_id),
            )

        otpauth_uri = pyotp.TOTP(secret).provisioning_uri(
            name=str(user["username"]),
            issuer_name=self.totp_issuer,
        )
        qr_data_uri = segno.make(otpauth_uri).svg_data_uri(scale=6, dark="#0f172a", light="#ffffff")
        return {
            "secret": secret,
            "otpauth_uri": otpauth_uri,
            "qr_data_uri": qr_data_uri,
        }

    def enable_2fa(self, user_id: int, code: str) -> list[str]:
        clean = _normalize_code(code)
        with self._connect() as conn:
            user = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
            if user is None or not user["pending_totp_secret"]:
                raise AuthError("请先发起 2FA 绑定生成二维码", status_code=400)

            secret = str(user["pending_totp_secret"])
            totp = pyotp.TOTP(secret)
            if not (len(clean) == 6 and clean.isdigit() and totp.verify(clean, valid_window=1)):
                raise AuthError("6 位动态验证码不正确，请确认手机时间已同步", status_code=400)

            current_step = int(time.time() // totp.interval)
            conn.execute(
                """
                UPDATE users
                SET totp_secret = ?, pending_totp_secret = NULL,
                    totp_enabled = 1, last_totp_step = ?
                WHERE id = ?
                """,
                (secret, current_step, user_id),
            )

            conn.execute("DELETE FROM recovery_codes WHERE user_id = ?", (user_id,))
            plain_codes: list[str] = []
            for _ in range(RECOVERY_CODE_COUNT):
                raw = secrets.token_hex(4).upper()
                formatted = f"{raw[:4]}-{raw[4:]}"
                plain_codes.append(formatted)
                conn.execute(
                    "INSERT INTO recovery_codes (user_id, code_hash) VALUES (?, ?)",
                    (user_id, _hash_secret(raw)),
                )

            return plain_codes

    def disable_2fa(self, user_id: int, password: str, code: str) -> None:
        with self._connect() as conn:
            user = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
            if user is None:
                raise AuthError("用户不存在", status_code=404)
            if not _verify_secret(password, user["password_hash"]):
                raise AuthError("当前密码不正确", status_code=401)
            if bool(user["totp_enabled"]) and not self._verify_totp_or_recovery(conn, user, code):
                raise AuthError("2FA 验证码或恢复码不正确", status_code=401)

            conn.execute(
                """
                UPDATE users
                SET totp_secret = NULL, pending_totp_secret = NULL,
                    totp_enabled = 0, last_totp_step = 0
                WHERE id = ?
                """,
                (user_id,),
            )
            conn.execute("DELETE FROM recovery_codes WHERE user_id = ?", (user_id,))

    # === Admin User Management ===

    def list_users(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM users ORDER BY id ASC").fetchall()
        return [self._row_to_user_dict(r) for r in rows]

    def create_user(
        self,
        *,
        username: str,
        password: str,
        role: str = "member",
        display_name: str = "",
    ) -> dict[str, Any]:
        clean_user = username.strip()
        if len(clean_user) < 2:
            raise AuthError("用户名至少 2 个字符", status_code=400)
        if len(password) < 6:
            raise AuthError("密码长度至少 6 位", status_code=400)
        clean_role = role.strip().lower()
        if clean_role not in VALID_ROLES:
            raise AuthError(f"角色必须是 {', '.join(VALID_ROLES)} 之一", status_code=400)

        now_iso = datetime.now(UTC).isoformat()
        with self._connect() as conn:
            dup = conn.execute("SELECT id FROM users WHERE username = ?", (clean_user,)).fetchone()
            if dup is not None:
                raise AuthError(f"用户名 '{clean_user}' 已存在", status_code=409)
            cur = conn.execute(
                """
                INSERT INTO users (username, display_name, role, is_active, password_hash, created_at)
                VALUES (?, ?, ?, 1, ?, ?)
                """,
                (clean_user, display_name.strip(), clean_role, _hash_secret(password), now_iso),
            )
            uid = int(cur.lastrowid or 0)
            row = conn.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()
        return self._row_to_user_dict(row)

    def _active_admin_count(self, conn: sqlite3.Connection, exclude_user_id: int | None = None) -> int:
        if exclude_user_id is not None:
            row = conn.execute(
                "SELECT COUNT(*) AS cnt FROM users WHERE role = 'admin' AND is_active = 1 AND id != ?",
                (exclude_user_id,),
            ).fetchone()
        else:
            row = conn.execute(
                "SELECT COUNT(*) AS cnt FROM users WHERE role = 'admin' AND is_active = 1"
            ).fetchone()
        return int(row["cnt"])

    def update_user(
        self,
        user_id: int,
        *,
        acting_user_id: int,
        display_name: str | None = None,
        role: str | None = None,
        is_active: bool | None = None,
    ) -> dict[str, Any]:
        with self._connect() as conn:
            target = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
            if target is None:
                raise AuthError("用户不存在", status_code=404)

            new_role = role.strip().lower() if role is not None else str(target["role"])
            if new_role not in VALID_ROLES:
                raise AuthError(f"角色必须是 {', '.join(VALID_ROLES)} 之一", status_code=400)

            new_active = bool(is_active) if is_active is not None else bool(target["is_active"])
            new_display = display_name.strip() if display_name is not None else str(target["display_name"] or "")

            if user_id == acting_user_id:
                if not new_active:
                    raise AuthError("不能停用当前正在登录的管理员账户", status_code=400)
                if new_role != "admin":
                    raise AuthError("不能降级当前正在登录的管理员角色", status_code=400)

            if str(target["role"]) == "admin" and (new_role != "admin" or not new_active):
                if self._active_admin_count(conn, exclude_user_id=user_id) == 0:
                    raise AuthError("系统必须至少保留一个活跃的管理员账户", status_code=400)

            conn.execute(
                "UPDATE users SET display_name = ?, role = ?, is_active = ? WHERE id = ?",
                (new_display, new_role, int(new_active), user_id),
            )
            if not new_active:
                conn.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
                conn.execute("DELETE FROM auth_challenges WHERE user_id = ?", (user_id,))

            updated = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        return self._row_to_user_dict(updated)

    def reset_password(self, user_id: int, new_password: str) -> None:
        if len(new_password) < 6:
            raise AuthError("新密码长度至少 6 位", status_code=400)
        with self._connect() as conn:
            target = conn.execute("SELECT id FROM users WHERE id = ?", (user_id,)).fetchone()
            if target is None:
                raise AuthError("用户不存在", status_code=404)
            conn.execute(
                "UPDATE users SET password_hash = ?, failed_attempts = 0, locked_until = NULL WHERE id = ?",
                (_hash_secret(new_password), user_id),
            )
            conn.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))

    def reset_user_2fa(self, user_id: int) -> None:
        with self._connect() as conn:
            target = conn.execute("SELECT id FROM users WHERE id = ?", (user_id,)).fetchone()
            if target is None:
                raise AuthError("用户不存在", status_code=404)
            conn.execute(
                """
                UPDATE users
                SET totp_secret = NULL, pending_totp_secret = NULL,
                    totp_enabled = 0, last_totp_step = 0
                WHERE id = ?
                """,
                (user_id,),
            )
            conn.execute("DELETE FROM recovery_codes WHERE user_id = ?", (user_id,))

    def delete_user(self, user_id: int, *, acting_user_id: int) -> None:
        if user_id == acting_user_id:
            raise AuthError("不能删除当前正在登录的账户", status_code=400)
        with self._connect() as conn:
            target = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
            if target is None:
                raise AuthError("用户不存在", status_code=404)
            if str(target["role"]) == "admin" and self._active_admin_count(conn, exclude_user_id=user_id) == 0:
                raise AuthError("系统必须至少保留一个活跃的管理员账户", status_code=400)
            conn.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
            conn.execute("DELETE FROM auth_challenges WHERE user_id = ?", (user_id,))
            conn.execute("DELETE FROM recovery_codes WHERE user_id = ?", (user_id,))
            conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
