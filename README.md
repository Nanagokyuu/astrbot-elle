# AstrBot Elle — 拟人陪伴运行时架构与核心实现

> 一套围绕**单一拟人陪伴角色**构建的 **「宿主引擎 + 角色内核 + 站点适配 + 对话节拍 + 离线生活」** 五层协同系统。
> 本仓库展示 Elle V4 的核心架构蓝图、从 V3 失败中提炼的工程红线，以及**脱敏后可独立运行单元测试的精选核心源码**。

---

## 核心定位与设计哲学

市面上大多数聊天机器人是**“无状态问答壳 + 提示词堆叠”**：每轮临时拼人设、多个插件各自决策、对话不改变角色自己的生活状态。

**Elle V4 选择了一条完全不同的工程路线**：

1. **单一事实主脑（Single Source of Truth）**
   - 角色的作息、心情、离线浏览、日记、图库与未竟话题（Open Loops）统一沉淀在唯一的 `SQLite` 状态库中。
   - **严禁双脑分裂**：任何外挂调度插件在没有主脑状态支撑时，绝不允许回退到无状态模板“胡编经历”。
2. **单一生活时区（Single Life Timezone）**
   - 角色的生活时钟、清醒窗口、日记日期与个人空间时钟永久锁定单一生活时区（如 `Europe/Paris`），杜绝跨时区口吻撕裂。
3. **跨轮时间可追溯（Timestamped Writeback）**
   - 所有异步/主动发出的消息写回宿主对话历史时，必须携带明确的本地时间戳标记（如 `[主动发起对话 @ 本地时间 MM-DD HH:MM]`），彻底根除数小时后主脑否认自己说过的话（Self-Denial）。
4. **零正则异构语义安全盾（Zero-Regex Semantic Guard）**
   - 放弃脆弱的关键词正则黑名单，采用“极简问候零开销放行 + 入站轻量模型并发分类 + 按需出站联合终审”的双模型异构防线。
5. **线下单测全绿 ≠ 线上像人**
   - 离线单测只验证管线不报错；真实拟人感取决于**真模型路由稳定性、短时群聊防复读、以及分享段子时不因压字数而砍掉铺垫**。

---

## 独立插件生态（External Plugins）

本系统将通用对话节拍、主动调度与自进化能力解耦为三个独立开源插件，通过版本化契约与角色适配层（Bridge）协作，**不在本仓库重复拷贝插件源码**：

| 插件 | 协议契约 | 职责 | 仓库 |
|---|---|---|---|
| **BubbleFlow** | `bubble-flow.v1` | 分级防抖、思考期无声抢占与历史回滚（`preempt_before_send`）、安全标点拆泡 | `astrbot_plugin_bubble_flow` |
| **Natural Proactive** | `natural-proactive.v1` | 跨会话主动调度壳、冷却/退避、禁用 sourced 无状态兜底 | [`Nanagokyuu/astrbot_plugin_natural_proactive`](https://github.com/Nanagokyuu/astrbot_plugin_natural_proactive) |
| **EvolveGate** | `evolve-gate.v1` | L0 有界参数自进化与回归门禁 | `astrbot_plugin_evolve_gate` |

---

## 总体架构与消息流水线

### 五层协同架构

```mermaid
flowchart TB
    User["IM 客户端 (QQ / Telegram)"] <--> Adapter["协议适配端 (OneBot v11 / TG)"]
    Adapter <--> Host["AstrBot Core (主对话模型 + Fallback 路由)"]

    subgraph Plugins["独立插件层 (通过协议契约解耦)"]
        Bridge["Bridge 适配层<br/>唯一角色上下文注入 & 唯一主动内容源"]
        Bubble["BubbleFlow<br/>防抖 / 思考期抢占 / 拆泡"]
        Proactive["Natural Proactive<br/>纯调度壳（禁用无状态回退）"]
        Evolve["EvolveGate<br/>有界参数演进"]
    end

    Host --> Bridge & Bubble & Proactive & Evolve
    Bridge <-->|"bubble-flow.v1"| Bubble
    Bridge <-->|"natural-proactive.v1"| Proactive
    Bridge <-->|"evolve-gate.v1"| Evolve

    subgraph Core["elle_core (单一权威状态内核)"]
        State[("SQLite 状态库<br/>心境 / 日记 / 课题 / 主动分享 / 安全计数")]
        Mood["五维心境 & 生活闭环"]
        Guard["零正则语义安全盾"]
    end

    Bridge --> Core
    UI["Liquid Glass 门户预览<br/>主页 / 数字空间 / 用量面板"] -.->|"Mock / 只读视图"| Core
```

### 单次入站消息处理流水线

```mermaid
sequenceDiagram
    participant U as 用户
    participant E as Bridge + elle_core
    participant B as BubbleFlow
    participant L as AstrBot + LLM

    U->>E: 发送消息 (1..N 条)
    Note over E,B: 入站阶段：安全并发分类 + 媒体预处理 → BubbleFlow 防抖网关
    E->>B: 放行进入防抖/合批窗口
    B-->>L: 启动本轮生成 (若飞行中来新消息则入队触发抢占)

    Note over E,L: 请求阶段：注入关系分层 / 五维心境 / 语感切片 / 裁剪重型工具
    E->>L: 组装上下文并生成草稿
    Note over E,B: 出站阶段：安全联合终审 → 思考期抢占判断 → 安全拆泡
    alt 思考期收到新插话 (尚未发出任何气泡)
        B->>B: Preempt-Before-Send: 清空输出并回滚草稿历史
        B->>L: 合并原轮与新消息重跑唯一一轮
    else 正常发送
        E->>B: 出站语义终审通过
        B->>U: 标点拆泡分段发出
    end
```

---

## 仓库结构与精选源码导览

本仓库经过彻底脱敏，**剥离了全部私人账号、真实好友关系、私密语料与平台对抗细节**，仅保留最值得参考的架构设计与精选核心模块：

```text
astrbot-elle/
├── README.md                  # 项目总览、架构图与设计理念
├── docs/
│   ├── ARCHITECTURE.md        # 单脑状态机、三库协同、Hook 编排与架构红线
│   ├── LESSONS_FROM_V3.md     # 从 V3 失败（M1–M7、双脑分裂、自述否认）到 V4 的演进复盘
│   └── SAFETY_DESIGN.md       # 零正则双模型语义安全盾架构说明
├── elle_core/                 # 精选脱敏核心模块
│   ├── llm.py                 # 轻量 LLM 客户端与 usage_context 契约
│   ├── runtime_config.py      # SQLite 热配置表与变更审计日志
│   ├── world_pulse.py         # 多维心境调制器（天气 / 浏览 / 节律 / 留白率）
│   ├── safety_guard.py        # 零正则双模型并发安全盾骨架
│   └── usage_pricing.py       # 多模型 Token 计费与预算估算
├── bridge_example/            # 脱敏 Bridge 接入范例
│   └── bridge_patterns.py     # 跨插件动态类解析、出站锁与带时间戳写回范例
├── ui_showcase/               # Liquid Glass 静态前端预览（SVG 折射/色散 + 暗黑模式）
│   ├── home_preview.html      # 公开名片主页预览
│   ├── space_preview.html     # 个人数字空间预览
│   └── usage_preview.html     # API 用量遥测面板预览
├── examples/
│   └── persona.example.yaml   # 虚构示例角色配置（替代真实角色设定）
└── tests/                     # 精选模块的独立单元测试（Mock 客户端，直接可跑）
    └── test_core_patterns.py
```

---

## 快速验证精选模块

仓库内的精选模块与单元测试不依赖真实密钥或数据库即可运行：

```bash
python3 -m pytest tests/ -q
```

---

## 文档延伸阅读

- [系统架构与红线详解](docs/ARCHITECTURE.md)
- [V3 失败复盘与 V4 演进对照](docs/LESSONS_FROM_V3.md)
- [零正则语义安全盾设计](docs/SAFETY_DESIGN.md)
