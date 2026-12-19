"""SQLite 存储层：模块元数据 + 版本 + 更新日志。"""
import sqlite3, os, json, threading
from datetime import datetime

DB_PATH = os.path.join(os.path.dirname(__file__), '..', 'data', 'platform.db')
_lock = threading.Lock()

SCHEMA_MODULES = """
CREATE TABLE IF NOT EXISTS modules (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source TEXT NOT NULL DEFAULT 'local', -- 模块库来源：local / cloud
    name TEXT NOT NULL,                   -- 模块名称（H1 大章）
    category TEXT,                        -- 分类
    file TEXT,                            -- 模块文件（.docx）
    size_kb REAL,                         -- 大小 KB
    words INTEGER,                        -- 字数
    images INTEGER,                       -- 图片数
    tables INTEGER,                       -- 表格数
    keeper TEXT DEFAULT '',               -- 维护人
    updated_at TEXT,                      -- 更新日期
    summary TEXT DEFAULT '',              -- 概要
    sort_order INTEGER DEFAULT 9999,       -- 模板章节顺序
    match_title TEXT DEFAULT '',           -- 对应的模板章节标题
    active_version TEXT DEFAULT 'v1',      -- 当前生效版本
    created_at TEXT NOT NULL,
    UNIQUE(source, name)
);
"""

SCHEMA_OTHER = """
CREATE TABLE IF NOT EXISTS versions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    module_id INTEGER NOT NULL REFERENCES modules(id),
    version TEXT NOT NULL,                -- 版本号
    updated_at TEXT NOT NULL,             -- 更新时间
    keeper TEXT DEFAULT '',
    log TEXT DEFAULT '',                 -- 更新日志
    file TEXT DEFAULT ''                 -- 该版本对应的模块文件
);
CREATE TABLE IF NOT EXISTS change_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    module_id INTEGER,
    action TEXT NOT NULL,                 -- create / update
    detail TEXT DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT UNIQUE NOT NULL,        -- 登录账号（小写字母/数字/下划线，3~32位）
    display_name TEXT UNIQUE NOT NULL,    -- 展示姓名（与模块 keeper 对齐）
    password_hash TEXT NOT NULL,          -- scrypt 密码哈希
    role TEXT NOT NULL DEFAULT 'member',  -- 'admin' | 'member'
    is_active INTEGER NOT NULL DEFAULT 1, -- 1启用 / 0停用
    must_change_password INTEGER NOT NULL DEFAULT 1,
    last_login_at TEXT DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,          -- session token 的 sha256
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    expires_at TEXT NOT NULL,             -- ISO 过期时间
    created_at TEXT NOT NULL
);
"""

def get_conn():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=5.0)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA busy_timeout=5000")
        conn.execute("PRAGMA journal_mode=WAL")
    except sqlite3.Error:
        pass
    return conn

def _repair_versions_fk(conn):
    """自愈历史 v0.8.0 迁移遗留的 versions 外键指向 modules_legacy 的缺陷。"""
    row = conn.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='versions'").fetchone()
    if not row or 'modules_legacy' not in (row[0] or ''):
        return
    conn.commit()
    conn.execute("PRAGMA foreign_keys=OFF")
    try:
        conn.execute("""
            CREATE TABLE versions_fixed (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                module_id INTEGER NOT NULL REFERENCES modules(id),
                version TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                keeper TEXT DEFAULT '',
                log TEXT DEFAULT '',
                file TEXT DEFAULT ''
            )
        """)
        conn.execute("""
            INSERT INTO versions_fixed(id, module_id, version, updated_at, keeper, log, file)
            SELECT id, module_id, version, updated_at, keeper, log, file FROM versions
        """)
        conn.execute("DROP TABLE versions")
        conn.execute("ALTER TABLE versions_fixed RENAME TO versions")
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.execute("PRAGMA foreign_keys=ON")


def init_db():
    conn = get_conn()
    cols = {row[1] for row in conn.execute('PRAGMA table_info(modules)').fetchall()}
    if not cols:
        conn.executescript(SCHEMA_MODULES)
    elif 'source' not in cols:
        # 迁移旧库：modules 增加 source 维度，(source, name) 唯一；沿用原 id 保证版本/日志外键不丢
        conn.commit()
        conn.execute("PRAGMA foreign_keys=OFF")
        conn.execute("PRAGMA legacy_alter_table=ON")
        try:
            conn.execute('ALTER TABLE modules RENAME TO modules_legacy')
            conn.executescript(SCHEMA_MODULES)
            legacy_cols = {row[1] for row in conn.execute('PRAGMA table_info(modules_legacy)').fetchall()}
            common = ['name', 'category', 'file', 'size_kb', 'words', 'images', 'tables',
                      'keeper', 'updated_at', 'summary']
            if 'sort_order' in legacy_cols:
                common.append('sort_order')
            base = ['id'] + common
            match_title_expr = 'match_title' if 'match_title' in legacy_cols else "''"
            active_version_expr = 'active_version' if 'active_version' in legacy_cols else "'v1'"
            conn.execute(f"INSERT INTO modules({', '.join(base)}, source, match_title, active_version, created_at) "
                         f"SELECT {', '.join(base)}, 'local', "
                         f"{match_title_expr}, {active_version_expr}, created_at "
                         f"FROM modules_legacy")
            conn.execute('DROP TABLE modules_legacy')
            conn.commit()
        finally:
            conn.execute("PRAGMA legacy_alter_table=OFF")
            conn.execute("PRAGMA foreign_keys=ON")
    else:
        conn.executescript(SCHEMA_MODULES)
    conn.executescript(SCHEMA_OTHER)
    _repair_versions_fk(conn)
    cols = {row[1] for row in conn.execute('PRAGMA table_info(modules)').fetchall()}
    if 'match_title' not in cols:
        conn.execute("ALTER TABLE modules ADD COLUMN match_title TEXT DEFAULT ''")
    if 'active_version' not in cols:
        conn.execute("ALTER TABLE modules ADD COLUMN active_version TEXT DEFAULT 'v1'")
    conn.commit(); conn.close()

def now():
    return datetime.now().strftime('%Y-%m-%d %H:%M')

def upsert_module(rec, source='local'):
    """从 manifest 记录入库；存在则更新元数据，不存在则新建并写初始版本。"""
    with _lock:
        conn = get_conn()
        try:
            row = conn.execute('SELECT id FROM modules WHERE source=? AND name=?', (source, rec['name'])).fetchone()
            if row:
                conn.execute('''UPDATE modules SET category=?, file=?, size_kb=?, words=?,
                                images=?, tables=?, keeper=?, updated_at=?, summary=?
                                WHERE id=?''',
                             (rec.get('category',''), rec.get('file',''), rec.get('size_kb',0),
                              rec.get('words',0), rec.get('images',0), rec.get('tables',0),
                              rec.get('keeper',''), rec.get('updated_at',''), rec.get('summary',''),
                              row['id']))
                mid = row['id']
            else:
                cur = conn.execute('''INSERT INTO modules(source, name, category, file, size_kb, words, images,
                                    tables, keeper, updated_at, summary, created_at)
                                     VALUES (?,?,?,?,?,?,?,?,?,?,?,?)''',
                                  (source, rec['name'], rec.get('category',''), rec.get('file',''),
                                   rec.get('size_kb',0), rec.get('words',0), rec.get('images',0),
                                   rec.get('tables',0), rec.get('keeper',''), rec.get('updated_at',''),
                                   rec.get('summary',''), now()))
                mid = cur.lastrowid
                conn.execute('''INSERT INTO versions(module_id, version, updated_at, keeper, log, file)
                               VALUES (?,?,?,?,?,?)''',
                             (mid, 'v1', rec.get('updated_at',''), rec.get('keeper',''),
                              rec.get('log','初始入库'), rec.get('file','')))
                conn.execute('INSERT INTO change_logs(module_id, action, detail, created_at) VALUES (?,?,?,?)',
                             (mid, 'create', f"模块 <{rec['name']}> 初始入库", now()))
            conn.commit()
            return mid
        finally:
            conn.close()

def seed_from_manifest(manifest_path, source='local'):
    """从 manifest.json 批量入库（幂等）。"""
    data = json.load(open(manifest_path, encoding='utf-8'))
    mids = []
    for x in data:
        mid = upsert_module({
            'name': x.get('模块名称'), 'category': x.get('分类'), 'file': x.get('文件'),
            'size_kb': x.get('大小KB', 0), 'words': x.get('字数', 0), 'images': x.get('图片', 0),
            'tables': x.get('表格', 0), 'keeper': x.get('维护人',''), 'updated_at': x.get('更新日期',''),
            'summary': x.get('概要',''), 'log': x.get('更新日志',''),
        }, source)
        mids.append(mid)
    return mids

def sync_modules(records, source='local'):
    """以目录扫描结果为准同步 modules；新增/更新/移除均在单事务内完成。"""
    if not records:
        return {'added': 0, 'updated': 0, 'removed': 0}
    with _lock:
        conn = get_conn()
        try:
            rows = conn.execute('SELECT * FROM modules WHERE source=? ORDER BY id', (source,)).fetchall()
            existing = {row['name']: dict(row) for row in rows}
            seen = set()
            added = updated = removed = 0
            for rec in records:
                name = rec.get('模块名称')
                if not name:
                    continue
                seen.add(name)
                values = (
                    rec.get('分类', ''), rec.get('文件', ''), rec.get('大小KB', 0),
                    rec.get('字数', 0), rec.get('图片', 0), rec.get('表格', 0),
                    rec.get('维护人', ''), rec.get('更新日期', ''), rec.get('概要', ''),
                    int(rec.get('排序', 9999)), rec.get('匹配标题') or name,
                )
                old = existing.get(name)
                if old:
                    old_values = (
                        old.get('category') or '', old.get('file') or '', old.get('size_kb') or 0,
                        old.get('words') or 0, old.get('images') or 0, old.get('tables') or 0,
                        old.get('keeper') or '', old.get('updated_at') or '', old.get('summary') or '',
                        old.get('sort_order') if old.get('sort_order') is not None else 9999,
                        old.get('match_title') or '',
                    )
                    if old_values != values:
                        conn.execute('''UPDATE modules SET category=?, file=?, size_kb=?, words=?,
                                        images=?, tables=?, keeper=?, updated_at=?, summary=?,
                                        sort_order=?, match_title=?
                                        WHERE id=?''', values + (old['id'],))
                        updated += 1
                    continue
                cur = conn.execute('''INSERT INTO modules(source, name, category, file, size_kb, words, images,
                                    tables, keeper, updated_at, summary, sort_order, match_title, created_at)
                                     VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
                                   (source, name) + values + (now(),))
                conn.execute('''INSERT INTO versions(module_id, version, updated_at, keeper, log, file)
                               VALUES (?,?,?,?,?,?)''',
                             (cur.lastrowid, 'v1', rec.get('更新日期', ''), rec.get('维护人', ''),
                              '目录扫描自动入库', rec.get('文件', '')))
                conn.execute('INSERT INTO change_logs(module_id, action, detail, created_at) VALUES (?,?,?,?)',
                             (cur.lastrowid, 'create', f"模块 <{name}> 从模块库目录自动入库", now()))
                added += 1
            for name, old in existing.items():
                if name in seen:
                    continue
                conn.execute('DELETE FROM versions WHERE module_id=?', (old['id'],))
                conn.execute('DELETE FROM change_logs WHERE module_id=?', (old['id'],))
                conn.execute('DELETE FROM modules WHERE id=?', (old['id'],))
                removed += 1
            conn.commit()
            return {'added': added, 'updated': updated, 'removed': removed}
        finally:
            conn.close()

def all_modules(source='local'):
    conn = get_conn()
    rows = conn.execute('SELECT * FROM modules WHERE source=? ORDER BY sort_order, id', (source,)).fetchall()
    conn.close()
    return [dict(r) for r in rows]

def mark_module_created(name, source='local', keeper='', file='', log='手动新增模块并上传文件'):
    """补充手动新增模块的初始版本说明与创建日志。"""
    with _lock:
        conn = get_conn()
        try:
            row = conn.execute('SELECT id FROM modules WHERE source=? AND name=?', (source, name)).fetchone()
            if not row:
                return 'not_found'
            now_text = now()
            conn.execute("UPDATE versions SET updated_at=?, keeper=?, log=?, file=? WHERE module_id=? AND version='v1'",
                         (now_text, keeper, log, file, row['id']))
            conn.execute("UPDATE change_logs SET detail=?, created_at=? WHERE module_id=? AND action='create'",
                         (f'手动新增模块 <{name}>：上传 {file}', now_text, row['id']))
            conn.commit()
            return 'ok'
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

def delete_module(name, source='local'):
    """从 SQLite 删除模块及其版本/日志，返回被删除的模块记录；不存在返回 None。"""
    with _lock:
        conn = get_conn()
        try:
            row = conn.execute('SELECT * FROM modules WHERE source=? AND name=?', (source, name)).fetchone()
            if not row:
                return None
            record = dict(row)
            conn.execute('DELETE FROM versions WHERE module_id=?', (row['id'],))
            conn.execute('DELETE FROM change_logs WHERE module_id=?', (row['id'],))
            conn.execute('DELETE FROM modules WHERE id=?', (row['id'],))
            conn.commit()
            return record
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

def module_detail(name, source='local'):
    conn = get_conn()
    row = conn.execute('SELECT * FROM modules WHERE source=? AND name=?', (source, name)).fetchone()
    if not row:
        conn.close(); return None
    vers = conn.execute('SELECT * FROM versions WHERE module_id=? ORDER BY id DESC', (row['id'],)).fetchall()
    logs = conn.execute('SELECT * FROM change_logs WHERE module_id=? ORDER BY id DESC LIMIT 50', (row['id'],)).fetchall()
    conn.close()
    versions = []
    for item in vers:
        version = dict(item)
        version['active'] = version['version'] == (row['active_version'] or 'v1')
        versions.append(version)
    return {'module': dict(row), 'versions': versions, 'logs': [dict(l) for l in logs]}

def rename_module(old_name, new_name, source='local'):
    """修改模块显示名称；保留模块 ID、版本历史和文件关联。"""
    with _lock:
        conn = get_conn()
        try:
            row = conn.execute('SELECT * FROM modules WHERE source=? AND name=?', (source, old_name)).fetchone()
            if not row:
                return 'not_found'
            if old_name == new_name:
                return 'unchanged'
            if conn.execute('SELECT 1 FROM modules WHERE source=? AND name=?', (source, new_name)).fetchone():
                return 'exists'
            conn.execute('UPDATE modules SET name=?, updated_at=? WHERE id=?', (new_name, now(), row['id']))
            conn.execute('INSERT INTO change_logs(module_id, action, detail, created_at) VALUES (?,?,?,?)',
                         (row['id'], 'rename', f'模块重命名：{old_name} → {new_name}', now()))
            conn.commit()
            return 'ok'
        finally:
            conn.close()

def update_module_meta(name, source='local', updates=None):
    """更新模块元数据（分类/维护人/概要/匹配标题），并写入更新日志。"""
    updates = updates or {}
    fields = [('category', '分类'), ('keeper', '维护人'), ('summary', '概要'), ('match_title', '匹配标题')]
    with _lock:
        conn = get_conn()
        try:
            row = conn.execute('SELECT * FROM modules WHERE source=? AND name=?', (source, name)).fetchone()
            if not row:
                return 'not_found'
            sets = []
            values = []
            changes = []
            for col, label in fields:
                if col not in updates:
                    continue
                new_value = str(updates[col] or '')
                old_value = str(row[col] or '')
                if new_value == old_value:
                    continue
                sets.append(f'{col}=?')
                values.append(new_value)
                changes.append(f"{label} {old_value[:24] or '（空）'} → {new_value[:24] or '（空）'}")
            if not sets:
                return 'unchanged'
            conn.execute(f"UPDATE modules SET {', '.join(sets)} WHERE id=?", values + [row['id']])
            conn.execute('INSERT INTO change_logs(module_id, action, detail, created_at) VALUES (?,?,?,?)',
                         (row['id'], 'meta', '模块信息修改：' + '；'.join(changes), now()))
            conn.commit()
            return 'ok'
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

def record_module_upload(module_id, version, keeper, log, file):
    """记录一次真实文件上传并切换当前生效版本。"""
    with _lock:
        conn = get_conn()
        try:
            row = conn.execute('SELECT * FROM modules WHERE id=?', (module_id,)).fetchone()
            if not row:
                return 'not_found'
            if conn.execute('SELECT 1 FROM versions WHERE module_id=? AND version=?',
                            (module_id, version)).fetchone():
                return 'duplicate'
            now_text = now()
            effective_keeper = keeper.strip() or row['keeper'] or ''
            conn.execute('INSERT INTO versions(module_id, version, updated_at, keeper, log, file) VALUES (?,?,?,?,?,?)',
                         (module_id, version, now_text, effective_keeper, log, file))
            conn.execute('''UPDATE modules SET keeper=?, updated_at=?, active_version=?, file=?
                            WHERE id=?''', (effective_keeper, now_text, version, file, module_id))
            conn.execute('INSERT INTO change_logs(module_id, action, detail, created_at) VALUES (?,?,?,?)',
                         (module_id, 'upload', f"{effective_keeper or '维护人'} 上传 {version} 并覆盖当前文件：{log}", now_text))
            conn.commit()
            return 'ok'
        finally:
            conn.close()

def record_module_rollback(module_id, previous_version, current_version, keeper, updated_at, file):
    """记录一键回滚，并将当前生效版本切回上一版。"""
    with _lock:
        conn = get_conn()
        try:
            row = conn.execute('SELECT id FROM modules WHERE id=?', (module_id,)).fetchone()
            if not row:
                return 'not_found'
            now_text = now()
            conn.execute('''UPDATE modules SET active_version=?, keeper=?, updated_at=?, file=?
                            WHERE id=?''', (previous_version, keeper or '', updated_at or now_text, file, module_id))
            conn.execute('INSERT INTO change_logs(module_id, action, detail, created_at) VALUES (?,?,?,?)',
                         (module_id, 'rollback', f'一键回滚：{current_version} → {previous_version}，已恢复上一版模块文件', now_text))
            conn.commit()
            return 'ok'
        finally:
            conn.close()

def add_version(name, version, keeper, log, file='', source='local'):
    """新增一个版本 + 写入更新日志，并同步模块维护人/更新日期。"""
    with _lock:
        conn = get_conn()
        try:
            row = conn.execute('SELECT id FROM modules WHERE source=? AND name=?', (source, name)).fetchone()
            if not row:
                conn.close(); raise KeyError(name)
            conn.execute('INSERT INTO versions(module_id, version, updated_at, keeper, log, file) VALUES (?,?,?,?,?,?)',
                         (row['id'], version, now(), keeper, log, file))
            if keeper:
                conn.execute('UPDATE modules SET keeper=?, updated_at=? WHERE id=?', (keeper, now(), row['id']))
            conn.execute('INSERT INTO change_logs(module_id, action, detail, created_at) VALUES (?,?,?,?)',
                         (row['id'], 'update', f"{keeper} 提交 {version}: {log}", now()))
            conn.commit()
            return row['id']
        finally:
            conn.close()

def user_count():
    conn = get_conn()
    try:
        return conn.execute('SELECT COUNT(*) FROM users').fetchone()[0]
    finally:
        conn.close()


def count_active_admins():
    conn = get_conn()
    try:
        return conn.execute("SELECT COUNT(*) FROM users WHERE role='admin' AND is_active=1").fetchone()[0]
    finally:
        conn.close()


def get_user_by_id(user_id):
    conn = get_conn()
    try:
        row = conn.execute('SELECT * FROM users WHERE id=?', (user_id,)).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def get_user_by_username(username):
    conn = get_conn()
    try:
        row = conn.execute('SELECT * FROM users WHERE username=?', (str(username or '').strip().lower(),)).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def get_user_by_display_name(display_name):
    conn = get_conn()
    try:
        row = conn.execute('SELECT * FROM users WHERE display_name=?', (str(display_name or '').strip(),)).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def list_users():
    conn = get_conn()
    try:
        rows = conn.execute(
            "SELECT * FROM users ORDER BY CASE role WHEN 'admin' THEN 0 ELSE 1 END, is_active DESC, id ASC"
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def create_user(username, display_name, password_hash, role='member', is_active=1, must_change_password=1):
    with _lock:
        conn = get_conn()
        try:
            cur = conn.execute(
                '''INSERT INTO users(username, display_name, password_hash, role, is_active, must_change_password, created_at)
                   VALUES (?,?,?,?,?,?,?)''',
                (username, display_name, password_hash, role, int(bool(is_active)), int(bool(must_change_password)), now()),
            )
            conn.commit()
            row = conn.execute('SELECT * FROM users WHERE id=?', (cur.lastrowid,)).fetchone()
            return dict(row)
        finally:
            conn.close()


def update_user(user_id, updates):
    allowed = ('display_name', 'role', 'is_active', 'must_change_password')
    sets = []
    values = []
    for col in allowed:
        if col not in updates:
            continue
        val = updates[col]
        if col in ('is_active', 'must_change_password'):
            val = int(bool(val))
        sets.append(f'{col}=?')
        values.append(val)
    if not sets:
        return get_user_by_id(user_id)
    with _lock:
        conn = get_conn()
        try:
            conn.execute(f"UPDATE users SET {', '.join(sets)} WHERE id=?", values + [user_id])
            conn.commit()
            row = conn.execute('SELECT * FROM users WHERE id=?', (user_id,)).fetchone()
            return dict(row) if row else None
        finally:
            conn.close()


def update_user_password(user_id, password_hash, must_change_password=0):
    with _lock:
        conn = get_conn()
        try:
            conn.execute(
                'UPDATE users SET password_hash=?, must_change_password=? WHERE id=?',
                (password_hash, int(bool(must_change_password)), user_id),
            )
            conn.commit()
            row = conn.execute('SELECT * FROM users WHERE id=?', (user_id,)).fetchone()
            return dict(row) if row else None
        finally:
            conn.close()


def update_last_login(user_id):
    with _lock:
        conn = get_conn()
        try:
            conn.execute('UPDATE users SET last_login_at=? WHERE id=?', (now(), user_id))
            conn.commit()
        finally:
            conn.close()


def create_session(token_hash, user_id, expires_at):
    with _lock:
        conn = get_conn()
        try:
            conn.execute(
                'INSERT OR REPLACE INTO sessions(token_hash, user_id, expires_at, created_at) VALUES (?,?,?,?)',
                (token_hash, user_id, expires_at, now()),
            )
            conn.commit()
        finally:
            conn.close()


def get_session_with_user(token_hash):
    conn = get_conn()
    try:
        row = conn.execute(
            '''SELECT s.token_hash, s.expires_at, u.*
               FROM sessions s
               JOIN users u ON u.id = s.user_id
               WHERE s.token_hash=?''',
            (token_hash,),
        ).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def delete_session(token_hash):
    with _lock:
        conn = get_conn()
        try:
            conn.execute('DELETE FROM sessions WHERE token_hash=?', (token_hash,))
            conn.commit()
        finally:
            conn.close()


def delete_user_sessions(user_id):
    with _lock:
        conn = get_conn()
        try:
            conn.execute('DELETE FROM sessions WHERE user_id=?', (user_id,))
            conn.commit()
        finally:
            conn.close()


if __name__ == '__main__':
    init_db()
    n = seed_from_manifest(os.path.join(os.path.dirname(__file__), '..', '..', '模块库_demo', 'manifest.json'))
    print(f'已入库模块: {len(n)} -> {DB_PATH}')
