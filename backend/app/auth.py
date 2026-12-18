"""团队认证、密码安全与角色权限控制（v0.12.0，零额外重依赖）。"""
import hashlib
import hmac
import os
import re
import secrets
import sys
import threading
import time
from datetime import datetime, timedelta

from fastapi import Depends, HTTPException, Request

import app.database as db

COOKIE_NAME = 'platform_session'
SESSION_TTL_DAYS = 7
MAX_LOGIN_FAILURES = 5
LOCKOUT_SECONDS = 300

USERNAME_RE = re.compile(r'^[a-z0-9_]{3,32}$')
_rate_lock = threading.Lock()
_login_failures = {}  # (ip, username) -> {'count': int, 'locked_until': float}


def cookie_secure() -> bool:
    return os.environ.get('PLATFORM_COOKIE_SECURE', '').strip() == '1'


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    derived = hashlib.scrypt(password.encode('utf-8'), salt=salt, n=16384, r=8, p=1, dklen=32)
    return f'scrypt$16384$8$1${salt.hex()}${derived.hex()}'


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        parts = str(stored_hash or '').split('$')
        if len(parts) != 6 or parts[0] != 'scrypt':
            return False
        n, r, p = int(parts[1]), int(parts[2]), int(parts[3])
        salt = bytes.fromhex(parts[4])
        expected = bytes.fromhex(parts[5])
        derived = hashlib.scrypt(password.encode('utf-8'), salt=salt, n=n, r=r, p=p, dklen=len(expected))
        return hmac.compare_digest(derived, expected)
    except Exception:
        return False


def validate_username(username: str) -> str:
    value = str(username or '').strip().lower()
    if not USERNAME_RE.match(value):
        raise ValueError('登录账号需为 3~32 位小写字母、数字或下划线')
    return value


def validate_display_name(display_name: str) -> str:
    value = str(display_name or '').strip()
    if not value:
        raise ValueError('展示姓名不能为空')
    if len(value) > 40:
        raise ValueError('展示姓名不能超过 40 个字')
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in value):
        raise ValueError('展示姓名包含不支持的字符')
    return value


def validate_password(password: str) -> str:
    value = str(password or '')
    if len(value) < 8 or len(value) > 72:
        raise ValueError('密码长度需为 8~72 位')
    if not re.search(r'[A-Za-z]', value) or not re.search(r'[0-9]', value):
        raise ValueError('密码须同时包含字母和数字')
    return value


def generate_password(length: int = 12) -> str:
    uppers = 'ABCDEFGHJKLMNPQRSTUVWXYZ'
    lowers = 'abcdefghijkmnopqrstuvwxyz'
    digits = '23456789'
    alphabet = uppers + lowers + digits
    chars = [
        secrets.choice(uppers),
        secrets.choice(lowers),
        secrets.choice(digits),
        *[secrets.choice(alphabet) for _ in range(max(length - 3, 5))],
    ]
    secrets.SystemRandom().shuffle(chars)
    return ''.join(chars)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode('utf-8')).hexdigest()


def sanitize_user(row: dict | None) -> dict | None:
    if not row:
        return None
    return {
        'id': row['id'],
        'username': row['username'],
        'display_name': row['display_name'],
        'role': row['role'],
        'is_active': bool(row['is_active']),
        'must_change_password': bool(row['must_change_password']),
        'last_login_at': row.get('last_login_at') or '',
        'created_at': row.get('created_at') or '',
    }


def client_ip(request: Request) -> str:
    forwarded = request.headers.get('x-forwarded-for', '').split(',')[0].strip()
    if forwarded:
        return forwarded
    return request.client.host if request.client else 'local'


def reset_rate_limit():
    with _rate_lock:
        _login_failures.clear()


def check_rate_limit(ip: str, username: str):
    key = (ip, username.lower())
    now_ts = time.time()
    with _rate_lock:
        entry = _login_failures.get(key)
        if not entry:
            return
        locked_until = entry.get('locked_until', 0.0)
        if locked_until > now_ts:
            remaining = max(1, int(locked_until - now_ts))
            raise HTTPException(
                status_code=429,
                detail={
                    'code': 'TOO_MANY_ATTEMPTS',
                    'message': f'登录失败次数过多，请 {remaining} 秒后重试',
                    'retry_after': remaining,
                },
            )
        if locked_until and locked_until <= now_ts:
            _login_failures.pop(key, None)


def record_login_failure(ip: str, username: str) -> tuple[int, int]:
    """记录登录失败，返回 (剩余尝试次数, 锁定秒数)。"""
    key = (ip, username.lower())
    now_ts = time.time()
    with _rate_lock:
        entry = _login_failures.get(key) or {'count': 0, 'locked_until': 0.0}
        if entry.get('locked_until', 0.0) <= now_ts and entry['count'] >= MAX_LOGIN_FAILURES:
            entry = {'count': 0, 'locked_until': 0.0}
        entry['count'] += 1
        if entry['count'] >= MAX_LOGIN_FAILURES:
            entry['locked_until'] = now_ts + LOCKOUT_SECONDS
            _login_failures[key] = entry
            return 0, LOCKOUT_SECONDS
        _login_failures[key] = entry
        return MAX_LOGIN_FAILURES - entry['count'], 0


def clear_login_failures(ip: str, username: str):
    with _rate_lock:
        _login_failures.pop((ip, username.lower()), None)


def create_session_token(user_id: int) -> tuple[str, str]:
    token = secrets.token_urlsafe(32)
    expires_at = (datetime.now() + timedelta(days=SESSION_TTL_DAYS)).isoformat(timespec='seconds')
    db.create_session(hash_token(token), user_id, expires_at)
    return token, expires_at


def set_session_cookie(response, token: str):
    response.set_cookie(
        key=COOKIE_NAME,
        value=token,
        max_age=SESSION_TTL_DAYS * 86400,
        httponly=True,
        samesite='lax',
        secure=cookie_secure(),
        path='/',
    )


def clear_session_cookie(response):
    response.delete_cookie(key=COOKIE_NAME, path='/')


def ensure_default_admin() -> dict | None:
    """首次启动且 users 表为空时，自动初始化超级管理员账号。"""
    if db.user_count() > 0:
        return None
    username = os.environ.get('PLATFORM_ADMIN_USER', 'admin').strip().lower() or 'admin'
    display_name = os.environ.get('PLATFORM_ADMIN_NAME', '超级管理员').strip() or '超级管理员'
    env_password = os.environ.get('PLATFORM_ADMIN_PASSWORD', '').strip()
    generated = not bool(env_password)
    password = env_password or generate_password(12)
    user = db.create_user(
        username=username,
        display_name=display_name,
        password_hash=hash_password(password),
        role='admin',
        is_active=1,
        must_change_password=1,
    )
    if generated:
        print(
            f'\n[auth] 已自动初始化超级管理员账号: {username} / 初始密码: {password} （首次登录请立即修改密码）\n',
            file=sys.stderr,
            flush=True,
        )
    else:
        print(f'[auth] 已按环境变量初始化超级管理员账号: {username}', file=sys.stderr, flush=True)
    return {'user': sanitize_user(user), 'initial_password': password}


def get_optional_user(request: Request) -> dict | None:
    token = request.cookies.get(COOKIE_NAME)
    if not token:
        return None
    row = db.get_session_with_user(hash_token(token))
    if not row:
        return None
    try:
        if datetime.fromisoformat(row['expires_at']) <= datetime.now():
            db.delete_session(hash_token(token))
            return None
    except Exception:
        return None
    if not row['is_active']:
        db.delete_session(hash_token(token))
        return None
    return sanitize_user(row)


def require_user_allow_pw_change(request: Request) -> dict:
    user = get_optional_user(request)
    if not user:
        raise HTTPException(status_code=401, detail='请先登录')
    return user


def require_user(request: Request) -> dict:
    user = require_user_allow_pw_change(request)
    if user['must_change_password']:
        raise HTTPException(
            status_code=403,
            detail={'code': 'PASSWORD_CHANGE_REQUIRED', 'message': '首次登录请先修改密码'},
        )
    return user


def require_admin(user: dict = Depends(require_user)) -> dict:
    if user['role'] != 'admin':
        raise HTTPException(status_code=403, detail='需要超级管理员权限')
    return user


def can_maintain_module(user: dict, module: dict) -> bool:
    if not user or not module:
        return False
    if user['role'] == 'admin':
        return True
    keeper = str(module.get('keeper') or '').strip()
    return bool(keeper) and keeper == user['display_name']
