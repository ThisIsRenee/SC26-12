# FinancialReportAssistant 财报分析助手

FinancialReportAssistant 是一个面向中国上市公司的本地 Web 分析工具。用户输入股票代码、披露年度和报告类型后，系统会并行完成披露时间分析和财务指标分析。

## 主要功能

### 披露时间分析

- 查询目标公司的预约披露和实际披露时间。
- 按行业与总资产选择同行公司并进行披露时间比较。
- 展示目标公司近五年的披露记录。
- 展示数据来源和导入状态，便于核查结果。

### 财务指标分析

- 从巨潮资讯网查询并下载截至所选年度最近五期同类型完整中文版报告。
- 支持一季报、半年报、三季报和年报。
- 自动排除报告摘要和英文版；同年度存在更正报告时优先使用更正后的版本。
- 提取 13 项关键财务指标并生成年度趋势。
- 展示指标值、同比变化、数据口径和质量校验结果。
- 点击“查看证据”可定位到原始 PDF 的对应页码。
- 下载标准化 Excel 分析结果。

当前提取的指标包括：

- 营业收入、利润总额、净利润、扣非净利润。
- 经营活动产生的现金流量净额。
- 总资产、净资产、股本。
- 基本每股收益、稀释每股收益、扣非基本每股收益。
- 加权平均净资产收益率、扣非加权平均净资产收益率。

## 配置要求

### 基础环境

- Windows 10/11 64 位。
- Python 3.13，当前已验证版本为 Python 3.13.3。
- Git。
- 可访问 Python 包索引和巨潮资讯网的网络连接。

标准模式使用 SQLite 和 `pdfplumber`，不需要安装 MySQL 或 MinerU。

### 披露时间数据

完整使用披露时间和同行比较功能，需要以下文件：

| 文件 | 用途 |
| --- | --- |
| `data/input/lookup_files/disclosure_time/DisclosureTime_History.xlsx` | 历史披露时间 |
| `data/input/lookup_files/STK_LISTEDCOINFOANL_20200101_20251231.xlsx` | 股票、公司和行业信息 |
| `data/working/disclosure/peer_total_assets.json` | 同行筛选所需的年度总资产 |

如果文件未随项目提供，请将对应数据放到以上位置。缺少这些文件时，财务指标分析仍可运行，但披露时间分析会提示数据源缺失。

启动应用后，可访问以下地址检查数据文件状态：

```text
http://127.0.0.1:8766/api/health
```

返回结果中的以下字段应为 `true`：

```text
history_file_exists
industry_file_exists
total_assets_file_exists
```

## 下载项目

在 PowerShell 中执行：

```powershell
git clone https://github.com/DaSE-VibeCoding/SC26-12.git
cd SC26-12
```

后续命令均在项目根目录执行。

## 快速开始

最简单的运行方式是使用 SQLite 和 `pdfplumber`：

```powershell
python start_app.py
```

首次运行时，启动器会自动：

1. 创建主程序虚拟环境 `.venv`。
2. 安装 `requirements.txt` 中的依赖。
3. 创建运行所需的目录。
4. 启动 Web 服务并打开浏览器。

默认访问地址：

```text
http://127.0.0.1:8766/
```

按 `Ctrl+C` 停止服务。

### 自动安装失败

如果 `start_app.py` 无法自动创建环境，可以手动执行：

```powershell
python -m venv .venv
& ".\.venv\Scripts\python.exe" -m pip install --upgrade pip
& ".\.venv\Scripts\python.exe" -m pip install -r requirements.txt
& ".\.venv\Scripts\python.exe" app.py
```

### 常用启动参数

```powershell
# 不自动打开浏览器
python start_app.py --no-browser

# 使用其他 Web 端口
python start_app.py --port 9000
```

## 页面操作

1. 打开 `http://127.0.0.1:8766/`。
2. 输入 6 位股票代码，例如 `600519`。
3. 选择披露年度。
4. 选择报告类型：一季报、半年报、三季报或年报。
5. 点击“并行分析”。
6. 等待 DisclosureTimeAssistant 和 FinancialIndicatorsAssistant 分别完成。

### 查看披露时间结果

打开 `DisclosureTimeAssistant` 页签，可查看：

- 目标公司披露时间。
- 同行披露时间对比。
- 目标公司五年披露记录。
- 数据来源和导入审计信息。

### 查看财务指标结果

打开 `FinancialIndicatorsAssistant` 页签，可进行以下操作：

- 在指标下拉框中切换财务指标。
- 查看年度趋势图和明细表。
- 点击“查看证据”加载原始报告并跳转到对应页码。
- 点击“查看质量说明”查看抽取、校验和数据库状态。
- 点击“下载标准化数据（Excel）”下载结果文件。

## 使用 MinerU

MinerU 适合处理复杂版式、表格和需要 OCR 的报告。当前项目已验证以下组合：

- Python 3.12。
- MinerU 3.4.4。
- `pipeline` 后端。

MinerU 使用独立虚拟环境 `.mineru-venv`，不要安装到主程序的 `.venv` 中。

### 1. 创建 MinerU 环境

确认本机已安装 Python 3.12，然后执行：

```powershell
py -3.12 -m venv .mineru-venv
& ".\.mineru-venv\Scripts\python.exe" -m pip install --upgrade pip uv
& ".\.mineru-venv\Scripts\uv.exe" pip install --python ".\.mineru-venv\Scripts\python.exe" "mineru[pipeline]==3.4.4"
```

验证安装：

```powershell
& ".\.mineru-venv\Scripts\mineru.exe" --version
& ".\.mineru-venv\Scripts\mineru-api.exe" --help
```

### 2. 下载 pipeline 模型

以下命令使用 ModelScope：

```powershell
New-Item -ItemType Directory -Force ".\data\models\mineru" | Out-Null
$env:MINERU_TOOLS_CONFIG_JSON = Join-Path (Get-Location) "data\models\mineru\mineru.json"
& ".\.mineru-venv\Scripts\mineru-models-download.exe" -s modelscope -m pipeline
```

下载完成后应存在：

```text
data/models/mineru/mineru.json
```

### 3. 启动 MinerU 模式

先运行一次标准模式，确保主程序 `.venv` 已创建。停止标准模式后执行：

```powershell
& ".\.venv\Scripts\python.exe" run_app_with_mineru.py
```

启动器会自动启动 MinerU API，等待服务就绪后再启动 Web 应用。退出主程序时，启动器会关闭本次运行创建的 MinerU API。

## 可选：使用 MySQL

项目默认使用 SQLite。需要 MySQL 时，应先准备 MySQL 8.4.x，并参考 `scripts/init_mysql.sql` 创建：

- 数据库：`financial_report_assistant`
- 用户：`fra_app@localhost`

随后创建 `scripts/mysql_env.local.cmd`：

```bat
@echo off
set "FIA_MYSQL_HOME=<mysql-home-directory>"
set "FIA_MYSQL_BIN=%FIA_MYSQL_HOME%\bin"
set "FIA_MYSQL_CONFIG=%FIA_MYSQL_HOME%\my.ini"
set "FIA_MYSQL_PORT=3306"
set "FIA_MYSQL_APP_USER=fra_app"
set "FIA_MYSQL_APP_PASSWORD=<app-password>"
set "FIA_MYSQL_ROOT_PASSWORD=<root-password>"
set "FIA_DATABASE_URL=mysql+pymysql://fra_app:<url-encoded-app-password>@127.0.0.1:3306/financial_report_assistant?charset=utf8mb4"
```

如果密码包含 `@`、`:`、`/` 或 `#` 等字符，需要在 `FIA_DATABASE_URL` 中使用 URL 编码后的密码。

完成 MySQL 和 MinerU 配置后，可以运行完整启动器：

```bat
start_app_with_mineru.cmd
```

该脚本会依次启动本地 MySQL、MinerU API 和 Web 应用，并在主程序退出后停止 MySQL。

## 结果文件

| 路径 | 内容 |
| --- | --- |
| `data/input/annual_reports/` | 从巨潮资讯网下载的报告及下载清单 |
| `data/output/analysis_results/` | JSON、Excel 和默认 SQLite 数据库 |
| `data/working/mineru/` | MinerU 解析缓存 |
| `data/working/disclosure/` | 披露时间工作数据 |
| `logs/app.log` | 完整运行日志 |
| `logs/errors.log` | 错误和异常堆栈 |
| `logs/frontend.log` | 浏览器端错误日志 |

## 常见问题

### “并行分析”按钮不可点击

股票代码必须是 6 位数字。

### 披露时间任务提示数据源缺失

检查“披露时间数据”一节列出的三个文件，并通过 `/api/health` 确认对应的 `*_exists` 字段。

### 财务指标任务提示未找到报告

确认：

- 股票代码、披露年度和报告类型正确。
- 当前网络可以访问巨潮资讯网。
- 目标公司截至所选年度存在最近五期完整中文版同类型报告。

### 提示缺少 MinerU CLI、API 或配置

确认以下文件存在：

```text
.mineru-venv/Scripts/mineru.exe
.mineru-venv/Scripts/mineru-api.exe
data/models/mineru/mineru.json
```

如果 `mineru.json` 中的 `models-dir.pipeline` 指向不存在的目录，请重新下载模型。

### 提示缺少 `mysql_env.local.cmd`

`start_app_with_mineru.cmd` 需要 MySQL 配置。如果只需要 SQLite，请使用：

```powershell
python start_app.py
```

或使用 MinerU + SQLite：

```powershell
& ".\.venv\Scripts\python.exe" run_app_with_mineru.py
```

### Web 端口被占用

使用其他端口启动：

```powershell
python start_app.py --port 8767
```

### MinerU 分析耗时较长

首次运行需要加载模型，CPU pipeline 解析大型报告可能耗时较长。运行进度可在控制台或 `logs/app.log` 中查看。

## 使用说明

本项目用于辅助研究和数据核验，不构成投资建议。自动抽取结果可能受报告版式、OCR 和源文件质量影响，重要数据应结合原始报告和页码证据进行复核。
