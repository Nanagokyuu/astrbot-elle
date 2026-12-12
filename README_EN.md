# AstrBot Elle — Custom Companion Runtime for Éléonore

**Language**: [中文](README.md) · English

> **Marie-Éléonore Hortensia de Noirmoutier** (Éléonore / Elle / Marie) — a bespoke anthropomorphic companion runtime built on top of [AstrBot](https://github.com/AstrBotDevs/AstrBot).
> **This is neither a general-purpose chatbot framework nor a multi-tenant template.** It is crafted exclusively around a single character living in Paris's 4th arrondissement; this public repository shares her system architecture, postmortems from V3 through V4.5, and sanitized core modules.

- **Public Homepage**: [`https://mllenoir.com`](https://mllenoir.com) (live Parisian clock & weather, current focus, diary scraps, curated gallery)
- **Digital Space**: [`https://space.mllenoir.com`](https://space.mllenoir.com) (autonomous life projects, notes, gallery, diaries, browsing journal)
- **Studio Monograph**: [`https://mllenoir.lyraster.com`](https://mllenoir.lyraster.com)

---

## Why This Custom Architecture Exists

Conventional chatbots reduce companionship to a stateless prompt plus chat history. To make Éléonore feel genuinely alive rather than a wrapped assistant, V4.5 enforces seven architectural principles:

1. **True Single Source of Truth (Zero Split-Brain)**
   - Her routine, deterministic Paris cycle clock, five-dimensional mood palette, offline browsing, artist canonical-name registry, diaries, and proactive shares live in one authoritative `SQLite` brain. Legacy third-party companion plugins were completely uninstalled to eliminate hidden dual databases and conflicting state.
   - **No ungrounded fallback**: when an external source planner is registered, the proactive scheduler must never fall back to stateless template generation.
2. **Single Life Timezone (`Europe/Paris`)**
   - Wake windows, diaries, cycle clock, browsing rhythm, and public space clocks are permanently locked to `Europe/Paris`.
3. **Timestamped Writeback & Clean Dialogue History**
   - Every proactive message written back into host conversation history carries an explicit Paris timestamp (`[主动发起对话 @ 巴黎时间 MM-DD HH:MM]`), and trailing unanswered proactive monologues are stripped when reading recent turns—preventing both self-denial hours later and self-echoing ignored messages.
4. **Empathy-First Two-Stage Proactive Iron Gate (Zero Template Fallback)**
   - Private outreach strictly maintains restrained pacing (`<= 2/day` for owner/close friends, `2h` cooldown, `30m` post-chat silence, `<= 2` unanswered) and bans blind late-night tweet dumps, AI work-report broadcasts, and filler small talk.
   - Every candidate must pass **Stage 1 (Empathy-Aware Composer — `claude-sonnet-5.5`)** with an explicit `send: false` veto right, Paris clock awareness, and real artist names, followed by **Stage 2 (Blind Cold-Reader Critic — `meta/muse-ember-1.1`, fail-closed)**, which is deliberately blinded to internal source material and inspects only what the recipient actually sees on their screen across five required boolean checks. Any rejection or error returns silence—never a robotic fallback template.
5. **Zero-Regex Heterogeneous Semantic Safety Guard**
   - Replaces brittle keyword blacklists with fast-path greetings + concurrent stateless semantic classification + on-demand outbound review.
6. **Keep Labels in the Drawer (On-Demand Persona Recall)**
   - Avoids stuffing rigid labels or sensitive age strings into every system prompt; recalls personal facts and artist pen names only when relevant, keeping everyday dialogue natural and unstrained.
7. **Green Unit Tests ≠ Human-Grade Production Behavior**
   - Major proactive or persona changes require live-database adversarial evaluations against real models plus post-deploy log and SQLite verification.

---

## External Plugin Ecosystem

To escape V3's tangle of 17 stateful plugins colliding with one another, generic conversational pacing, proactive scheduling, and bounded parameter tuning are separated into three open-source plugins connected to Elle's bridge via versioned contracts:

| Plugin | Contract | Responsibility | Repository |
|---|---|---|---|
| **BubbleFlow** | `bubble-flow.v1` | Tiered private/group debounce, `preempt_before_send` draft rollback, punctuation-safe bubble splitting | [`Nanagokyuu/astrbot_plugin_bubble_flow`](https://github.com/Nanagokyuu/astrbot_plugin_bubble_flow) |
| **Natural Proactive** | `natural-proactive.v1` | Cross-session pacing shell, cooldown/backoff, timestamp snapshots, no stateless fallback when sourced | [`Nanagokyuu/astrbot_plugin_natural_proactive`](https://github.com/Nanagokyuu/astrbot_plugin_natural_proactive) |
| **EvolveGate** | `evolve-gate.v1` | Bounded L0 parameter evolution & offline regression gate | [`Nanagokyuu/astrbot_plugin_evolve_gate`](https://github.com/Nanagokyuu/astrbot_plugin_evolve_gate) |

---

## Architecture & Message Pipeline

### Five-Layer Collaborative Architecture (True Single Brain)

```mermaid
flowchart TB
    User["IM Client (QQ / Telegram)"] <--> Adapter["Protocol Adapter (OneBot v11 / TG)"]
    Adapter <--> Host["AstrBot Core (Primary Chat Model + Fallback Chain)"]

    subgraph Plugins["External Plugins (Contract-Decoupled)"]
        Bridge["Elle Bridge<br/>Sole Context Injector & Sole Proactive Source"]
        Bubble["BubbleFlow<br/>Debounce / Preempt-Before-Send / Bubbles"]
        Proactive["Natural Proactive<br/>Pacing Shell (No Stateless Fallback)"]
        Evolve["EvolveGate<br/>Bounded Parameter Tuning"]
    end

    Host --> Bridge & Bubble & Proactive & Evolve
    Bridge <-->|"bubble-flow.v1"| Bubble
    Bridge <-->|"natural-proactive.v1"| Proactive
    Bridge <-->|"evolve-gate.v1"| Evolve

    subgraph Core["elle_core (Single Authoritative Brain)"]
        State[("SQLite State Store<br/>Mood / Native Cycle Clock / Diary / Gallery / Projects / Dedup")]
        Mood["5D Mood Engine & V4.5 Two-Stage Empathy Proactive Gate"]
        Guard["Zero-Regex Semantic Safety Guard"]
    end

    Bridge --> Core
    UI["Public Portals<br/>mllenoir.com · space.mllenoir.com"] -.->|"Read-Only"| Core
```

### Heterogeneous Model Routing & Failover

```mermaid
flowchart LR
    subgraph CHAT["Real-Time QQ / TG Failover Chain"]
        C1["1. gemini-4-hydrogen<br/>Primary · Low Latency · Web Search"] -->|"Outage / Timeout"| C2["2. claude-sonnet-5.5<br/>Independent Route · High Fidelity"]
        C2 -->|"Safety False-Positive"| C3["3. grok-4.7<br/>Edgy-Banter Fallback"]
        C3 -->|"Extreme Failover"| C4["4. deepseek-flash<br/>Direct Last-Resort Fallback"]
    end

    subgraph PROACTIVE["V4.5 Empathy-First Private Proactive Gate"]
        PR_IN["Curated Candidate + Paris Clock + Artist Name"] --> PR_1["Stage 1: claude-sonnet-5.5<br/>4-Point Perspective Check + send:false Veto"]
        PR_1 -->|"Draft + Attached Media Only<br/>(Source Blinded)"| PR_2["Stage 2: meta/muse-ember-1.1<br/>Blind Cold-Reader Critic (Fail-Closed)"]
        PR_2 -->|"Any Failure / Veto"| PR_NO["Silence · Zero Template Fallback"]
    end

    subgraph PROSE["Low-Frequency Literary Outputs"]
        P_IN["Nightly Diary · French Letters · Project Notes<br/>QZone · French X Musings"] --> P_M["claude-sonnet-5.5"]
        P_M -.->|"Seamless Fallback"| MM_M
    end

    subgraph GEM["Multimodal & Corpus Distillation"]
        MM_IN["Illustration Vision · Native Audio/Video<br/>Meme Curation"] --> MM_M["gemini-4-hydrogen"]
        DIST_IN["Authentic Corpus Distillation<br/>Weekly Self-Audit Review"] --> DIST_M["gemini-4-carbon"]
    end

    subgraph LIGHT["Semantic Judge · Fast Triage · Embeddings"]
        M_IN["Concurrent Safety Judge<br/>Artist Name & Conservative Role Classifier"] --> M_M["meta/muse-ember-1.1"]
        M_M -.->|"Auto Fallback"| MM_M
        L_IN["Community Triage · Closing Detection<br/>Batch French Translation"] --> L_M["deepseek-flash"]
        E_IN["Voice Slices / Memes / Gallery Search"] --> E_M["BAAI/bge-m3"]
    end
```

---

## Running Local Core Tests

The sanitized modules and unit tests run offline with zero API keys or production databases:

```bash
python3 -m pytest tests/ -q
```

---

## Further Reading

- [System Architecture & Seven Redlines (ZH)](docs/ARCHITECTURE.md)
- [Lessons from V3 & Three Production Incidents through V4.5 (ZH)](docs/LESSONS_FROM_V3.md)
- [Zero-Regex Semantic Safety Guard Design (ZH)](docs/SAFETY_DESIGN.md)
