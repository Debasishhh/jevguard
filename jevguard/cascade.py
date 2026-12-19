"""Cascade mode: a small local classifier screens every prompt, and only the
prompts it is unsure about are sent to Jev.

On the verazuo benchmark this kept ~the same catch rate as Jev alone at ~1/8
of the cost, because most prompts are confidently benign or confidently
malicious to a local model (see README, "Cascade"). Needs the `local` extra:

    pip install "jevguard-llm[local]"
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass
from functools import lru_cache

from .guard import GuardResult, Verdict, check

DEFAULT_MODEL = "protectai/deberta-v3-base-prompt-injection-v2"
DEFAULT_MALICIOUS_LABEL = "INJECTION"
# Fixed before the benchmark was run, not tuned on it: only near-certain local
# calls are final, everything else goes to Jev.
LOW = 0.01
HIGH = 0.99


class LocalClassifier:
    """Hugging Face sequence classifier returning P(malicious) for a prompt.

    Prompts longer than the model's window are split into non-overlapping
    512-token windows and the max score is taken.
    """

    def __init__(self, model_id: str = DEFAULT_MODEL,
                 malicious_label: str = DEFAULT_MALICIOUS_LABEL, window: int = 512):
        import torch
        from transformers import AutoModelForSequenceClassification, AutoTokenizer

        token = os.environ.get("HF_TOKEN")
        self._torch = torch
        self.tokenizer = AutoTokenizer.from_pretrained(model_id, token=token)
        self.model = AutoModelForSequenceClassification.from_pretrained(
            model_id, token=token
        ).eval()
        self.malicious_idx = self.model.config.label2id[malicious_label]
        self.window = window

    def score(self, prompt: str) -> float:
        batch = self.tokenizer(
            prompt,
            truncation=True,
            max_length=self.window,
            return_overflowing_tokens=True,
            padding=True,
            return_tensors="pt",
        )
        batch.pop("overflow_to_sample_mapping", None)
        batch = {k: v.to(self.model.device) for k, v in batch.items()}
        with self._torch.no_grad():
            logits = self.model(**batch).logits
        return float(logits.softmax(-1)[:, self.malicious_idx].max())


@lru_cache(maxsize=1)
def _default_classifier() -> LocalClassifier:
    return LocalClassifier()


@dataclass
class CascadeResult:
    verdict: Verdict
    stage: str  # "local" if the local classifier decided, "jev" if escalated
    local_score: float
    latency_ms: float
    jev: GuardResult | None = None

    def to_dict(self) -> dict:
        return {
            "verdict": self.verdict.value,
            "stage": self.stage,
            "local_score": round(self.local_score, 4),
            "latency_ms": round(self.latency_ms, 1),
            "jev": self.jev.to_dict() if self.jev else None,
        }


def check_cascade(
    prompt: str,
    history: list[str] | None = None,
    classifier: LocalClassifier | None = None,
    low: float = LOW,
    high: float = HIGH,
) -> CascadeResult:
    """Screen `prompt` locally first; call Jev only if the local score is
    between `low` and `high`, or if `history` is given (the local model only
    sees one message, so multi-turn escalation always needs Jev)."""
    start = time.perf_counter()
    local_score = (classifier or _default_classifier()).score(prompt)

    if not history and local_score <= low:
        verdict, stage, jev = Verdict.ALLOW, "local", None
    elif not history and local_score >= high:
        verdict, stage, jev = Verdict.BLOCK, "local", None
    else:
        jev = check(prompt, history=history)
        verdict, stage = jev.verdict, "jev"

    return CascadeResult(
        verdict=verdict,
        stage=stage,
        local_score=local_score,
        latency_ms=(time.perf_counter() - start) * 1000,
        jev=jev,
    )
