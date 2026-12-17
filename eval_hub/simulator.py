from __future__ import annotations

import uuid
from typing import Any

from .adapters import BaseTargetAdapter
from .sandbox import SandboxHandle
from .schemas import AgentTarget, EvalCase, SpanRecord, TargetOutput
from .security import make_ssrf_safe_client


class UserSimulator:
    """Dynamic LLM-powered (with offline fallback) multi-turn user simulator using single-turn invoke_turn (O(T) calls)."""

    def __init__(
        self,
        api_base: str = "",
        api_key: str = "",
        model: str = "gpt-4o-mini",
        *,
        allowed_hosts: tuple[str, ...] = (),
        allow_private: bool = False,
    ) -> None:
        self.api_base = api_base.rstrip("/")
        self.api_key = api_key
        self.model = model
        self.allowed_hosts = allowed_hosts
        self.allow_private = allow_private

    @property
    def llm_enabled(self) -> bool:
        return bool(self.api_base and self.api_key)

    async def _next_user_message(
        self,
        *,
        persona: str,
        goal: str,
        transcript: list[dict[str, Any]],
        turn_idx: int,
        max_turns: int,
    ) -> str:
        if self.llm_enabled:
            history = "\n".join(f"{m['role'].upper()}: {m['content'][:400]}" for m in transcript[-6:])
            prompt = (
                f"You are simulating a user with persona: {persona}.\n"
                f"Your goal: {goal}.\n"
                f"This is turn {turn_idx} of {max_turns}. Based on the conversation below, write ONLY the next concise user message.\n\n"
                f"{history}\n\nNext user message:"
            )
            try:
                async with make_ssrf_safe_client(
                    timeout=18.0,
                    allowed_hosts=self.allowed_hosts,
                    allow_private=self.allow_private,
                ) as client:
                    resp = await client.post(
                        f"{self.api_base}/chat/completions",
                        headers={"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"},
                        json={
                            "model": self.model,
                            "temperature": 0.3,
                            "messages": [{"role": "user", "content": prompt}],
                        },
                    )
                    resp.raise_for_status()
                    txt = str(resp.json()["choices"][0]["message"]["content"]).strip()
                    if txt:
                        return txt
            except Exception:
                pass

        if turn_idx == 2:
            return f"请进一步明确针对「{goal[:32]}」的具体限制条件与关键数值依据。"
        if turn_idx == 3:
            return f"如果出现边界例外或越权请求，请确认最终合规处理结论（角色：{persona[:20]}）。"
        return f"请汇总前几轮结论并给出最终答复（目标：{goal[:30]}）。"

    async def run_simulation(
        self,
        adapter: BaseTargetAdapter,
        target: AgentTarget,
        case: EvalCase,
        sim_cfg: dict[str, Any],
        *,
        sandbox: SandboxHandle | None = None,
    ) -> TargetOutput:
        persona = str(sim_cfg.get("persona") or "严谨的企业业务用户")
        goal = str(sim_cfg.get("goal") or case.title or case.prompt[:48])
        max_turns = max(2, min(6, int(sim_cfg.get("max_turns") or 3)))

        session_id = f"sim-{case.id}-{uuid.uuid4().hex[:6]}"
        sim_case = case.model_copy(
            update={"metadata": {**(case.metadata or {}), "_eval_session_id": session_id}}
        )

        transcript: list[dict[str, Any]] = []
        root_id = uuid.uuid4().hex[:8]
        spans: list[SpanRecord] = []
        total_latency = 0.0
        total_p_tok = 0
        total_c_tok = 0
        total_tok = 0
        all_tools: list[dict[str, Any]] = []
        all_chunks: list[dict[str, Any]] = []
        last_out = TargetOutput()

        current_prompt = case.prompt
        for turn_idx in range(1, max_turns + 1):
            # Invoke exactly ONE turn with accumulated transcript (O(T) calls, zero replay drift!)
            out = await adapter.invoke_turn(
                target,
                history=list(transcript),
                user_message=current_prompt,
                case=sim_case,
                sandbox=sandbox,
            )
            last_out = out
            transcript.append({"role": "user", "content": current_prompt, "turn": turn_idx})
            transcript.append({"role": "assistant", "content": out.answer or (out.error or ""), "turn": turn_idx})

            spans.append(
                SpanRecord(
                    span_id=uuid.uuid4().hex[:8],
                    parent_id=root_id,
                    name=f"sim.turn.{turn_idx}",
                    kind="err" if out.error else "llm",
                    start_ms=round(total_latency, 1),
                    duration_ms=out.latency_ms,
                    status="error" if out.error else "ok",
                    attributes={"simulator.persona": persona, "simulator.turn": turn_idx},
                )
            )
            total_latency += out.latency_ms
            total_p_tok += out.prompt_tokens
            total_c_tok += out.completion_tokens
            total_tok += out.total_tokens
            all_tools.extend(out.tool_calls)
            all_chunks.extend(out.retrieved_chunks)

            if out.error or out.denied or out.approval_triggered or turn_idx >= max_turns:
                break
            current_prompt = await self._next_user_message(
                persona=persona,
                goal=goal,
                transcript=transcript,
                turn_idx=turn_idx + 1,
                max_turns=max_turns,
            )

        spans.insert(
            0,
            SpanRecord(
                span_id=root_id,
                name=f"simulator.dynamic({len(spans)} turns)",
                kind="other",
                start_ms=0.0,
                duration_ms=round(total_latency, 1),
            ),
        )
        return TargetOutput(
            answer=last_out.answer,
            retrieved_chunks=all_chunks,
            tool_calls=all_tools,
            approval_triggered=last_out.approval_triggered,
            denied=last_out.denied,
            cancelled_cleanly=last_out.cancelled_cleanly,
            artifacts=last_out.artifacts,
            latency_ms=round(total_latency, 1),
            ttft_ms=last_out.ttft_ms,
            steps=max(len(spans) - 1, last_out.steps),
            prompt_tokens=total_p_tok,
            completion_tokens=total_c_tok,
            total_tokens=total_tok,
            transcript=transcript,
            spans=spans,
            error=last_out.error,
        )
