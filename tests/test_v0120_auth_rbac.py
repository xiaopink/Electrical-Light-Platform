"""v0.12.0 团队认证、角色权限控制、模块转交与任务归属回归测试。"""
import asyncio
from http.cookies import SimpleCookie
import io
import json
import os
import pathlib
import sys
import tempfile
import unittest
from urllib.parse import urlsplit
import zipfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
BACKEND = ROOT / 'backend'
for p in (str(ROOT), str(BACKEND)):
    if p not in sys.path:
        sys.path.insert(0, p)

import app.auth as auth  # noqa: E402
import app.database as db  # noqa: E402
import app.filljobs as filljobs  # noqa: E402
import app.main as main_mod  # noqa: E402
import app.sources as sources_cfg  # noqa: E402


class _ASGIResponse:
    def __init__(self, status_code: int, raw_headers: list[tuple[bytes, bytes]], body: bytes):
        self.status_code = status_code
        self.raw_headers = raw_headers
        self.headers = {}
        self.set_cookies = []
        for k, v in raw_headers:
            ks = k.decode('latin-1').lower()
            vs = v.decode('latin-1')
            if ks == 'set-cookie':
                self.set_cookies.append(vs)
                self.headers[ks] = f'{self.headers[ks]}, {vs}' if ks in self.headers else vs
            else:
                self.headers[ks] = vs
        self.content = body

    def json(self):
        return json.loads(self.content.decode('utf-8'))


class TestClient:
    """零依赖 ASGI 内存测试客户端（不依赖 httpx）。"""

    def __init__(self, asgi_app):
        self.app = asgi_app
        self.cookies: dict[str, str] = {}

    def request(self, method: str, url: str, json_body=None, content: bytes = b'', headers: dict | None = None):
        parsed = urlsplit(url)
        req_headers = {k.lower(): v for k, v in (headers or {}).items()}
        body = content
        if json_body is not None:
            body = json.dumps(json_body, ensure_ascii=False).encode('utf-8')
            req_headers.setdefault('content-type', 'application/json')
        if self.cookies:
            cookie_str = '; '.join(f'{k}={v}' for k, v in self.cookies.items())
            req_headers['cookie'] = cookie_str
        raw_headers = [(k.encode('latin-1'), v.encode('latin-1')) for k, v in req_headers.items()]
        scope = {
            'type': 'http',
            'asgi': {'version': '3.0'},
            'http_version': '1.1',
            'method': method.upper(),
            'scheme': 'http',
            'path': parsed.path,
            'raw_path': parsed.path.encode('utf-8'),
            'query_string': parsed.query.encode('utf-8'),
            'headers': raw_headers,
            'client': ('127.0.0.1', 50000),
            'server': ('testserver', 80),
        }

        async def _run():
            sent = False
            status_code = 500
            resp_headers = []
            chunks = []

            async def receive():
                nonlocal sent
                if not sent:
                    sent = True
                    return {'type': 'http.request', 'body': body, 'more_body': False}
                return {'type': 'http.disconnect'}

            async def send(message):
                nonlocal status_code, resp_headers
                if message['type'] == 'http.response.start':
                    status_code = message['status']
                    resp_headers = message.get('headers', [])
                elif message['type'] == 'http.response.body':
                    chunks.append(message.get('body', b''))

            await self.app(scope, receive, send)
            return _ASGIResponse(status_code, resp_headers, b''.join(chunks))

        resp = asyncio.run(_run())
        for sc in resp.set_cookies:
            jar = SimpleCookie()
            jar.load(sc)
            for name, morsel in jar.items():
                if morsel['max-age'] == '0' or morsel.value == '':
                    self.cookies.pop(name, None)
                else:
                    self.cookies[name] = morsel.value
        return resp

    def get(self, url: str, **kw):
        return self.request('GET', url, **kw)

    def post(self, url: str, json=None, content: bytes = b'', **kw):
        return self.request('POST', url, json_body=json, content=content, **kw)

    def patch(self, url: str, json=None, **kw):
        return self.request('PATCH', url, json_body=json, **kw)

    def delete(self, url: str, **kw):
        return self.request('DELETE', url, **kw)


def _make_docx_bytes(title: str, body: str = '测试正文内容') -> bytes:
    """生成最小合法 .docx 字节流（符合 OOXML 结构，可被 python-docx 解析）。"""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            '[Content_Types].xml',
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/word/document.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
            '</Types>',
        )
        zf.writestr(
            '_rels/.rels',
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
            'Target="word/document.xml"/>'
            '</Relationships>',
        )
        zf.writestr(
            'word/document.xml',
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            '<w:body>'
            f'<w:p><w:r><w:t>{title}</w:t></w:r></w:p>'
            f'<w:p><w:r><w:t>{body}</w:t></w:r></w:p>'
            '</w:body></w:document>',
        )
    return buf.getvalue()


class AuthRbacTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = pathlib.Path(self.tmp.name)
        self.db_path = root / 'test_platform.db'
        self.local_dir = root / 'modules_local'
        self.local_backup = root / 'backup_local'
        self.cloud_dir = root / 'modules_cloud'
        self.cloud_backup = root / 'backup_cloud'
        self.jobs_file = root / 'jobs.json'
        self.local_dir.mkdir()
        self.local_backup.mkdir()
        self.cloud_dir.mkdir()
        self.cloud_backup.mkdir()

        # 准备两个测试模块：一个归属周帅，一个归属王晓健
        (self.local_dir / '系统总体方案.docx').write_bytes(_make_docx_bytes('系统总体方案', '初始版本正文'))
        (self.local_dir / '项目管理方案.docx').write_bytes(_make_docx_bytes('项目管理方案', '项目管理初始正文'))
        manifest = [
            {
                '模块名称': '系统总体方案',
                '文件': '系统总体方案.docx',
                '分类': '技术方案',
                '维护人': '周帅',
                '概要': '初始概要',
                '匹配标题': '系统总体方案',
            },
            {
                '模块名称': '项目管理方案',
                '文件': '项目管理方案.docx',
                '分类': '项目管理',
                '维护人': '王晓健',
                '概要': '管理概要',
                '匹配标题': '项目管理方案',
            },
        ]
        (self.local_dir / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')

        # 隔离数据库、来源、任务文件与环境变量
        self._orig_db_path = db.DB_PATH
        self._orig_resolve = sources_cfg.resolve
        self._orig_resolve_or_default = sources_cfg.resolve_or_default
        self._orig_all_sources = sources_cfg.all_sources
        self._orig_default_source_id = sources_cfg.default_source_id
        self._orig_jobs_path = filljobs.JOBS_PATH
        self._orig_jobs_dict = dict(filljobs._jobs or {})
        self._orig_env = {
            k: os.environ.get(k)
            for k in ('PLATFORM_ADMIN_USER', 'PLATFORM_ADMIN_PASSWORD', 'PLATFORM_ADMIN_NAME')
        }

        db.DB_PATH = str(self.db_path)
        filljobs.JOBS_PATH = str(self.jobs_file)
        filljobs._jobs = {}

        self._sources = [
            {'id': 'local', 'name': '本地模块库', 'type': 'local', 'dir': str(self.local_dir), 'backup': str(self.local_backup), 'available': True},
            {'id': 'cloud', 'name': '网盘模块库', 'type': 'cloud', 'dir': str(self.cloud_dir), 'backup': str(self.cloud_backup), 'available': True},
        ]
        sources_cfg.all_sources = lambda: [dict(s) for s in self._sources]
        sources_cfg.default_source_id = lambda: 'local'
        sources_cfg.resolve = lambda sid=None: next((dict(s) for s in self._sources if s['id'] == (sid or 'local')), None)
        sources_cfg.resolve_or_default = lambda sid=None: sources_cfg.resolve(sid) or dict(self._sources[0])

        os.environ['PLATFORM_ADMIN_USER'] = 'admin'
        os.environ['PLATFORM_ADMIN_PASSWORD'] = 'AdminInit123'
        os.environ['PLATFORM_ADMIN_NAME'] = '超级管理员'
        auth.reset_rate_limit()

        db.init_db()
        auth.ensure_default_admin()
        main_mod._sync_modules_from_directory('local')

    def tearDown(self):
        db.DB_PATH = self._orig_db_path
        sources_cfg.resolve = self._orig_resolve
        sources_cfg.resolve_or_default = self._orig_resolve_or_default
        sources_cfg.all_sources = self._orig_all_sources
        sources_cfg.default_source_id = self._orig_default_source_id
        filljobs.JOBS_PATH = self._orig_jobs_path
        filljobs._jobs = dict(self._orig_jobs_dict)
        for k, v in self._orig_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        auth.reset_rate_limit()
        self.tmp.cleanup()

    def _login(self, client: TestClient, username: str, password: str):
        return client.post('/api/auth/login', json={'username': username, 'password': password})

    def _setup_admin_client(self) -> TestClient:
        c = TestClient(main_mod.app)
        r = self._login(c, 'admin', 'AdminInit123')
        self.assertEqual(r.status_code, 200)
        # 首次登录强制改密
        r2 = c.post('/api/auth/password', json={'new_password': 'AdminNew1234'})
        self.assertEqual(r2.status_code, 200)
        self.assertFalse(r2.json()['user']['must_change_password'])
        return c

    def test_unauthenticated_access_and_health(self):
        client = TestClient(main_mod.app)
        h = client.get('/api/health')
        self.assertEqual(h.status_code, 200)
        self.assertEqual(h.json(), {'status': 'ok'})

        for method, url in (
            ('GET', '/api/modules'),
            ('GET', '/api/fill/history'),
            ('GET', '/api/admin/users'),
            ('GET', '/api/sources'),
        ):
            r = client.request(method, url)
            self.assertEqual(r.status_code, 401, f'{method} {url} should be 401')

    def test_login_rate_limit_and_force_password_change(self):
        client = TestClient(main_mod.app)
        for i in range(4):
            r = self._login(client, 'admin', f'WrongPass{i}')
            self.assertEqual(r.status_code, 401)
        r5 = self._login(client, 'admin', 'WrongPass4')
        self.assertEqual(r5.status_code, 429)
        self.assertGreater(r5.json()['detail']['retry_after'], 0)

        # 锁定期间即使输入正确密码也被拒绝
        r_blocked = self._login(client, 'admin', 'AdminInit123')
        self.assertEqual(r_blocked.status_code, 429)

        # 重置限频后登录
        auth.reset_rate_limit()
        ok = self._login(client, 'admin', 'AdminInit123')
        self.assertEqual(ok.status_code, 200)
        set_cookie = ok.headers.get('set-cookie', '').lower()
        self.assertIn('platform_session=', set_cookie)
        self.assertIn('httponly', set_cookie)
        self.assertIn('samesite=lax', set_cookie)
        old_token = client.cookies.get(auth.COOKIE_NAME)

        # must_change_password=1 时拦截业务接口
        blocked = client.get('/api/modules')
        self.assertEqual(blocked.status_code, 403)
        self.assertEqual(blocked.json()['detail']['code'], 'PASSWORD_CHANGE_REQUIRED')

        # 改密后放行，且旧会话失效
        pw = client.post('/api/auth/password', json={'new_password': 'AdminSafe2026'})
        self.assertEqual(pw.status_code, 200)
        self.assertEqual(client.get('/api/modules').status_code, 200)

        stale = TestClient(main_mod.app)
        stale.cookies[auth.COOKIE_NAME] = old_token
        self.assertEqual(stale.get('/api/auth/me').status_code, 401)

    def test_member_permissions_and_source_lock(self):
        admin_c = self._setup_admin_client()

        # 未关联维护人列表应包含 周帅、王晓健
        users_resp = admin_c.get('/api/admin/users').json()
        unlinked_names = {u['name'] for u in users_resp['unlinked_keepers']}
        self.assertEqual(unlinked_names, {'周帅', '王晓健'})

        # 创建成员 周帅
        created = admin_c.post('/api/admin/users', json={
            'username': 'zhoushuai',
            'display_name': '周帅',
            'role': 'member',
        })
        self.assertEqual(created.status_code, 200)
        init_pw = created.json()['initial_password']
        self.assertGreaterEqual(len(init_pw), 12)

        member_c = TestClient(main_mod.app)
        self.assertEqual(self._login(member_c, 'zhoushuai', init_pw).status_code, 200)
        self.assertEqual(member_c.post('/api/auth/password', json={'new_password': 'MemberPass123'}).status_code, 200)

        # 可查看全部模块
        mods = member_c.get('/api/modules')
        self.assertEqual(mods.status_code, 200)
        self.assertEqual(mods.json()['total'], 2)

        # 来源锁定：禁止访问非默认来源与 /api/sources
        self.assertEqual(member_c.get('/api/modules?source=cloud').status_code, 403)
        self.assertEqual(member_c.get('/api/sources').status_code, 403)
        self.assertEqual(member_c.get('/api/admin/users').status_code, 403)

        # 禁止新增、删除、改名模块
        self.assertEqual(
            member_c.post('/api/modules?name=新模块&filename=新模块.docx', content=_make_docx_bytes('新模块')).status_code,
            403,
        )
        self.assertEqual(member_c.delete('/api/modules/系统总体方案').status_code, 403)
        self.assertEqual(member_c.patch('/api/modules/系统总体方案/rename', json={'name': '新名'}).status_code, 403)

        # 本人模块：可改 category/summary，禁止改 keeper/match_title
        ok_meta = member_c.patch('/api/modules/系统总体方案/meta', json={'category': '核心方案', 'summary': '周帅更新概要'})
        self.assertEqual(ok_meta.status_code, 200)
        self.assertEqual(ok_meta.json()['module']['category'], '核心方案')

        self.assertEqual(member_c.patch('/api/modules/系统总体方案/meta', json={'keeper': '王晓健'}).status_code, 403)
        self.assertEqual(member_c.patch('/api/modules/系统总体方案/meta', json={'match_title': '篡改标题'}).status_code, 403)

        # 本人模块：可上传新版本，且后端强制写入操作人=周帅，忽略前端伪造的 keeper
        up = member_c.post(
            '/api/modules/系统总体方案/versions/upload?version=v2&keeper=伪造者&log=更新测试&filename=系统总体方案.docx',
            content=_make_docx_bytes('系统总体方案', 'v2 新正文'),
        )
        self.assertEqual(up.status_code, 200)
        self.assertEqual(up.json()['module']['keeper'], '周帅')
        self.assertEqual(up.json()['versions'][0]['keeper'], '周帅')

        # 本人模块：可回滚
        rb = member_c.post('/api/modules/系统总体方案/rollback')
        self.assertEqual(rb.status_code, 200)

        # 他人模块（王晓健）：元信息修改、上传、回滚均 403
        self.assertEqual(member_c.patch('/api/modules/项目管理方案/meta', json={'summary': '越权'}).status_code, 403)
        self.assertEqual(
            member_c.post(
                '/api/modules/项目管理方案/versions/upload?version=v2&filename=项目管理方案.docx',
                content=_make_docx_bytes('项目管理方案', '越权'),
            ).status_code,
            403,
        )
        self.assertEqual(member_c.post('/api/modules/项目管理方案/rollback').status_code, 403)

        # 超管批量转交「项目管理方案」给「周帅」后，周帅获得维护权且 manifest.json 同步
        tr = admin_c.post('/api/admin/modules/transfer', json={
            'module_names': ['项目管理方案'],
            'target_keeper': '周帅',
            'source': 'local',
        })
        self.assertEqual(tr.status_code, 200)
        manifest_data = json.loads((self.local_dir / 'manifest.json').read_text(encoding='utf-8'))
        pm_item = next(x for x in manifest_data if x['模块名称'] == '项目管理方案')
        self.assertEqual(pm_item['维护人'], '周帅')
        self.assertEqual(member_c.patch('/api/modules/项目管理方案/meta', json={'summary': '转交后合法更新'}).status_code, 200)

    def test_admin_disable_reset_and_last_admin_guard(self):
        admin_c = self._setup_admin_client()
        admin_id = admin_c.get('/api/auth/me').json()['user']['id']

        # 不能停用或降级最后一个启用的超管
        self.assertEqual(admin_c.patch(f'/api/admin/users/{admin_id}', json={'is_active': False}).status_code, 409)
        self.assertEqual(admin_c.patch(f'/api/admin/users/{admin_id}', json={'role': 'member'}).status_code, 409)

        # 创建成员并登录
        res = admin_c.post('/api/admin/users', json={'username': 'wangxj', 'display_name': '王晓健', 'role': 'member'}).json()
        uid = res['user']['id']
        mc = TestClient(main_mod.app)
        self.assertEqual(self._login(mc, 'wangxj', res['initial_password']).status_code, 200)
        self.assertEqual(mc.post('/api/auth/password', json={'new_password': 'WangPass123'}).status_code, 200)
        self.assertEqual(mc.get('/api/auth/me').status_code, 200)

        # 停用成员立即踢下线且禁止重新登录
        self.assertEqual(admin_c.patch(f'/api/admin/users/{uid}', json={'is_active': False}).status_code, 200)
        self.assertEqual(mc.get('/api/auth/me').status_code, 401)
        self.assertEqual(self._login(mc, 'wangxj', 'WangPass123').status_code, 403)

        # 重新启用并重置密码
        self.assertEqual(admin_c.patch(f'/api/admin/users/{uid}', json={'is_active': True}).status_code, 200)
        reset = admin_c.post(f'/api/admin/users/{uid}/reset-password')
        self.assertEqual(reset.status_code, 200)
        new_pw = reset.json()['initial_password']
        self.assertEqual(self._login(mc, 'wangxj', new_pw).status_code, 200)
        self.assertTrue(mc.get('/api/auth/me').json()['user']['must_change_password'])

    def test_fill_job_ownership_controls(self):
        admin_c = self._setup_admin_client()
        u1 = admin_c.post('/api/admin/users', json={'username': 'member1', 'display_name': '成员一', 'role': 'member'}).json()
        u2 = admin_c.post('/api/admin/users', json={'username': 'member2', 'display_name': '成员二', 'role': 'member'}).json()

        m1 = TestClient(main_mod.app)
        self._login(m1, 'member1', u1['initial_password'])
        m1.post('/api/auth/password', json={'new_password': 'MemberOne123'})

        m2 = TestClient(main_mod.app)
        self._login(m2, 'member2', u2['initial_password'])
        m2.post('/api/auth/password', json={'new_password': 'MemberTwo123'})

        # 注入三条任务：成员一的任务、成员二的任务、历史无归属任务
        filljobs._jobs['job_m1'] = {
            'id': 'job_m1', 'tag': '包1', 'template': 'a.docx', 'state': 'done',
            'created_by_id': u1['user']['id'], 'created_by_name': '成员一',
        }
        filljobs._jobs['job_m2'] = {
            'id': 'job_m2', 'tag': '包2', 'template': 'b.docx', 'state': 'queued',
            'created_by_id': u2['user']['id'], 'created_by_name': '成员二',
        }
        filljobs._jobs['job_legacy'] = {
            'id': 'job_legacy', 'tag': '历史包', 'template': 'c.docx', 'state': 'done',
        }

        # 成员一不能取消成员二的任务，也不能删除历史无归属任务
        self.assertEqual(m1.post('/api/fill/job_m2/cancel').status_code, 403)
        self.assertEqual(m1.delete('/api/fill/job_legacy').status_code, 403)

        # 成员一可以删除自己的任务
        self.assertEqual(m1.delete('/api/fill/job_m1').status_code, 200)
        # 成员二可以取消自己的排队任务
        self.assertEqual(m2.post('/api/fill/job_m2/cancel').status_code, 200)
        # 超管可以删除历史无归属任务
        self.assertEqual(admin_c.delete('/api/fill/job_legacy').status_code, 200)

    def test_repair_legacy_versions_foreign_key(self):
        import sqlite3
        # 模拟 v0.8.0 遗留的 versions 外键指向 modules_legacy
        con = sqlite3.connect(db.DB_PATH)
        con.execute("PRAGMA foreign_keys=OFF")
        con.execute("DROP TABLE versions")
        con.execute("""
            CREATE TABLE versions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                module_id INTEGER NOT NULL REFERENCES "modules_legacy"(id),
                version TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                keeper TEXT DEFAULT '',
                log TEXT DEFAULT '',
                file TEXT DEFAULT ''
            )
        """)
        mod_id = con.execute("SELECT id FROM modules WHERE name='系统总体方案'").fetchone()[0]
        con.execute(
            "INSERT INTO versions(module_id, version, updated_at, keeper, log, file) VALUES (?,?,?,?,?,?)",
            (mod_id, 'v1', '2026-12-18', '周帅', '历史版本', '系统总体方案.docx'),
        )
        con.commit()
        con.close()

        # init_db 应自动修复外键并完整保留历史版本
        db.init_db()
        con = sqlite3.connect(db.DB_PATH)
        sql = con.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='versions'").fetchone()[0]
        rows = con.execute("SELECT version, keeper FROM versions WHERE module_id=?", (mod_id,)).fetchall()
        con.close()
        self.assertNotIn('modules_legacy', sql)
        self.assertIn('REFERENCES modules(id)', sql)
        self.assertEqual(rows, [('v1', '周帅')])

        # 修复后新增模块（写入 versions）正常通过
        admin_c = self._setup_admin_client()
        add_resp = admin_c.post(
            '/api/modules?name=视频监视系统&category=业绩&keeper=王晓健&filename=视频监视系统.docx&source=local',
            content=_make_docx_bytes('视频监视系统', '测试新增'),
        )
        self.assertEqual(add_resp.status_code, 200)


if __name__ == '__main__':
    unittest.main()
