# AstrBot Elle — 艾莉诺尔（Éléonore）定制化陪伴运行时

**Language**: 中文 · [English](README_EN.md)

> **Marie-Éléonore Hortensia de Noirmoutier**（艾莉诺尔 / 艾莉 / 玛丽）—— 基于 [AstrBot](https://github.com/AstrBotDevs/AstrBot) 深度定制的拟人陪伴系统。
> **这不是一个通用聊天机器人框架，也不面向多租户开箱即用**；它只围绕单一角色（住在巴黎第四区的 14 岁少女）构建，本仓库用于公开展示她的整体系统设计、V3→V4.5 演进复盘（含三次生产事故教训）与部分脱敏核心源码。

- **公开主页**：[`https://mllenoir.com`](https://mllenoir.com)（公开名片、巴黎实时时钟与天气、此刻专注态、手账与画墙）
- **独立数字空间**：[`https://space.mllenoir.com`](https://space.mllenoir.com)（自主探索课题、手账碎片、精选画库、日记与冲浪记录）
- **创作者幕后手记**：[`https://mllenoir.lyraster.com`](https://mllenoir.lyraster.com)

---

## 为什么做这套定制化架构

普通的聊天机器人往往是“**人设 Prompt + 聊天记录**”的无状态问答壳。为了让艾莉诺尔像一个真实生活着的人而不是“套壳 AI”，V4.5 围绕七条工程原则进行了深度定制：

1. **彻底单一事实主脑（True Single Brain，零双脑残余）**
   - 艾莉诺尔的作息、原生巴黎周期钟、五维心境、离线冲浪、画师真名库、日记与主动分享全部统一沉淀在唯一的 `SQLite` 状态库中；已彻底卸载遗留第三方陪伴插件，实现物理级两库协同（角色主脑 + 宿主会话）。
   - **严禁双脑分裂**：任何外挂调度插件在没有 `elle_core` 真实状态支撑时，绝不允许回退到无状态模板胡编经历。
2. **单一生活时区（`Europe/Paris`）**
   - 她的作息、清醒主动窗口、日记日期、周期钟与个人空间时钟永久锁定 `Europe/Paris`，杜绝跨时区口吻撕裂。
3. **跨轮时间可追溯（Timestamped Writeback）**
   - 所有异步/主动发出的消息写回宿主对话历史时，强制携带巴黎时间戳（`[主动发起对话 @ 巴黎时间 MM-DD HH:MM]`），同时读取近期真实对话时剥离末尾无人回复的自言自语，彻底根除自述否认与自我复读。
4. **主动消息换位思考铁门与零模板兜底（Empathy-First Two-Stage Iron Gate）**
   - 严守“宁静勿扰”的克制节拍，彻底废除半夜盲抓动态、AI 工作汇报与无料凑数冒泡。
   - 每条私聊主动必经 **Stage 1 换位撰写器**（显式 `send: false` 一票否决权 + 实时巴黎时钟 + 画师真名）与 **Stage 2 盲审冷读裁判**（故意隐藏原帖，只看收信人手机上真正会收到的气泡与附带实体媒体，五项全真才放行，fail-closed）；任何失败或否决一律保持沉默，**绝不降级发送机械模板**。
5. **零正则异构语义安全盾（Zero-Regex Semantic Guard）**
   - 放弃脆弱的关键词正则黑名单，采用“极简问候零开销放行 + 入站轻量语义模型并发分类 + 按需出站联合终审”的异构防线。
6. **把设定收进抽屉（On-Demand Persona Recall）**
   - 不在每轮日常系统提示词里硬塞年龄数字或生硬标签，只在被明确问及或检索命中时按需召回真实记忆与画师真名，避免模型说教与过度拘谨。
7. **线下单测全绿 ≠ 线上像人**
   - 离线单测只验证管线不报错；重大主动与人设重构必须经过基于真实数据库的真实模型对抗评测与线上日志/落库实证验收。

---

## 独立插件生态（External Plugins）

为了避免 V3 时期“17 个插件各自持有状态、互相踩踏”的泥潭，我将通用对话节拍、主动调度与参数演进拆分为三个独立开源插件，通过版本化协议契约与艾莉诺尔的专属适配层（Bridge）协作：

| 插件 | 协议契约 | 职责 | 仓库 |
|---|---|---|---|
| **BubbleFlow** | `bubble-flow.v1` | 私聊/群聊分级防抖、思考期无声抢占与历史回滚（`preempt_before_send`）、安全标点拆泡 | [`Nanagokyuu/astrbot_plugin_bubble_flow`](https://github.com/Nanagokyuu/astrbot_plugin_bubble_flow) |
| **Natural Proactive** | `natural-proactive.v1` | 跨会话主动调度壳、冷却/退避、时间戳快照与禁 sourced 无状态兜底 | [`Nanagokyuu/astrbot_plugin_natural_proactive`](https://github.com/Nanagokyuu/astrbot_plugin_natural_proactive) |
| **EvolveGate** | `evolve-gate.v1` | L0 有界参数自进化与回归门禁 | [`Nanagokyuu/astrbot_plugin_evolve_gate`](https://github.com/Nanagokyuu/astrbot_plugin_evolve_gate) |

---

## 总体架构与消息流水线

### 五层协同架构（真单脑 · 两库协同）

```mermaid
flowchart TB
    User["IM 客户端 (QQ / Telegram)"] <--> Adapter["协议适配端 (OneBot v11 / TG)"]
    Adapter <--> Host["AstrBot Core (主对话模型 + Fallback 路由)"]

    subgraph Plugins["独立插件层 (通过协议契约解耦)"]
        Bridge["Elle Bridge<br/>唯一角色上下文注入 & 唯一主动内容源"]
        Bubble["BubbleFlow<br/>防抖 / 思考期抢占 / 拆泡"]
        Proactive["Natural Proactive<br/>纯调度壳（禁用无状态回退）"]
        Evolve["EvolveGate<br/>有界参数演进"]
    end

    Host --> Bridge & Bubble & Proactive & Evolve
    Bridge <-->|"bubble-flow.v1"| Bubble
    Bridge <-->|"natural-proactive.v1"| Proactive
    Bridge <-->|"evolve-gate.v1"| Evolve

    subgraph Core["elle_core (艾莉诺尔唯一权威主脑)"]
        State[("SQLite 状态库<br/>心境 / 原生周期钟 / 日记 / 画库 / 课题 / 主动去重")]
        Mood["五维心境 & V4.5 两段式换位主动铁门"]
        Guard["零正则语义安全盾"]
    end

    Bridge --> Core
    UI["公开门户<br/>mllenoir.com · space.mllenoir.com"] -.->|"只读展示"| Core
```

### 单次入站消息处理流水线

```mermaid
sequenceDiagram
    participant U as 好友 / 群友
    participant E as Elle Bridge + elle_core
    participant B as BubbleFlow
    participant L as AstrBot + LLM

    U->>E: 发送消息 (1..N 条)
    Note over E,B: 入站阶段：安全并发分类 + 媒体预处理 + 自然收尾判定 → BubbleFlow 防抖网关
    E->>B: 放行进入分级防抖/合批窗口
    B-->>L: 启动本轮生成 (若飞行中来新消息则入队触发抢占)

    Note over E,L: 请求阶段：注入关系分层 / 原生周期钟与五维心境 / 语感切片 / 按需记忆 / 裁剪重型工具
    E->>L: 组装上下文并生成草稿
    Note over E,B: 出站阶段：防泄密与出站终审 → 思考期抢占判断 → 安全拆泡
    alt 思考期收到新插话 (尚未发出任何气泡)
        B->>B: Preempt-Before-Send: 清空输出并回滚草稿历史
        B->>L: 合并原轮与新消息重跑唯一一轮
    else 正常发送
        E->>B: 出站语义终审通过
        B->>U: 标点拆泡分段发出
    end
```

---

## 异构模型路由与容灾拓扑

艾莉不依赖单一模型打天下，而是按「延迟敏感度、共情与文笔细腻度、防误杀容灾与成本结构」拆分四类异构模型协同工作：

```mermaid
flowchart LR
    subgraph CHAT["QQ / TG 实时主聊容灾链"]
        C1["1. gemini-4-hydrogen<br/>主力 · 低延迟 · 原生联网"] -->|"网络波动 / 超时"| C2["2. claude-sonnet-5.5<br/>独立线路 · 不掉人设"]
        C2 -->|"安全误杀双拒"| C3["3. grok-4.7<br/>边缘玩笑防误杀兜底"]
        C3 -->|"极端容灾"| C4["4. deepseek-flash<br/>直连终极保底"]
    end

    subgraph PROACTIVE["V4.5 两段式换位思考私聊主动"]
        PR_IN["精选素材 + 巴黎时钟 + 画师真名"] --> PR_1["Stage 1: claude-sonnet-5.5<br/>换位 4 项自检 + send:false 否决权"]
        PR_1 -->|"草稿 + 实体媒体描述<br/>(隐藏原帖)"| PR_2["Stage 2: meta/muse-ember-1.1<br/>盲审冷读裁判 (fail-closed 五项全真)"]
        PR_2 -->|"任一不通过 / 异常"| PR_NO["保持安静 · 零模板兜底"]
    end

    subgraph PROSE["低频高文笔门面"]
        P_IN["睡前日记 · 法语书信 · 课题随笔<br/>QZone 说说 · X 法语随想"] --> P_M["claude-sonnet-5.5"]
        P_M -.->|"异常无感回退"| MM_M
    end

    subgraph GEM["多模态与深度蒸馏"]
        MM_IN["看图审美 · 原生音视频<br/>表情包筛选"] --> MM_M["gemini-4-hydrogen"]
        DIST_IN["真人语料脱敏蒸馏<br/>每周语料库复盘学习"] --> DIST_M["gemini-4-carbon"]
    end

    subgraph LIGHT["语义裁判 · 高频轻量 · 语义向量"]
        M_IN["安全盾并发语义裁判<br/>画师真名与保守身份五分类"] --> M_M["meta/muse-ember-1.1"]
        M_M -.->|"异常自动回退"| MM_M
        L_IN["社区海选 · 收尾判定<br/>空间法语批量翻译"] --> L_M["deepseek-flash"]
        E_IN["语感切片 / 梗 / 图库检索"] --> E_M["BAAI/bge-m3"]
    end
```

---

## 仓库内容与精选源码导览

本仓库已剥离所有私人账号（QQ/群号/TG ID）、好友关系备注、私密语料切片、密钥配置与平台风控对抗细节，仅展示艾莉诺尔的公开设定、系统架构与精选核心源码：

```text
astrbot-elle/
├── README.md                  # 艾莉诺尔项目总览、公开站点、架构图与设计理念
├── README_EN.md               # English overview & architecture
├── docs/
│   ├── ARCHITECTURE.md        # 两库协同、真单脑状态机、Hook 编排与七条工程红线
│   ├── LESSONS_FROM_V3.md     # 从 V3 失败（M1–M7）到 V4.5 三次生产事故的完整演进复盘
│   └── SAFETY_DESIGN.md       # 零正则双模型语义安全盾架构说明
├── elle_core/                 # 精选脱敏核心源码
│   ├── proactive_compose.py   # 主动冒泡合成与受众语气调制
│   ├── proactive_group.py     # 群聊三层在场决策与 3 分钟同词干复读拦截
│   ├── world_pulse.py         # 五维心境调制器（天气 / 冲浪 / 作息节律 / 留白率）
│   ├── safety_guard.py        # 零正则双模型并发安全盾骨架
│   ├── runtime_config.py      # SQLite 热配置表与变更审计日志
│   ├── usage_pricing.py       # 多模型 Token 计费与预算估算
│   └── ...                    # 轻量接口桩（llm / paths / retrieval / store / memes）
├── bridge_example/            # Bridge 核心工程范式
│   └── bridge_patterns.py     # 跨插件动态类解析、出站锁与巴黎时间戳写回
├── ui_showcase/               # 主页 / 独立空间 / 用量面板前端源码
│   ├── home_preview.html      # mllenoir.com 主页前端
│   ├── space_preview.html     # space.mllenoir.com 独立空间前端
│   └── usage_preview.html     # API 用量遥测面板前端
└── tests/                     # 精选核心模块的独立单元测试
    └── test_core_patterns.py
```

---

## 本地运行核心模块测试

精选核心源码与单元测试不依赖真实密钥或线上数据库即可运行：

```bash
python3 -m pytest tests/ -q
```

---

## 延伸阅读

- [系统架构与七条工程红线](docs/ARCHITECTURE.md)
- [V3 失败复盘与 V4.5 三次生产事故教训](docs/LESSONS_FROM_V3.md)
- [零正则语义安全盾设计](docs/SAFETY_DESIGN.md)
