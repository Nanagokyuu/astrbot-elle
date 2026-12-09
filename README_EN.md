# AstrBot Elle — A Customized Companion Runtime for Éléonore

**Language**: [中文](README.md) · English

> **Marie-Éléonore Hortensia de Noirmoutier** (Éléonore / Elle / Marie) — a human-like companion system deeply customized on top of [AstrBot](https://github.com/AstrBotDevs/AstrBot).
> **This is not a general-purpose chatbot framework, and it is not designed to work out of the box for multiple tenants.** It is built around a single character (a 14-year-old girl living in Paris's 4th arrondissement). This repository publicly showcases her overall system design, a V3→V4 evolution retrospective, and selected sanitized core source code.

- **Public homepage**: [`https://mllenoir.com`](https://mllenoir.com) (public profile card, live Paris clock and weather, current focus state, journal, and art wall)
- **Standalone digital space**: [`https://space.mllenoir.com`](https://space.mllenoir.com) (self-directed research topics, journal fragments, curated art gallery, diary, and browsing logs)

---

## Why This Customized Architecture

Ordinary chatbots are often stateless Q&A shells made of "**persona prompt + chat history**". To make Éléonore feel like a person who is actually living a life, rather than a "wrapped AI", V4 is deeply customized around five core principles:

1. **Single Source of Truth**
   - Éléonore's daily routine, five-dimensional mood, offline browsing, diary, art gallery, and unfinished topics (Open Loops) are all consolidated in a single `SQLite` state database.
   - **No split-brain, ever**: no external scheduling plugin may fall back to stateless templates and fabricate experiences when it lacks real `elle_core` state to draw on.
2. **A Single Living Timezone (`Europe/Paris`)**
   - Her routine, awake proactive-messaging windows, diary dates, and personal-space clock are permanently locked to `Europe/Paris`, eliminating tonal fractures across time zones.
3. **Traceable Time Across Turns (Timestamped Writeback)**
   - Whenever an asynchronous or proactive message is written back into the host conversation history, it must carry a Paris timestamp (`[主动发起对话 @ 巴黎时间 MM-DD HH:MM]`, i.e. "proactive conversation @ Paris time"). This eliminates the problem of the main brain denying, hours later, something it said (Self-Denial).
4. **Zero-Regex Heterogeneous Semantic Guard**
   - Instead of brittle keyword-regex blocklists, it uses a dual-model heterogeneous defense: zero-overhead pass-through for minimal greetings, concurrent lightweight-model classification on inbound messages, and on-demand joint final review on outbound messages.
5. **Green Offline Tests ≠ Human-Like in Production**
   - Offline unit tests only verify that the pipeline doesn't error out. Real human-likeness depends on the stability of the main chat model, short-window anti-repetition in group chats, and preserving the full setup when sharing jokes or puns, rather than crushing them into "half a riddle".

---

## External Plugin Ecosystem

To avoid the V3-era quagmire of "17 plugins each holding their own state and trampling one another", I split generic conversation pacing, proactive scheduling, and parameter evolution into three independent open-source plugins. They cooperate with Éléonore's dedicated adapter layer (the Bridge) through versioned protocol contracts:

| Plugin | Protocol Contract | Responsibility | Repository |
|---|---|---|---|
| **BubbleFlow** | `bubble-flow.v1` | Tiered debouncing, silent preemption during thinking with history rollback (`preempt_before_send`), safe punctuation-based bubble splitting | [`Nanagokyuu/astrbot_plugin_bubble_flow`](https://github.com/Nanagokyuu/astrbot_plugin_bubble_flow) |
| **Natural Proactive** | `natural-proactive.v1` | Cross-session proactive scheduling shell, cooldown/backoff, sourced stateless fallback disabled | [`Nanagokyuu/astrbot_plugin_natural_proactive`](https://github.com/Nanagokyuu/astrbot_plugin_natural_proactive) |
| **EvolveGate** | `evolve-gate.v1` | L0 bounded parameter self-evolution with regression gating | [`Nanagokyuu/astrbot_plugin_evolve_gate`](https://github.com/Nanagokyuu/astrbot_plugin_evolve_gate) |

---

## Overall Architecture and Message Pipeline

### Five-Layer Collaborative Architecture

```mermaid
flowchart TB
    User["IM Client (QQ / Telegram)"] <--> Adapter["Protocol Adapter (OneBot v11 / TG)"]
    Adapter <--> Host["AstrBot Core (Main Chat Model + Fallback Routing)"]

    subgraph Plugins["Independent Plugin Layer (decoupled via protocol contracts)"]
        Bridge["Elle Bridge<br/>Sole character-context injector & sole proactive-content source"]
        Bubble["BubbleFlow<br/>Debounce / Thinking-time preemption / Bubble splitting"]
        Proactive["Natural Proactive<br/>Pure scheduling shell (stateless fallback disabled)"]
        Evolve["EvolveGate<br/>Bounded parameter evolution"]
    end

    Host --> Bridge & Bubble & Proactive & Evolve
    Bridge <-->|"bubble-flow.v1"| Bubble
    Bridge <-->|"natural-proactive.v1"| Proactive
    Bridge <-->|"evolve-gate.v1"| Evolve

    subgraph Core["elle_core (Éléonore's single authoritative core)"]
        State[("SQLite State DB<br/>Mood / Diary / Topics / Proactive shares / Safety counters")]
        Mood["Five-dimensional mood & proactive content synthesis"]
        Guard["Zero-regex semantic guard"]
    end

    Bridge --> Core
    UI["Public Portals<br/>mllenoir.com · space.mllenoir.com"] -.->|"Read-only display"| Core
```

### Single Inbound Message Processing Pipeline

```mermaid
sequenceDiagram
    participant U as Friend / Group Member
    participant E as Elle Bridge + elle_core
    participant B as BubbleFlow
    participant L as AstrBot + LLM

    U->>E: Send message (1..N messages)
    Note over E,B: Inbound stage: concurrent safety classification + media preprocessing → BubbleFlow debounce gateway
    E->>B: Release into debounce/batching window
    B-->>L: Start this turn's generation (if a new message arrives in flight, it is queued and triggers preemption)

    Note over E,L: Request stage: inject relationship tier / five-dimensional mood / tone snippets / trim heavy tools
    E->>L: Assemble context and generate draft
    Note over E,B: Outbound stage: joint safety review → thinking-time preemption check → safe bubble splitting
    alt New interjection received while thinking (no bubble sent yet)
        B->>B: Preempt-Before-Send: clear output and roll back draft history
        B->>L: Merge original turn with new message and rerun exactly one round
    else Normal send
        E->>B: Outbound semantic review passed
        B->>U: Send in segments, split into bubbles at punctuation
    end
```

---

## Heterogeneous Model Routing and Failover Topology

Elle does not rely on a single model to do everything. Instead, four classes of heterogeneous models work together, split by "latency sensitivity, prose delicacy, false-positive failover, and cost structure":

```mermaid
flowchart LR
    subgraph CHAT["QQ / TG Real-Time Chat Failover Chain"]
        C1["1. gemini-4-hydrogen<br/>Primary · Low latency · Native web access"] -->|"Network jitter / timeout"| C2["2. claude-sonnet-5.5<br/>Independent route · Stays in character"]
        C2 -->|"Double refusal from safety false positive"| C3["3. grok-4.7<br/>Fallback for edgy jokes, avoids false positives"]
        C3 -->|"Extreme failover"| C4["4. deepseek-flash<br/>Direct-connect last resort"]
    end

    subgraph PROSE["Low-Frequency, High-Prose Showcase"]
        P_IN["Bedtime diary · French letters · Topic essays<br/>QZone posts · French musings on X"] --> P_M["claude-sonnet-5.5"]
        P_M -.->|"Seamless fallback on error"| MM_M
    end

    subgraph GEM["Multimodal & Deep Distillation"]
        MM_IN["Image aesthetics · Native audio/video<br/>Sticker filtering"] --> MM_M["gemini-4-hydrogen"]
        DIST_IN["Sanitized distillation of real-person corpus<br/>Weekly corpus review & learning"] --> DIST_M["gemini-4-carbon"]
    end

    subgraph LIGHT["Semantic Judge · Lightweight Screening · Vectors"]
        M_IN["Concurrent safety guard judge<br/>Artist name & account-role parsing"] --> M_M["meta/muse-ember-1.1"]
        M_M -.->|"Seamless fallback on error"| MM_M
        L_IN["Community screening · Wrap-up detection<br/>Batch French translation for the space"] --> L_M["deepseek-flash"]
        E_IN["Tone snippet / meme / gallery retrieval"] --> E_M["BAAI/bge-m3"]
    end
```

---

## Repository Contents and Guide to Selected Source Code

This repository has been stripped of all private accounts (QQ/group numbers/TG IDs), friend relationship notes, private corpus slices, key configurations, and platform risk-control countermeasure details. It shows only Éléonore's public persona, system architecture, and selected core source code:

```text
astrbot-elle/
├── README.md                  # Project overview, public sites, architecture diagrams, and design philosophy
├── docs/
│   ├── ARCHITECTURE.md        # Three-database collaboration, single-brain state machine, hook orchestration, and four engineering red lines
│   ├── LESSONS_FROM_V3.md     # Retrospective from V3 failures (M1–M7, split-brain, self-denial) to V4
│   └── SAFETY_DESIGN.md       # Architecture of the zero-regex dual-model semantic guard
├── elle_core/                 # Selected sanitized core source
│   ├── proactive_compose.py   # Proactive bubble composition (joke setup preservation, audience tone modulation)
│   ├── proactive_group.py     # Three-tier group-chat presence decisions and 3-minute same-stem repetition blocking
│   ├── world_pulse.py         # Five-dimensional mood modulator (weather / browsing / daily rhythm / silence rate)
│   ├── safety_guard.py        # Skeleton of the zero-regex dual-model concurrent safety guard
│   ├── runtime_config.py      # SQLite hot-config table and change audit log
│   ├── usage_pricing.py       # Multi-model token billing and budget estimation
│   └── ...                    # Lightweight interface stubs (llm / paths / retrieval / store / memes)
├── bridge_example/            # Core Bridge engineering patterns
│   └── bridge_patterns.py     # Cross-plugin dynamic class resolution, outbound lock, and Paris-timestamp writeback
├── ui_showcase/               # Frontend source for homepage / standalone space / usage dashboard
│   ├── home_preview.html      # Frontend for the mllenoir.com homepage
│   ├── space_preview.html     # Frontend for the space.mllenoir.com standalone space
│   └── usage_preview.html     # Frontend for the API usage telemetry dashboard
└── tests/                     # Standalone unit tests for selected core modules
    └── test_core_patterns.py
```

---

## Running the Core Module Tests Locally

The selected core source and unit tests run without real keys or a production database:

```bash
python3 -m pytest tests/ -q
```

---

## Further Reading

- [Architecture and Red Lines in Detail](docs/ARCHITECTURE.md)
- [V3 Failure Retrospective and V4 Evolution Comparison](docs/LESSONS_FROM_V3.md)
- [Zero-Regex Semantic Guard Design](docs/SAFETY_DESIGN.md)
