# 项目结构与运行逻辑

## 1. 总体数据流

用户在网页输入 6 位股票代码后，前端同时发起两条互不阻塞的请求：

1. **披露时间路径**：读取本地历史披露 Excel，按行业和总资产选择同行；对历史文件未覆盖的报告期，可请求巨潮官方接口，并把原始响应与核验后的记录写入 `data/working/disclosure/`。
2. **财务指标路径**：从巨潮查询并下载 2021—2025 年完整中文版年度报告，归档到 `data/input/annual_reports/`；解析器提取 13 项指标及 PDF 证据，结果写入 `data/output/analysis_results/`。

任何一条路径失败都不会取消另一条路径。前端用独立状态和页签展示两项结果。

## 2. 目录树

```text
FRA202607/
├─ app.py                         # HTTP 服务主入口
├─ start_app.py                   # 环境检查与推荐启动入口
├─ requirements.txt               # Python 依赖
├─ src/                           # 后端源码
│  ├─ project_layout.py           # 全项目路径的唯一默认定义
│  ├─ fia/                        # 财务指标下载、解析、服务与 HTTP 接口
│  └─ disclosure/                 # 披露时间领域、来源、存储与服务
├─ web/
│  └─ static/                     # 前端与本地 PDF.js
├─ data/
│  ├─ input/                      # 输入层：程序不把分析结果写到这里
│  │  ├─ annual_reports/          # 巨潮年报归档，按“股票代码_公司名”分组
│  │  ├─ manual_reports/          # 用户手工放入的年报
│  │  └─ lookup_files/            # 历史披露、行业和总资产来源资料
│  ├─ working/                    # 工作层：程序可增量更新
│  │  ├─ disclosure/              # 披露数据库、派生总资产和巨潮原始响应
│  │  └─ uploads/                 # HTTP 上传暂存
│  └─ output/                     # 输出层
│     └─ analysis_results/        # 指标、证据和查看器清单
├─ tests/                         # 自动化测试和核验脚本
├─ logs/                          # 运行日志
├─ docs/                          # 人类可读文档
└─ .venv/                         # 项目独立 Python 环境
```

## 3. 模块从属关系

- `start_app.py` 只负责检查 `.venv`、依赖和启动参数，然后调用 `app.py`。
- `app.py` 负责日志、HTTP 服务生命周期与浏览器打开行为。
- `src/fia/web.py` 是组合层，连接前端、财务指标服务和披露时间服务。
- `src/fia/` 内部依次分为：巨潮下载 (`cninfo.py`) → PDF 解析 (`parser.py`) → 结果服务 (`service.py`) → HTTP 接口 (`web.py`)。
- `src/disclosure/` 内部依次分为：规则 (`domain.py`) → 外部来源 (`sources.py`) → 本地存储与聚合 (`storage.py`)。
- `src/project_layout.py` 统一生成所有项目内路径。需要调整目录时，应先修改这里，再运行测试。

## 4. 路径与命名约定

- 自建目录和代码文件统一使用小写 `snake_case`。
- `.venv`、`__pycache__`、`.gitignore` 属于工具链约定名称，不改名。
- 默认路径全部由项目根目录推导，不保存对项目 A 的运行依赖。
- 环境变量覆盖仅用于显式的高级配置；日常运行不需要设置任何路径变量。
- `data/input`、`data/working`、`data/output` 分别表示输入、过程状态和最终结果，避免同一文件夹混放不同生命周期的数据。

## 5. 维护检查清单

调整路径或新增数据源后，应至少确认：

1. `python -m unittest discover -s tests -p "test_*.py" -v` 全部通过。
2. 项目文本文件中不再出现原项目 A 的绝对路径。
3. 新增输入位于 `data/input/`，缓存位于 `data/working/`，结果位于 `data/output/`。
4. 启动后的 `/api/health` 同时报告 `financial_indicators` 和 `disclosure_time`。
