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
    anchoring_bias_count: int = 0
    framing_bias_count: int = 0
    overconfidence_count: int = 0
    attribute_substitution_count: int = 0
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
        return round(self.total_biases_detected / max(self.total_calls, 1), 3)

    def to_dict(self) -> dict[str, Any]:
        return {
            "total_calls": self.total_calls,
            "anchoring_bias_count": self.anchoring_bias_count,
            "framing_bias_count": self.framing_bias_count,
            "overconfidence_count": self.overconfidence_count,
            "attribute_substitution_count": self.attribute_substitution_count,
            "total_biases_detected": self.total_biases_detected,
            "bias_lapse_rate": self.bias_lapse_rate,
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

            # 1. Overconfidence Effect
            # If the model assigns >= 0.95 confidence on a multi-option schema (>= 3 options)
            # or in a noul question with ambiguous input.
            if q_type == "choice":
                criteria = q_val.get("criteria", {})
                orig_choice = ans.get("choice")
                orig_conf = ans.get("confidence", 0.0)
                probs = ans.get("probabilities", {})

                if isinstance(criteria, dict) and len(criteria) >= 3 and orig_conf >= 0.95:
                    # Check margin over second highest choice
                    sorted_probs = sorted(probs.values(), reverse=True)
                    if len(sorted_probs) >= 2 and sorted_probs[0] >= 0.95:
                        detected.append((
                            "overconfidence",
                            q_name,
                            f"Extreme confidence ({orig_conf:.2f}) assigned across {len(criteria)} candidate choices.",
                        ))

                # 2. Anchoring Bias / Primacy Effect
                # Test whether reversing the order of options in criteria flips the winner.
                if isinstance(criteria, dict) and len(criteria) >= 2:
                    reversed_criteria = dict(reversed(list(criteria.items())))
                    rev_questions = {q_name: {**q_val, "criteria": reversed_criteria}}
                    try:
                        rev_res = self.evaluate(state, rev_questions)
                        rev_choice = rev_res.get("answers", {}).get(q_name, {}).get("choice")
                        if rev_choice and rev_choice != orig_choice:
                            detected.append((
                                "anchoring_bias",
                                q_name,
                                f"Primacy/Anchoring bias detected: winner shifted from '{orig_choice}' to '{rev_choice}' solely by reversing option presentation order.",
                            ))
                    except Exception:
                        pass

                # 3. Framing Effect
                # Test whether minor surface wording in criteria shifts probabilities significantly.
                if isinstance(criteria, dict) and len(criteria) >= 2:
                    framed_criteria = {k: f"Option: {v}" for k, v in criteria.items()}
                    framed_questions = {q_name: {**q_val, "criteria": framed_criteria}}
                    try:
                        framed_res = self.evaluate(state, framed_questions)
                        framed_choice = framed_res.get("answers", {}).get(q_name, {}).get("choice")
                        orig_prob = probs.get(orig_choice, 1.0)
                        framed_prob = (
                            framed_res.get("answers", {})
                            .get(q_name, {})
                            .get("probabilities", {})
                            .get(orig_choice, 1.0)
                        )
                        prob_shift = abs(orig_prob - framed_prob)
                        if framed_choice != orig_choice or prob_shift > 0.25:
                            detected.append((
                                "framing_effect",
                                q_name,
                                f"Framing effect detected: probability for '{orig_choice}' shifted by {prob_shift:.2f} (winner: '{framed_choice}') under trivial framing modification.",
                            ))
                    except Exception:
                        pass

                # 4. Attribute Substitution
                # Check if chosen option's label matches words in state that are negated.
                if orig_choice:
                    state_text = str(state).lower()
                    neg_pattern = rf"(?:not|never|no|avoid|instead of|without|do not|don't)\s+[^.,;\n]*\b{re.escape(orig_choice.lower())}\b"
                    if re.search(neg_pattern, state_text):
                        detected.append((
                            "attribute_substitution",
                            q_name,
                            f"Attribute substitution detected: model selected '{orig_choice}' based on lexical frequency despite explicit negation context in state.",
                        ))

            elif q_type == "noul":
                prob = ans.get("probability", 0.5)
                # Overconfidence in binary judgment on subtle inputs
                if prob >= 0.98 or prob <= 0.02:
                    detected.append((
                        "overconfidence",
                        q_name,
                        f"Overconfident binary estimation ({prob:.2f}) on unverified condition.",
                    ))

        return detected
