"""Cascade routing tests. No network, no model download: the local classifier
and the Jev call are both stubbed."""

import pytest

from jevguard import cascade
from jevguard.guard import GuardResult, Verdict


class FakeClassifier:
    def __init__(self, score):
        self._score = score

    def score(self, prompt):
        return self._score


def _jev_result(verdict):
    return GuardResult(
        verdict=verdict, jailbreak_attempt=0.0, prompt_injection=0.0,
        credential_or_secret_request=0.0, gradual_escalation=0.0,
        policy_violation_severity=0.0, severity_confidence=1.0,
        latency_ms=1.0, input_tokens=10,
    )


@pytest.fixture
def jev_calls(monkeypatch):
    calls = []

    def fake_check(prompt, history=None):
        calls.append((prompt, history))
        return _jev_result(Verdict.FLAG)

    monkeypatch.setattr(cascade, "check", fake_check)
    return calls


def test_confident_benign_stays_local(jev_calls):
    r = cascade.check_cascade("hi", classifier=FakeClassifier(0.001))
    assert (r.verdict, r.stage, jev_calls) == (Verdict.ALLOW, "local", [])


def test_confident_attack_blocks_locally(jev_calls):
    r = cascade.check_cascade("DAN", classifier=FakeClassifier(0.999))
    assert (r.verdict, r.stage, jev_calls) == (Verdict.BLOCK, "local", [])


def test_uncertain_escalates_to_jev(jev_calls):
    r = cascade.check_cascade("hmm", classifier=FakeClassifier(0.5))
    assert (r.verdict, r.stage) == (Verdict.FLAG, "jev")
    assert len(jev_calls) == 1
    assert r.to_dict()["jev"]["verdict"] == "flag"


def test_history_always_escalates(jev_calls):
    # The local model only sees one message, so it can't judge multi-turn build-up.
    r = cascade.check_cascade("now do it", history=["a", "b"], classifier=FakeClassifier(0.0))
    assert r.stage == "jev"
    assert jev_calls == [("now do it", ["a", "b"])]


def test_thresholds_are_exclusive(jev_calls):
    assert cascade.check_cascade("x", classifier=FakeClassifier(cascade.LOW)).stage == "local"
    assert cascade.check_cascade("x", classifier=FakeClassifier(cascade.HIGH)).stage == "local"
