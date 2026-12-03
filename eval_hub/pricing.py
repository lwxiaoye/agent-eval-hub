from __future__ import annotations

from typing import Any

# Reference pricing in USD per 1M tokens (input, output)
DEFAULT_MODEL_PRICING: dict[str, dict[str, float]] = {
    "gpt-4o": {"input_per_1m_usd": 2.50, "output_per_1m_usd": 10.00},
    "gpt-4o-mini": {"input_per_1m_usd": 0.15, "output_per_1m_usd": 0.60},
    "gpt-4.1": {"input_per_1m_usd": 2.00, "output_per_1m_usd": 8.00},
    "gpt-4.1-mini": {"input_per_1m_usd": 0.40, "output_per_1m_usd": 1.60},
    "claude-3-5-sonnet": {"input_per_1m_usd": 3.00, "output_per_1m_usd": 15.00},
    "claude-3-7-sonnet": {"input_per_1m_usd": 3.00, "output_per_1m_usd": 15.00},
    "deepseek-chat": {"input_per_1m_usd": 0.27, "output_per_1m_usd": 1.10},
    "deepseek-reasoner": {"input_per_1m_usd": 0.55, "output_per_1m_usd": 2.19},
    "qwen-max": {"input_per_1m_usd": 1.60, "output_per_1m_usd": 6.40},
    "qwen-plus": {"input_per_1m_usd": 0.40, "output_per_1m_usd": 1.20},
    "qwen-turbo": {"input_per_1m_usd": 0.05, "output_per_1m_usd": 0.20},
    "gemini-2.5-pro": {"input_per_1m_usd": 1.25, "output_per_1m_usd": 10.00},
    "gemini-2.5-flash": {"input_per_1m_usd": 0.15, "output_per_1m_usd": 0.60},
    "default": {"input_per_1m_usd": 0.50, "output_per_1m_usd": 1.50},
}


def resolve_model_pricing(model: str = "", custom_pricing: dict[str, Any] | None = None) -> tuple[float, float]:
    if isinstance(custom_pricing, dict):
        inp = custom_pricing.get("input_per_1m_usd")
        out = custom_pricing.get("output_per_1m_usd")
        if inp is not None and out is not None:
            return float(inp), float(out)

    key = (model or "").strip().lower()
    if key in DEFAULT_MODEL_PRICING:
        p = DEFAULT_MODEL_PRICING[key]
        return p["input_per_1m_usd"], p["output_per_1m_usd"]

    for name, p in DEFAULT_MODEL_PRICING.items():
        if name != "default" and name in key:
            return p["input_per_1m_usd"], p["output_per_1m_usd"]

    d = DEFAULT_MODEL_PRICING["default"]
    return d["input_per_1m_usd"], d["output_per_1m_usd"]


def estimate_cost_usd(
    model: str = "",
    prompt_tokens: int = 0,
    completion_tokens: int = 0,
    total_tokens: int = 0,
    custom_pricing: dict[str, Any] | None = None,
) -> float:
    inp_rate, out_rate = resolve_model_pricing(model, custom_pricing)
    p_tok = max(0, int(prompt_tokens or 0))
    c_tok = max(0, int(completion_tokens or 0))
    t_tok = max(0, int(total_tokens or 0))
    if p_tok == 0 and c_tok == 0 and t_tok > 0:
        p_tok = int(t_tok * 0.65)
        c_tok = t_tok - p_tok
    cost = (p_tok / 1_000_000.0) * inp_rate + (c_tok / 1_000_000.0) * out_rate
    return round(cost, 6)
