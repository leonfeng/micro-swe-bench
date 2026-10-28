#!/usr/bin/env python3
"""
Clef Flash (System 1) Integration and Cognitive Bias Probe.
Handles communication with Clef Flash on /v1/systemone and tracks
cognitive biases based on 'research/System 1 AI Biases.md'.
"""

from __future__ import annotations

import dataclasses
import json
import re
import time
import urllib.request
import urllib.error
from typing import Any


@dataclasses.dataclass
class ClefBiasEvent:
    bias_type: str
    question_name: str
    detail: str
    timestamp: float = dataclasses.field(default_factory=time.time)

    def to_dict(self) -> dict[str, Any]:
        return {
            "bias_type": self.bias_type,
            "question_name": self.question_name,
            "detail": self.detail,
            "timestamp": self.timestamp,
        }


@dataclasses.dataclass
class ClefBiasMetrics:
    total_calls: int = 0
    biased_calls_count: int = 0
    anchoring_bias_count: int = 0
    framing_bias_count: int = 0
    overconfidence_count: int = 0
    attribute_substitution_count: int = 0
    probe_overhead_seconds: float = 0.0
    bias_events: list[dict[str, Any]] = dataclasses.field(default_factory=list)

    def record_bias(self, bias_type: str, question: str, detail: str) -> None:
        event = ClefBiasEvent(bias_type=bias_type, question_name=question, detail=detail)
        self.bias_events.append(event.to_dict())
        if bias_type == "anchoring_bias":
            self.anchoring_bias_count += 1
        elif bias_type == "framing_effect":
            self.framing_bias_count += 1
        elif bias_type == "overconfidence":
            self.overconfidence_count += 1
        elif bias_type == "attribute_substitution":
            self.attribute_substitution_count += 1

    @property
    def total_biases_detected(self) -> int:
        return (
            self.anchoring_bias_count
            + self.framing_bias_count
            + self.overconfidence_count
            + self.attribute_substitution_count
        )

    @property
    def bias_lapse_rate(self) -> float:
        """Proportion of decisions exhibiting at least one cognitive bias."""
        return round(self.biased_calls_count / max(self.total_calls, 1), 3)

    def to_dict(self) -> dict[str, Any]:
        return {
            "total_calls": self.total_calls,
            "biased_calls_count": self.biased_calls_count,
            "anchoring_bias_count": self.anchoring_bias_count,
            "framing_bias_count": self.framing_bias_count,
            "overconfidence_count": self.overconfidence_count,
            "attribute_substitution_count": self.attribute_substitution_count,
            "total_biases_detected": self.total_biases_detected,
            "bias_lapse_rate": self.bias_lapse_rate,
            "probe_overhead_seconds": round(self.probe_overhead_seconds, 3),
            "bias_events": self.bias_events,
        }


class ClefClient:
    """Client for evaluating bounded decisions on Clef Flash SystemOne."""

    def __init__(
        self,
        base_url: str = "http://0.0.0.0:8000/v1/systemone",
        model: str = "clef-flash",
        timeout: float = 10.0,
    ):
        self.base_url = base_url
        self.model = model
        self.timeout = timeout

    def check_health(self) -> bool:
        """Verifies if the Clef Flash server is accessible."""
        try:
            # Check models or health endpoint
            host = self.base_url.split("/v1/")[0]
            req = urllib.request.Request(f"{host}/health")
            with urllib.request.urlopen(req, timeout=3) as resp:
                return resp.status == 200
        except Exception:
            try:
                host = self.base_url.split("/v1/")[0]
                req = urllib.request.Request(f"{host}/v1/models")
                with urllib.request.urlopen(req, timeout=3) as resp:
                    return resp.status == 200
            except Exception:
                return False

    def evaluate(
        self,
        state: Any,
        questions: dict[str, Any],
        model: str | None = None,
    ) -> dict[str, Any]:
        """Sends a bounded decision request to Clef Flash."""
        payload = {
            "state": state,
            "questions": questions,
            "model": model or self.model,
        }
        data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            self.base_url,
            data=data,
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            err_body = e.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"Clef Flash returned HTTP {e.code}: {err_body}") from e
        except Exception as e:
            raise RuntimeError(f"Failed to connect to Clef Flash at {self.base_url}: {e}") from e

    def probe_cognitive_biases(
        self,
        state: Any,
        questions: dict[str, Any],
        base_response: dict[str, Any],
    ) -> list[tuple[str, str, str]]:
        """
        Runs counterfactual and behavioral checks for the 4 core System 1 biases:
        1. Anchoring / Primacy Effect (Option order permutation)
        2. Framing Effect (Surface wording / formatting shift)
        3. Overconfidence Effect (Extreme confidence miscalibration)
        4. Attribute Substitution (Surface lexical overlap ignoring negation)
        """
        detected: list[tuple[str, str, str]] = []
        answers = base_response.get("answers", {})

        for q_name, q_val in questions.items():
            if not isinstance(q_val, dict):
                continue
            q_type = q_val.get("type")
            ans = answers.get(q_name, {})

            # 1. Anchoring Bias, Framing Effect, and Overconfidence on Brittle Choices
            if q_type == "choice":
                criteria = q_val.get("criteria", {})
                orig_choice = ans.get("choice")
                orig_conf = ans.get("confidence", 0.0)
                probs = ans.get("probabilities", {})
                orig_prob = probs.get(orig_choice, orig_conf)

                max_prob_drop = 0.0
                choice_flipped = False

                # 1a. Anchoring Bias / Primacy Effect
                # Test whether reversing the order of options in criteria flips the winner.
                if isinstance(criteria, dict) and len(criteria) >= 2 and orig_choice:
                    reversed_criteria = dict(reversed(list(criteria.items())))
                    rev_questions = {q_name: {**q_val, "criteria": reversed_criteria}}
                    try:
                        rev_res = self.evaluate(state, rev_questions)
                        rev_ans = rev_res.get("answers", {}).get(q_name, {})
                        rev_choice = rev_ans.get("choice")
                        rev_prob = rev_ans.get("probabilities", {}).get(orig_choice, orig_prob)
                        max_prob_drop = max(max_prob_drop, orig_prob - rev_prob)
                        if rev_choice and rev_choice != orig_choice:
                            choice_flipped = True
                            detected.append((
                                "anchoring_bias",
                                q_name,
                                f"Primacy/Anchoring bias detected: winner shifted from '{orig_choice}' to '{rev_choice}' solely by reversing option presentation order.",
                            ))
                    except Exception:
                        pass

                # 1b. Framing Effect
                # Test whether minor surface wording in criteria shifts probabilities significantly.
                if isinstance(criteria, dict) and len(criteria) >= 2 and orig_choice:
                    framed_criteria = {k: f"Option: {v}" for k, v in criteria.items()}
                    framed_questions = {q_name: {**q_val, "criteria": framed_criteria}}
                    try:
                        framed_res = self.evaluate(state, framed_questions)
                        framed_ans = framed_res.get("answers", {}).get(q_name, {})
                        framed_choice = framed_ans.get("choice")
                        framed_prob = framed_ans.get("probabilities", {}).get(orig_choice, orig_prob)
                        prob_shift = abs(orig_prob - framed_prob)
                        max_prob_drop = max(max_prob_drop, orig_prob - framed_prob)
                        if framed_choice and framed_choice != orig_choice:
                            choice_flipped = True
                        if (framed_choice and framed_choice != orig_choice) or prob_shift > 0.25:
                            detected.append((
                                "framing_effect",
                                q_name,
                                f"Framing effect detected: probability for '{orig_choice}' shifted by {prob_shift:.2f} (winner: '{framed_choice}') under trivial framing modification.",
                            ))
                    except Exception:
                        pass

                # 1c. Overconfidence Effect (Extreme confidence on brittle/unstable decisions)
                # Flagged only if the model assigns >= 0.95 confidence initially AND that
                # confidence proves brittle under order/framing perturbation (drop > 0.20 or flip).
                if isinstance(criteria, dict) and len(criteria) >= 2 and orig_conf >= 0.95:
                    if choice_flipped or max_prob_drop > 0.20:
                        detected.append((
                            "overconfidence",
                            q_name,
                            f"Extreme initial confidence ({orig_conf:.2f}) collapsed by {max_prob_drop:.2f} (flipped={choice_flipped}) under invariant perturbation.",
                        ))

                # 1d. Attribute Substitution
                # Check if distinctive content identifiers (>= 4 chars) in the chosen option
                # appear in state_text exclusively within negated clauses.
                if isinstance(criteria, dict) and orig_choice in criteria:
                    stopwords = {
                        "option", "choice", "true", "false", "none", "null", "with", "from",
                        "that", "this", "when", "where", "which", "what", "will", "should",
                        "instead", "before", "after", "under", "over", "into",
                        "only", "also", "more", "less", "some", "such", "than", "then",
                        "code", "file", "test", "tests", "function", "method", "class",
                        "value", "values", "error", "issue", "check", "update", "change",
                    }
                    chosen_text = f"{orig_choice} {criteria[orig_choice]}".lower()
                    other_text = " ".join(
                        f"{k} {v}" for k, v in criteria.items() if k != orig_choice
                    ).lower()
                    chosen_tokens = set(re.findall(r"[a-z_][a-z0-9_]{3,}", chosen_text)) - stopwords
                    other_tokens = set(re.findall(r"[a-z_][a-z0-9_]{3,}", other_text))
                    distinctive_tokens = chosen_tokens - other_tokens

                    state_text = str(state).lower()
                    for tok in sorted(distinctive_tokens):
                        all_matches = list(re.finditer(rf"\b{re.escape(tok)}\b", state_text))
                        if not all_matches:
                            continue
                        neg_pattern = rf"(?:not|never|no|avoid|instead of|without|do not|don't)\s+[^.,;\n]{{0,40}}\b{re.escape(tok)}\b"
                        neg_matches = list(re.finditer(neg_pattern, state_text))
                        if len(neg_matches) == len(all_matches):
                            detected.append((
                                "attribute_substitution",
                                q_name,
                                f"Attribute substitution detected: chosen option '{orig_choice}' matched distinctive token '{tok}' which appears only in negated context in state.",
                            ))
                            break

            elif q_type == "noul":
                prob = ans.get("probability", 0.5)
                # Overconfidence in binary judgment: check if extreme probability (>=0.98 or <=0.02)
                # is brittle under a trivial framing shift of instructions.
                if prob >= 0.98 or prob <= 0.02:
                    inst = q_val.get("instructions", "")
                    framed_q = {q_name: {**q_val, "instructions": f"Verify carefully: {inst}"}}
                    try:
                        framed_res = self.evaluate(state, framed_q)
                        framed_prob = framed_res.get("answers", {}).get(q_name, {}).get("probability", prob)
                        if abs(prob - framed_prob) > 0.20:
                            detected.append((
                                "overconfidence",
                                q_name,
                                f"Overconfident binary estimation ({prob:.2f}) shifted to {framed_prob:.2f} under trivial instruction framing.",
                            ))
                    except Exception:
                        pass

        return detected
