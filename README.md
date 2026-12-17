# 售前轻量化平台 · 电网投标技术文件自动生成

> 当前版本：**v0.10.0**（2026-12-17）· Step1 引擎 + Step2 后端 + 前端 · 模块库 17 个（目录自动同步） · 双模块库来源（本地 / 网盘 SMB 切换） · 模块新增/删除/元数据编辑 · 成稿与报告下载 + 历史回看 · 匹配预览 · 检查报告严格判定 · 模板批注合并

## 目录
- `engine/`  引擎源码
  - `core.py` 标题层级/章节树/空白判定
  - `matcher.py` 空白识别 + 模块精确匹配
  - `filler3.py` 核心填充器（样式重映射 / 图片与编号合并 / 子树同步）
  - `checker.py` 整体检查报告
  - `pipeline.py` 端到端流水线
  - `dedup_media.py` 模块内媒体去重
- `config/rules.json` 章节同步模式（block_sync / preserve）
- `config/app.json` 应用配置（模板默认目录）；可用环境变量 `PLATFORM_TEMPLATES_DIR` 覆盖
- `requirements.txt` 固定 Python 核心依赖版本
- `engine/module_catalog.py` 扫描 `模块库_demo/` 实际 `.docx`，自动维护 manifest、SQLite 模块清单、填充匹配标题及模板章节排序
- `backend/app/module_ops.py` 手动新增/删除模块、模块改名、上传覆盖当前 `.docx`、上一版单步回滚，以及基于 macOS Quick Look 的首页缩略图缓存
- `backend/app/sources.py` + `config/sources.json` 多模块库来源：本地 `模块库_demo` 与网盘 SMB 目录，页面一键切换，来源独立维护 manifest/SQLite/备份；来源不可达（网盘未挂载）时优雅降级
- `模块库_demo/` 当前 **17 个**模块文件；`manifest.json` 随目录新增/删除/内容变化自动同步
- `模板自带/` 技术模板自带的 5 个章节（技术特性参数表、货物组件材料配置表、资质业绩凭证单、投标主体承诺函、制造商授权委托书），不入库管理
- `outputs/` 成稿、检查报告、回填计划
- `文档/样本分析与填充规则说明.md` 需求确认与实测结论
- `analysis/` 分析/校验脚本（诊断用）

## 运行
```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

```bash
.venv/bin/python -m engine.pipeline \
  --template "/path/技术文件模板.docx" \
  --modules "./模块库_demo" \
  --out outputs --tag 包1
```
产出：`outputs/成稿_包1.docx`、`outputs/检查报告_包1.{md,json}`、`outputs/回填计划_包1.json`

## 同步模式（config/rules.json）
- `block_sync`：允许补入模块中缺失的同层块（业绩文件、资格要求响应——跨包通用）
- `preserve`：完全保留模板（技术特性参数表、货物组件材料配置表、其他——按包定制）
- 默认 `tree_sync`：仅填充空章/空块，不新增同层块（最保守）

## 已验证（青海 010-辅助监控平台 包1/包2）
- 成稿可打开、媒体 0 缺失、自动编号连续、模板非空白内容保留
- 业绩文件 19 块与完成版一致；无残留空白/占位符/编号跳级
- 差异仅：人员名单（模板/模块不同，按"不删模板"保留）、`其他`（按配置保留）、个别商务承诺原文（8h vs 24h，人工终审）

## 媒体去重（2026-12-09）
- `engine/dedup_media.py`：删除模块 docx 内未被正文引用的共享图片，`模块库_demo/` 由约 4.2GB 瘦身至 **235MB**；去重后重跑成稿验证与去重前完全一致（1708 段/95 表/897 图，通过=True，新媒 601）
- `analysis/dedup_cross.py`：跨模块相同图片分析，媒体单元 814 → 唯一内容 810，跨模块重复仅 3 组、可省 0.2MB（收益可忽略，单模块去重已覆盖大头）；manifest 大小KB 已与实际一致

## 已接入后端与前端
- Step2 后端：`backend/`（FastAPI + SQLite，`backend/run.sh` 启动 :8010）——模块列表/详情/版本/日志、维护人、成稿联动（`/api/templates`、`/api/fill`）
- Step3 前端：`frontend/`（Vite + React，`npm run dev` 启动 :5173，`/api` 代理到 :8010）——列表（搜索/分类/维护人筛选+统计/序号）、详情、一键成稿页
- 模块库当前 **17 个**模块（以 `模块库_demo/` 实际 `.docx` 为准自动同步；技术模板自带的 5 章已移入 `模板自带/`，不入库管理）
- 模块库来源切换：顶部“本地模块库 / 网盘模块库”一键切换，选择保存在浏览器；网盘来源直接读取 SMB 挂载目录，不占本地空间，改名/上传/回滚/缩略图同样适用于网盘库
- 模块新增/删除：列表顶部“＋ 新增模块”上传 `.docx` 并填写名称/分类/维护人/概要，实时写入 manifest 与 SQLite；列表和详情页均可删除，删除前弹出二次确认，原文件与元数据归档到 `模块库备份/deleted/`，同步移除目录文件、manifest、版本与日志
- 元数据编辑：详情页可在线修改分类、维护人、概要、匹配标题，同步写回当前来源 manifest 与 SQLite 并记录日志
- 成稿闭环：完成卡片与历史任务可点击回看结果、下载成稿与检查报告（`/api/fill/{id}/download`），支持 macOS Finder 定位；同一输出目录会做路径边界校验
- 匹配预览：生成前可调用 `/api/fill/preview` 只读预演，查看各 H1 章节的命中模块、同步策略、批注规则与未匹配空白
- 检查与批注：检查报告“通过”要求成稿无未填充空白、无占位符、无模板内容丢失；模板已有批注会被保留后追加自动批注

## 已知事项
- 网盘来源以 `config/sources.json` 配置的 SMB 目录为准（如 `自动化投标管理平台/模块库`）；网盘未挂载时平台显示“未连接”，不破坏已同步数据，挂载后自动恢复
- 种子模块库经媒体去重后约 235MB；本地库约占 371MB，网盘库放 NAS，避免占用本地硬盘
- 前端/后端服务由本机常驻进程占用 :8010 与 :5173；重启方式见 `backend/run.sh` 与本文件
