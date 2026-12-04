# Journey Plan API

Journey Plan 智能旅行计划 — 后端服务（FastAPI + MySQL）

## 技术栈

| 层 | 选型 |
| --- | --- |
| 框架 | FastAPI（Python 3.10+） |
| 数据库 | MySQL 8.x（开发期可 SQLite 过渡） |
| ORM | SQLAlchemy 2.x |
| 迁移 | Alembic |
| 鉴权 | JWT（Bearer） |
| 运行 | uvicorn |
| Agent | LangChain 1.x `create_agent`（async / astream）+ RAG（Chroma） |
| 外部数据 | 高德地图 Web API（定位/天气）、**高德地图 MCP**（景点 POI 事实信息） |

## 目录结构（规划）

```
journey-plan-api/
├── main.py            应用入口（当前为最小 FastAPI 实例）
├── app/               规划：随功能拆分
│   ├── routers/       路由：auth / plans / user / assistant
│   ├── models/        SQLAlchemy 模型（User / Plan / DayPlan / Spot / ChatMessage）
│   ├── schemas/       Pydantic 模型
│   ├── services/      AI Agent、天气等外部服务封装
│   └── core/          配置、数据库连接、安全
└── requirements.txt   依赖清单（待补）
```

## 快速开始

```bash
python -m venv .venv
pip install fastapi uvicorn sqlalchemy pymysql
uvicorn main:app --reload --port 8000
```

- 交互式接口文档：<http://127.0.0.1:8000/docs>
- 数据库连接配置位于 `app/core/config.py`（规划中）

## 接口契约

以《Journey-Plan-需求分析文档.md》第 6 章接口需求为基准；前端调用见 `../journey-plan-app/api`。
FastAPI 同时自动生成交互式文档：`/docs`（Swagger UI）与 `/redoc`，可直接在线调试。

### 通用约定

- **Base URL**：`http://<host>:<port>`（本地默认 `http://127.0.0.1:8000`）。
- **鉴权**：除 `/auth/*` 外所有接口需在请求头带 `Authorization: Bearer <access_token>`；缺失/无效返回 401。
- **数据隔离**：业务接口仅返回当前登录用户自己的数据；访问他人资源表现为 404（不暴露资源是否存在）。
- **错误格式**：业务错误以 `HTTPException` 抛出，响应体为 `{ "detail": "..." }`；字段校验失败返回 422。
- **CORS**：开发期放行 `http://localhost:*` 与 `http://127.0.0.1:*`，供 uni-app H5 直连联调。

### 认证 `/auth`（无需鉴权）

| 方法 | 路径 | 说明 | 请求体 | 响应 |
| --- | --- | --- | --- | --- |
| POST | `/auth/register` | 注册账号（201） | `RegisterIn` | `UserOut` |
| POST | `/auth/login` | 登录并签发 token | `LoginIn` | `LoginOut` |

- **RegisterIn**：`username`(2-20 字符，去空格)、`password`(≥6 位)、`confirm_password`（须与 password 一致）。
- **LoginIn**：`username`、`password`。
- **LoginOut**：`access_token`、`token_type`(="bearer")、`user`(UserOut)。
- **UserOut**：`id`、`username`、`plan_count`(默认 0)、`completed_count`(默认 0)、`travel_days`(默认 0)。
- 错误：注册重名 → 400；账号/密码非法 → 422；登录失败（账号不存在或密码错）统一 → 401「账号或密码错误」。

### 计划 `/plans`（Bearer 鉴权）

| 方法 | 路径 | 说明 | 请求 | 响应 |
| --- | --- | --- | --- | --- |
| GET | `/plans` | 计划列表（关键字+分页，updated_at 倒序） | Query: `keyword?` `page?`(默认1) `page_size?`(默认20, 1-100) | `PlanListOut` |
| POST | `/plans` | 新建草稿计划（201） | `PlanIn{name}` | `PlanOut` |
| GET | `/plans/{plan_id}` | 计划详情 | — | `PlanOut` |
| PATCH | `/plans/{plan_id}` | 部分更新（名称/目的地/日期/人数/预算/完成态） | `PlanPatch` | `PlanOut` |
| DELETE | `/plans/{plan_id}` | 物理删除（级联清 day_plans，204） | — | 204 |
| POST | `/plans/{plan_id}/days` | 🤖 **Agent 生成某日计划**（只生成不落库） | `DailyPlanGenReq` | `DailyPlanGenOut` |
| GET | `/plans/{plan_id}/days` | 已保存每日计划列表 | — | `DayPlanListOut` |
| PUT | `/plans/{plan_id}/days/{day_index}` | 幂等新增/更新某天计划 | `DayPlanUpsertIn` | `DayPlanOut` |

- **PlanOut 字段**
  - 存储字段：`id` `user_id` `name` `destination?` `depart_date?` `return_date?` `people_count?` `completed`(bool) `total_budget`(int) `created_at` `updated_at`（日期/时间为 ISO8601 字符串）。
  - **派生字段**（DB 不存储）：
    - `total_days`：行程天数 = 返回日 − 出发日 + 1（含首尾，同日往返=1）；任一日缺失为 `null`（草稿）。
    - `generated_days`：该计划下**已保存的每日计划数**（来自 `day_plans` 表计数，驱动卡片「已生成 X/N」）；默认 0（如新建草稿）。
- **PlanIn**：`name`（去空格后 1-20 字符）。
- **PlanPatch**：`name?` `destination?` `depart_date?` `return_date?` `people_count?`(1-99) `completed?` `total_budget?`(≥0)；未提供字段保持原值。
- **PlanListOut**：`items[PlanOut]` `total` `page` `page_size`。
- **DailyPlanGenReq**：`date`(必填) `tour_time?` `daily_budget?` `existing_attractions?`。计划级事实（目的地/往返/人数/总预算）由服务端按 `plan_id` 读取后注入 Agent，不取自请求体。
  - **去重规则（服务端强制）**：生成第 N 天时，服务端会读取该计划下**其他天已保存的景点**并一并排除，避免同一景点在多天重复出现；正在生成的那一天本身不算历史。`existing_attractions` 只用于补充"当前这天已展示但还没入路线"的候选卡片（前端「换一批」场景），不传也能正常工作。
  - 排除分两层生效：检索层按景点元数据过滤（知识库拿不到被排除景点的分片）+ 结果层按归一名称再校验一次（防止模型凭自身常识复述）。景点名做了归一（「九寨沟风景区」→「九寨沟」），带后缀的写法也能正确排除。
- **DailyPlanGenOut**：`date` `weather` `attractions[Attraction]`。**不落库**，需经下面的 `PUT` 接口保存。
  - **Attraction**：`name` `type` `suggested_duration`(小时) `budget_per_person`(元) `description`。
- **DayPlanUpsertIn**：`date`(必填) `weather?` `tour_time?` `daily_budget?` `attractions?`(Attraction 数组，传空数组=清空路线）。
- **DayPlanOut**：`id` `plan_id` `day_index` `day_date` `weather?` `tour_time?` `daily_budget?` `attractions[Attraction]` `ai_generated`(bool) `created_at` `updated_at`。
- **DayPlanListOut**：`items[DayPlanOut]` `total`。
- 错误：`{plan_id}` 不存在/越权 → 404；`POST .../days` 日期超出行程范围 → 422。

### 用户中心 `/user`（Bearer 鉴权）

| 方法 | 路径 | 说明 | 请求 | 响应 |
| --- | --- | --- | --- | --- |
| GET | `/user/me` | 当前用户资料 | — | `UserOut` |
| PATCH | `/user/profile` | 修改昵称 | `UserProfileUpdate{username}` | `UserOut` |
| PATCH | `/user/password` | 校验原密码并改密 | `UserPasswordUpdate` | `{success:true}` |

- **UserProfileUpdate**：`username`（2-20 字符，去空格）；与他人重名 → 400。
- **UserPasswordUpdate**：`old_password`(必填) `new_password`(≥6 位)；原密码错误 → 400。
- `GET /user/me` 的统计字段由 `plan_repo.stats_by_user()` 实时聚合：`plan_count` / `completed_count` 含草稿；
  `travel_days` = 各计划 (返回日期 − 出发日期 + 1) 之和，仅统计往返日期齐全且 `return >= depart` 的计划。

### 旅行助手 `/assistant`（Bearer 鉴权，🤖 Agent）

| 方法 | 路径 | 说明 | 请求 | 响应 |
| --- | --- | --- | --- | --- |
| POST | `/assistant/ask` | AI 问答 | `AssistantAskReq` | `{reply: string}` |
| GET | `/assistant/conversation` | 读取当前用户对话历史 | — | `{messages: [{role, text}]}` |
| DELETE | `/assistant/conversation` | 重置会话（删快照 + 删索引，下次换新 thread） | — | `{reset: boolean}` |

- **AssistantAskReq**：`message`(1-2000 字符，本轮提问)。
  `history` **已废弃**：会话上下文改由服务端 checkpointer 按 `thread_id` 维护，前端只需发本轮这一句。
  该字段仅为兼容未更新的客户端而保留，服务端不再读取。
- 响应：`{ "reply": "..." }`。
- `GET /conversation`：`role` ∈ `user`/`ai`（与前端既有契约一致）。已过滤掉工具调用、工具返回与内部 system 上下文，
  前端可直接渲染。首次访问会自动建立会话索引，返回 `{"messages": []}`。
- `DELETE /conversation`：`{"reset": true}` 表示确实清掉了一个已有会话；`{"reset": false}` 表示本来就没有会话（幂等，不视为错误）。
- 错误：AI 服务不可用/无有效返回 → **502**，前端据此回退本地 mock。

**会话持久化机制**

- 状态存在 LangGraph 官方 `AsyncSqliteSaver` 的独立 SQLite 文件里（**不在业务 MySQL 中**）：
  官方只提供 sqlite / postgres 两种 checkpointer 实现，MySQL 无官方支持。
- `thread_id` 由后端按 `user_id` 从 `chat_thread` 表查得（uuid4），**不接受任何外部传入**，
  否则可越权读取他人会话。一用户一会话。
- 绑定 checkpointer 后 LangGraph 会自动累积上下文，因此 `/ask` 只需传本轮消息；
  每轮都重放历史会导致 messages 重复堆叠。
- 重置语义是「删旧快照 + 删旧索引 → 下次分配新 uuid」，而不是复用原 thread：
  换新 id 后即使旧快照没删干净，新会话也必然从空状态开始，正确性不依赖删除操作的完整性。
- 前端不再需要维护 `history`；把 `/assistant/ask` 的 `history` 参数删掉即可，后端已不读。

---

## Agent 工具与数据源

旅行助手（`agents/`）为 async 的 ReAct 智能体，工具注册见 `agents/agent/react_agent.py`：

| 工具 | 能力 | 数据来源 |
| --- | --- | --- |
| `get_user_location` | 按 IP 定位所在城市 | 高德 IP 定位 REST |
| `get_weather` | 指定城市/区县的实况与近 3–4 天预报 | 高德天气 REST |
| `rag_summarize` | 从旅行知识库检索并总结 | 本地 Chroma（`agents/data/*.txt` + DashScope embedding） |
| `search_attraction` | 景点客观事实：地址、坐标、开放时间、门票、评级、所在行政区 | 高德地图 MCP |
| `get_my_itinerary` | **当前登录用户自己的**行程：计划名/目的地/日期/人数/总预算/状态 + 每天的景点游玩顺序 | 本库 `plans` + `day_plans` |

**工具的组织方式（约定，新增工具请照此办理）**：
- `@tool` 声明与 `description` **统一写在 `agents/tools/agent_tools.py`**，`react_agent.py` 只从这一处 import。
- 实现放在各自的 `*_tools.py` 里（`attraction_tools.py` / `itinerary_tools.py`），由 `agent_tools.py` 里的薄包装调用——与既有 `rag_summarize → rag.rag_summarize` 的形式一致，实现可以脱离 langchain 单独测试。

**行程工具的身份传递**（实现见 `agents/tools/itinerary_tools.py`、`app/repository/itinerary_repo.py`）：
- `user_id` 由 `POST /assistant/ask` 的鉴权结果写入 **ContextVar**，工具内部读取；**不作为工具参数暴露给模型**，否则"帮我查 user_id=5 的行程"这类话术就能越权。
- 工具**不接受 plan_id**，只接受计划名/目的地关键字，由服务端在该用户自己的计划里匹配。
- `agents/` 不反向依赖 `app/`：数据加载器由 `assistant_service` 通过 `set_itinerary_loader()` 注入。
- 只读已入路线的 `attractions`，不读 `candidate_cards`（看过但没选的，混进去会让模型误以为已在行程里）。
- 输出不含景点描述；需要景点介绍时由模型另调 `rag_summarize`。

**两个数据源的分工**（提示词中已固化，见 `agents/prompts/main_prompt.txt`）：
- 攻略类（预算、建议时长、最佳季节、玩法）→ `rag_summarize`
- 事实类（在哪、几点开门、门票、评分）→ `search_attraction`
- 两者可组合；都查不到时要求模型如实说明，**不得编造地址/开放时间/票价**。

**MCP 接入说明**（实现见 `agents/mcp/client.py`、`agents/tools/attraction_tools.py`）：
- 高德 MCP 端点 `https://mcp.amap.com/mcp?key=<AMAP_API_KEY>`，走 **streamable-http**（SSE 在 mcp 1.30 下回连 POST 会失败）。
- 对外只暴露 `search_attraction` 一个工具，模型不必关心底层是哪个 MCP。
- 高德返回的同名噪音（如「清水寺」→「清水县城关清真寺」、「埃菲尔铁塔」→「世界公园-埃菲尔铁塔」）按 **POI 名称首段匹配 + typecode 11xx（风景名胜）** 过滤，并附候选清单供模型核对。
- 未命中缓存时单次约 1.5–2.5s（一次建连 + search/detail 两次调用），结果缓存 10 分钟。
- **已知限制**：高德对境外景点基本无覆盖（返回国内重名或空结果），这类问题统一回答"暂未收录"。

环境变量（`.env`）：

| 变量 | 必填 | 说明 |
| --- | --- | --- |
| `AMAP_API_KEY` | 是 | 高德 Web 服务 key，REST 与 MCP 共用 |
| `DASHSCOPE_API_KEY` | 是 | 通义千问 + embedding |
| `DATABASE_URL` | 是 | `mysql+aiomysql://...` |
| `SECRET_KEY` | 是 | JWT 签名密钥 |
| `AMAP_MCP_URL` | 否 | 覆盖高德 MCP 端点（默认由 key 自动拼接） |
| `CHECKPOINT_DB_PATH` | 否 | 会话 checkpoint 的 SQLite 路径。默认 `<项目根>/data/checkpoints.db`（本地开发）。**线上必须指到代码目录之外**，如 `/opt/journey-data/checkpoints.db`——本项目按 tar.gz 覆盖 `/opt/journey-api` 部署，文件放在代码目录里会随更新丢失，用户历史全部清空 |

---

> **Agent（AI）相关接口共 4 个**：`POST /plans/{plan_id}/days`（生成单日计划）、`POST /assistant/ask`（旅行助手问答）、
> `GET /assistant/conversation`（读会话历史）与 `DELETE /assistant/conversation`（重置会话）。
> 均经由后端 `app/services/` 调用 `agents/` 子项目；`generated_days` 等"已生成几分之几"类派生数据来自已落库的 `day_plans` 行，而非 Agent 生成动作本身。
