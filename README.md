# 寰策 CrossMind｜跨境电商智能辅助 Agent 平台

面向跨境电商卖家的经营决策辅助平台：以 **DDD 限界上下文 + 端口适配器（六边形）** 组织的模块化单体后端，配合 Vue 3 独立前端，覆盖 **选品调研、供应链计划、利润与对账、广告与经营** 四个已交付业务模块、**客服退货与合规知识（P0）** 模块，以及共用的 **平台控制面**。

> 核心原则：**确定性规则负责全部业务数字，大模型只负责意图理解与解释组织**；生成后的解释还要经过数字溯源校验与无证据表述守卫，失败自动降级为确定性模板。所有采购类写操作统一经过平台控制面（RBAC、策略版本、审批路由、幂等、检查点、动作账本）。

---

## 模块总览

| 模块 | 状态 | 主要能力 |
| --- | --- | --- |
| 平台通用 / 平台控制面 | 已完成 | 登录鉴权（JWT + bcrypt）、RBAC（planner / buyer / viewer / finance）、平台控制台、策略版本、审批路由、幂等控制、检查点恢复、动作账本；首页与平台宣传页 |
| 选品调研 | 已完成 | 九步调研流程（市场概览、趋势、类目、竞品、评论、关键词、利润测算、供应商寻源、综合评分）、意图识别、单步问答、OKData 数据源与既有抓取回退、异步步骤进度轮询、缓存与历史记录删除、安全 Markdown 报告 |
| 供应链计划 | 已完成 | 补货公式、有效在途、起订量/整箱取整、供应商合规过滤与加权评分、补货扫描批任务（失败隔离、失败重试批次、定时扫描）、审批路由与多级会签、草稿→采购单→到货跟踪、供应链闭环状态机与检查点续跑、可选 LLM 解释、演示数据一键重置 |
| 利润与对账 | 已完成 | SKU 利润桥、结算对账、敏感性分析、发票佐证、汇率配置参考、费用争议与退款成本回转证据、财务确认与月末回刷版本链、历史记录删除、演示模拟数据源 |
| 广告与经营 | 已完成 | 关键词/搜索词/广告位分析、同币种同归因窗口加权聚合、异常下钻、诊断方向与经营模式决策、单变量实验单（审批留档，不执行真实广告修改）、可选 LLM 解释、历史记录删除 |
| 客服退货与合规知识（模块五） | **P0+P1+P2 已完成（未提交）** | 人工辅助客服工作台：订单事实 + 本地知识规则 + 客户表达 → 带来源草稿与核验；退货率与低样本保护、售后四数字、RMA 阶段校验、3C 安全分流、提示注入防护、承诺边界与隐私边界守卫、引用支持性核验、PII 脱敏快照、退货根因切分、服装尺码案例、合规预审、中英文多语言草稿、规则版本记录、效果度量、18 题模型测试台、可选本地 LoRA HTTP 适配器与降级、独立推理服务脚本；前端八页签（`/cs-operations`） |

---

## 技术栈

- **后端**：Python ≥ 3.11、FastAPI、Pydantic v2、SQLAlchemy 2、Alembic、SQLite（控制面状态，WAL + busy_timeout）、httpx
- **鉴权**：PyJWT（HS256，Bearer）、bcrypt
- **架构约束**：`import-linter` 强制四层依赖（`interface → application | infrastructure → domain`）、`shared` 不依赖 `contexts`/`api`、`api` 不直接依赖 `domain`/`infrastructure`
- **前端**：Vue 3、Vite、Element Plus、Pinia、Vue Router、axios、ECharts、sass、eslint
- **质量工具**：pytest（`live` 标记默认跳过）、ruff、import-linter、Node 内置测试运行器

---

## 架构概览

```
api/                     # FastAPI 入口、认证路由、统一响应与异常处理
shared/                  # 配置、数据库会话/ORM 模型、安全工具、统一响应与异常
contexts/
  supply_chain/          # 限界上下文：选品之外的四层模块示例
  product_research/      # contexts/<上下文>/{domain,application,infrastructure,interface}
  profit_recon/
  ads_operations/
  platform_control/      # 平台控制面：策略版本、动作账本、控制台
frontend/                # Vue 3 独立前端工程
alembic/                 # 控制面数据库迁移（0001–0009）
scripts/                 # 统一检查、演示账号初始化、补货扫描 CLI
tests/                   # 后端单元 / 集成 / API 测试
```

- 每个上下文固定四层：**interface**（HTTP 路由、鉴权依赖、序列化）→ **application**（应用服务编排）→ **domain**（纯领域模型、规则、端口 `Protocol`）→ **infrastructure**（SQLAlchemy 仓储、ERP/LLM/爬虫适配器）。
- 模块化单体，上下文间进程内调用、共享 SQLite 控制面与本地事务；ERP 接口源数据不落业务库，仅保存控制面快照与审计记录。
- 工作流为自研确定性编排：供应链闭环使用运行状态机 + 检查点恢复，选品调研为固定九步 pipeline；未引入 LangChain 或通用 workflow 引擎。

---

## 快速开始

### 1. 后端

```bash
# 创建虚拟环境并安装依赖
python -m venv .venv
.venv/Scripts/python.exe -m pip install -r requirements.txt

# 初始化数据库迁移
.venv/Scripts/python.exe -m alembic upgrade head

# 写入演示账号（密码通过参数传入，不写入仓库）
.venv/Scripts/python.exe scripts/seed_demo_users.py --password <演示密码>

# 启动后端（默认 http://127.0.0.1:8000，健康检查 /health）
.venv/Scripts/python.exe -m uvicorn api.main:app --host 127.0.0.1 --port 8000
```

### 2. 前端

```bash
cd frontend
npm install
npm run dev   # 默认 http://127.0.0.1:5173，/api 代理到后端 8000
```

### 3. 环境配置说明

- 本地配置通过 `.env` 或环境变量注入，仓库不包含真实凭据；请勿提交 `.env`。
- 关键开关（均默认关闭，避免误触真实外部写或计费调用）：
  - `ERP_WRITE_ENABLED`：真实 ERP 写开关；关闭时使用本地 Fake ERP 写适配器
  - `ADS_LLM_EXPLANATION_ENABLED` / `SUPPLY_CHAIN_LLM_EXPLANATION_ENABLED`：可选 LLM 解释开关
  - `DEMO_FAKE_DATA_ENABLED`：本地演示模拟数据源开关（结果带 `demoSimulation` 标记）
- 真实 ERP 仅做只读接入验证；LLM / OKData 等外部调用前需自行确认配置与额度。

---

## 测试与统一检查

```powershell
# 全量检查：ruff、pytest 全量、import-linter、前端 test/lint/build
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/check.ps1

# 仅后端测试
.venv/Scripts/python.exe -m pytest -q

# 依赖边界检查
.venv/Scripts/lint-imports.exe

# 仅前端
cd frontend && npm test && npm run lint && npm run build
```

测试不依赖本机 `.env`、真实网络或真实 LLM；外部依赖均通过显式构造的 Fake 适配器覆盖。

---

## 接口与契约

- 后端 HTTP 接口统一挂载在 `/api/v1` 下，当前共 **89** 个操作：
  - `/api/v1/auth/*`：登录、登出、当前用户、管理员切换演示身份
  - `/api/v1/supply-chain/*`：补货决策、补货扫描、闭环运行、草稿、审批、采购单、动作账本、策略版本、演示数据重置
  - `/api/v1/product-research/*`：调研发起/历史/详情/删除、缓存管理
  - `/api/v1/profit-recon/analyses/*`：利润桥、结算对账、敏感性分析、解释、财务确认、回刷、历史删除
  - `/api/v1/ads-operations/*`：广告分析、下钻、诊断决策、解释、实验单、历史删除
  - `/api/v1/cs-operations/*`：退货率、售后四数字、RMA、知识检索与状态、客服草稿与核验、3C 安全分流、分析历史（P0）；退货根因切分、服装尺码案例、合规预审（P1）；效果度量、18 题模型测试台（P2）
  - `/api/v1/platform/*`：平台控制台、策略与全局动作账本
- 响应统一为 `{ code, message, data, traceId }`；异常统一映射为 HTTP 状态码 + 业务错误码，不向客户端暴露内部细节或凭据。

---

## 核心设计要点

1. **确定性业务计算**：补货量、利润桥、ACOS/ROAS 等指标全部由规则代码计算，模型不参与算术。
2. **AI 只做辅助**：模型仅用于选品意图识别与结果解释；解释生成后有守卫替换无证据因果表述，并逐数字核对可溯源性（Decimal 精确等值、格式变体兼容、禁止四舍五入），预算允许才重生成一次，否则降级确定性模板。
3. **控制面治理**：写操作统一经过风险分级 + 自治档 + 策略版本判定（auto / approval / multi_approval / deny），审批状态机、幂等键、检查点续跑、动作账本全程留痕。
4. **外部数据诚实降级**：外部 ERP / 数据源异常时明确标缺项或降级，不编造数据；分页、本地过滤与丢弃计数可审计。
5. **演示友好**：内置演示模拟数据源与演示案例，真实 ERP 与模拟数据可一键切换，结果明确标注 `demoSimulation`。

---

## 已知边界

- 客服退货与合规知识（模块五）已实现 P0+P1+P2（确定性规则 + 本地演示种子 + 确定性草稿模板 + 可选本地 LoRA HTTP 适配器/独立推理服务脚本/18 题测试台，模型默认关闭，**真实模型未启动验证，测试台真实调用前须另行报批次数**）；效果度量的人工修改比例与处理时长未采集（`manualEditRate=null`）。
- V2 应付核对未纳入本期交付。
- 真实 ERP 写操作未做真实验证（默认 Fake 写适配器）。
- LLM 解释开关默认关闭；外部数据源（OKData、第三方平台）需自行配置凭据并遵守其计费与使用条款。
