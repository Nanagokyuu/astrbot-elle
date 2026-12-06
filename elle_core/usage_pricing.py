"""Versioned USD pricing table and cost calculation engine for Elle V4 API usage."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

_UTC = timezone.utc

# Each entry: canonical model key -> metadata + schedule rules (USD per 1M tokens).
# Effective timestamps are UTC epoch boundaries.
DEFAULT_MODEL_CATALOG: dict[str, dict[str, Any]] = {
    "gemini-4-hydrogen": {
        "display_name": "Gemini 4 Hydrogen",
        "provider": "Google Gemini",
        "billing_note": "Standard rate ($1.50 in / $0.075 cached / $7.50 out+think per 1M)",
        "tiers": [
            {
                "since_ts": 0,
                "until_ts": None,
                "input_per_1m": 1.50,
                "cached_per_1m": 0.075,
                "output_per_1m": 7.50,
            }
        ],
    },
    "gemini-4-carbon": {
        "display_name": "Gemini 4 Carbon",
        "provider": "Google Gemini",
        "billing_note": "Intro $2/$10 through 2026-11-30 UTC; $4/$20 starting 2026-12-01 UTC",
        "tiers": [
            {
                "since_ts": 0,
                "until_ts": int(datetime(2026, 12, 1, 0, 0, tzinfo=_UTC).timestamp()),
                "input_per_1m": 2.00,
                "cached_per_1m": 0.10,
                "output_per_1m": 10.00,
            },
            {
                "since_ts": int(datetime(2026, 12, 1, 0, 0, tzinfo=_UTC).timestamp()),
                "until_ts": None,
                "input_per_1m": 4.00,
                "cached_per_1m": 0.20,
                "output_per_1m": 20.00,
            },
        ],
    },
    "gemini-4-neon": {
        "display_name": "Gemini 4 Neon",
        "provider": "Google Gemini",
        "billing_note": "Standard rate ($3.00 in / $0.15 cached / $15.00 out+think per 1M)",
        "tiers": [
            {
                "since_ts": 0,
                "until_ts": None,
                "input_per_1m": 3.00,
                "cached_per_1m": 0.15,
                "output_per_1m": 15.00,
            }
        ],
    },
    "gemini-3.8-flash": {
        "display_name": "Gemini 3.8 Flash",
        "provider": "Google Gemini",
        "billing_note": "Intro $0.75/$3.75 through 2026-12-31 UTC; $1.50/$7.50 starting 2027-01-01 UTC",
        "tiers": [
            {
                "since_ts": 0,
                "until_ts": int(datetime(2027, 1, 1, 0, 0, tzinfo=_UTC).timestamp()),
                "input_per_1m": 0.75,
                "cached_per_1m": 0.075,
                "output_per_1m": 3.75,
            },
            {
                "since_ts": int(datetime(2027, 1, 1, 0, 0, tzinfo=_UTC).timestamp()),
                "until_ts": None,
                "input_per_1m": 1.50,
                "cached_per_1m": 0.15,
                "output_per_1m": 7.50,
            },
        ],
    },
    "grok-4.7": {
        "display_name": "Grok 4.7",
        "provider": "xAI",
        "billing_note": "$2.00 in / $0.50 cached / $6.00 out (<200K ctx); doubles above 200K",
        "long_context_threshold": 200_000,
        "tiers": [
            {
                "since_ts": 0,
                "until_ts": None,
                "input_per_1m": 2.00,
                "cached_per_1m": 0.50,
                "output_per_1m": 6.00,
                "long_input_per_1m": 4.00,
                "long_cached_per_1m": 1.00,
                "long_output_per_1m": 12.00,
            }
        ],
    },
    "deepseek-flash": {
        "display_name": "DeepSeek Flash",
        "provider": "DeepSeek",
        "billing_note": "Standard/off-peak avg ~$0.15 in ($0.003 cache hit) / $0.60 out per 1M",
        "tiers": [
            {
                "since_ts": 0,
                "until_ts": None,
                "input_per_1m": 0.15,
                "cached_per_1m": 0.003,
                "output_per_1m": 0.60,
            }
        ],
    },
    "claude-sonnet-5.5": {
        "display_name": "Claude Sonnet 5.5",
        "provider": "Anthropic (Vercel)",
        "billing_note": "$2.00/$10.00 per 1M tokens (cache read $0.10)",
        "tiers": [
            {
                "since_ts": 0,
                "until_ts": None,
                "input_per_1m": 2.00,
                "cached_per_1m": 0.10,
                "output_per_1m": 10.00,
            }
        ],
    },
    "claude-haiku-5.5": {
        "display_name": "Claude Haiku 5.5",
        "provider": "Anthropic (Vercel)",
        "billing_note": "$0.10/$0.50 per 1M tokens (cache read $0.01)",
        "tiers": [
            {
                "since_ts": 0,
                "until_ts": None,
                "input_per_1m": 0.10,
                "cached_per_1m": 0.01,
                "output_per_1m": 0.50,
            }
        ],
    },
    "BAAI/bge-m3": {
        "display_name": "BAAI/bge-m3 (Embedding)",
        "provider": "SiliconFlow",
        "billing_note": "SiliconFlow free-tier embedding ($0.00)",
        "tiers": [
            {
                "since_ts": 0,
                "until_ts": None,
                "input_per_1m": 0.0,
                "cached_per_1m": 0.0,
                "output_per_1m": 0.0,
            }
        ],
    },
}


def canonical_model_name(raw_model: str) -> str:
    """Normalize provider-prefixed model names into catalog keys."""
    m = str(raw_model or "").strip()
    if not m:
        return "unknown"
    low = m.lower()
    if low == "elle-embedding" or "bge-m3" in low:
        return "BAAI/bge-m3"
    if "/" in m:
        prefix, tail = m.split("/", 1)
        if prefix.lower() in ("gemini", "grok", "deepseek", "google", "xai", "openai", "anthropic"):
            m = tail.strip()
            low = m.lower()
    if "claude-sonnet-5.5" in low:
        return "claude-sonnet-5.5"
    if "claude-haiku-5.5" in low:
        return "claude-haiku-5.5"
    if "gemini-4-hydrogen" in low:
        return "gemini-4-hydrogen"
    if "gemini-4-carbon" in low:
        return "gemini-4-carbon"
    if "gemini-4-neon" in low:
        return "gemini-4-neon"
    if "gemini-3.8-flash" in low:
        return "gemini-3.8-flash"
    if "grok-4.7" in low:
        return "grok-4.7"
    if "deepseek-flash" in low or "deepseek-chat" in low:
        return "deepseek-flash"
    return m


def resolve_unit_prices(
    model_name: str,
    *,
    ts: int | None = None,
    prompt_total_tokens: int = 0,
    overrides: dict[str, dict[str, float]] | None = None,
) -> dict[str, float]:
    """Return active USD per-1M rates {input, cached, output} for a call."""
    canon = canonical_model_name(model_name)
    if overrides and isinstance(overrides.get(canon), dict):
        ov = overrides[canon]
        return {
            "input_per_1m": max(0.0, float(ov.get("input_per_1m", 0.0))),
            "cached_per_1m": max(0.0, float(ov.get("cached_per_1m", 0.0))),
            "output_per_1m": max(0.0, float(ov.get("output_per_1m", 0.0))),
        }

    meta = DEFAULT_MODEL_CATALOG.get(canon)
    if not meta:
        return {"input_per_1m": 0.0, "cached_per_1m": 0.0, "output_per_1m": 0.0}

    ref_ts = int(ts or datetime.now(tz=_UTC).timestamp())
    selected = meta["tiers"][-1]
    for tier in meta["tiers"]:
        since = int(tier.get("since_ts") or 0)
        until = tier.get("until_ts")
        if ref_ts >= since and (until is None or ref_ts < int(until)):
            selected = tier
            break

    long_thresh = int(meta.get("long_context_threshold") or 0)
    is_long = bool(long_thresh and prompt_total_tokens > long_thresh)
    return {
        "input_per_1m": float(selected["long_input_per_1m"] if is_long and "long_input_per_1m" in selected else selected["input_per_1m"]),
        "cached_per_1m": float(selected["long_cached_per_1m"] if is_long and "long_cached_per_1m" in selected else selected["cached_per_1m"]),
        "output_per_1m": float(selected["long_output_per_1m"] if is_long and "long_output_per_1m" in selected else selected["output_per_1m"]),
    }


def compute_call_cost_usd(
    model_name: str,
    *,
    input_tokens: int = 0,
    cached_input_tokens: int = 0,
    output_tokens: int = 0,
    thought_tokens: int = 0,
    ts: int | None = None,
    overrides: dict[str, dict[str, float]] | None = None,
) -> dict[str, float]:
    """Compute exact USD cost breakdown including thinking tokens billed at output rate."""
    in_tok = max(0, int(input_tokens or 0))
    cached_tok = max(0, int(cached_input_tokens or 0))
    out_tok = max(0, int(output_tokens or 0))
    think_tok = max(0, int(thought_tokens or 0))

    rates = resolve_unit_prices(
        model_name,
        ts=ts,
        prompt_total_tokens=in_tok + cached_tok,
        overrides=overrides,
    )
    in_cost = (in_tok / 1_000_000.0) * rates["input_per_1m"]
    cached_cost = (cached_tok / 1_000_000.0) * rates["cached_per_1m"]
    out_cost = (out_tok / 1_000_000.0) * rates["output_per_1m"]
    think_cost = (think_tok / 1_000_000.0) * rates["output_per_1m"]
    # Estimate USD saved vs uncached input rate
    cache_saved = (cached_tok / 1_000_000.0) * max(0.0, rates["input_per_1m"] - rates["cached_per_1m"])
    total = in_cost + cached_cost + out_cost + think_cost
    return {
        "total_usd": total,
        "input_usd": in_cost,
        "cached_usd": cached_cost,
        "output_usd": out_cost,
        "thought_usd": think_cost,
        "cache_saved_usd": cache_saved,
    }


def export_effective_pricing_table(
    *,
    ts: int | None = None,
    overrides: dict[str, dict[str, float]] | None = None,
) -> list[dict[str, Any]]:
    """Return editable model pricing entries for the dashboard settings modal."""
    out: list[dict[str, Any]] = []
    ov_map = overrides or {}
    for canon, meta in DEFAULT_MODEL_CATALOG.items():
        rates = resolve_unit_prices(canon, ts=ts, overrides=ov_map)
        out.append(
            {
                "model": canon,
                "display_name": meta["display_name"],
                "provider": meta["provider"],
                "billing_note": meta["billing_note"],
                "is_overridden": canon in ov_map,
                "input_per_1m": rates["input_per_1m"],
                "cached_per_1m": rates["cached_per_1m"],
                "output_per_1m": rates["output_per_1m"],
            }
        )
    for canon, ov in ov_map.items():
        if canon not in DEFAULT_MODEL_CATALOG and isinstance(ov, dict):
            out.append(
                {
                    "model": canon,
                    "display_name": canon,
                    "provider": "Custom",
                    "billing_note": "Custom user pricing override",
                    "is_overridden": True,
                    "input_per_1m": float(ov.get("input_per_1m", 0.0)),
                    "cached_per_1m": float(ov.get("cached_per_1m", 0.0)),
                    "output_per_1m": float(ov.get("output_per_1m", 0.0)),
                }
            )
    return out
