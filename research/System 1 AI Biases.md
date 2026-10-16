# **System 1 AI Biases**

[https\://gemini.google.com/app/ff03ddd97b58dc67](https://gemini.google.com/app/ff03ddd97b58dc67)

*User prompt: System 1 thinking can lead to cognitive biases in humans. Are System 1 decision models such as Clef or Jev prone to cognitive biases too?*

Response: **Yes, but their failure modes look distinct from human psychology.** While models like TypeSafe’s Jev and Cloudflare’s Clef share the architectural ethos of human System 1—fast, associative, single-pass evaluation without sequential deliberation—their "biases" emerge from machine learning priors, loss formulations, and representation geometry rather than biological heuristics.

### **Architectural Analogy: Why They Are Called "System 1"**

Decision models bypass autoregressive decoding and multi-step reasoning tokens (the AI equivalent of "System 2" deliberate thought).

> * **Single Forward Pass:** Both Jev and Clef take a payload (the state) and a structured schema of choices (choice, score, noul), computing probabilities in a single prefill pass via classification/routing heads rather than generating text token by token.  
> * **Immediate Pattern Recognition:** Because output is direct and non-autoregressive, there is no opportunity to "backtrack," construct a chain-of-thought, or self-correct.

### **Machine Analogues to Human Cognitive Biases**

| Human Cognitive Bias | Mechanism in Decision Models (Clef / Jev) | Manifestation in Practice |
| :---- | :---- | :---- |
| **Anchoring Bias / Primacy Effect** | Attention decay and positional encoding artifacts | Sensitivity to schema option order or whether key contextual evidence appears at the extreme beginning vs. middle of the payload (the "lost-in-the-middle" phenomenon). |
| **Availability Heuristic** | Distributional frequency in pre-training & synthetic tuning data | Over-predicting common classes/labels when inputs are ambiguous or noisy, favoring high-frequency prior tokens over subtle contextual nuances. |
| **Framing Effect** | Lexical and semantic token-embedding distance | Rewording an option’s label or criterion description in the schema can drastically skew probability distribution, even when the underlying semantic logic is identical. |
| **Overconfidence Effect** | Miscalibration in softmax/routing logits | Assigning \>95% probability to brittle edge cases. (Jev tends toward sharper confidence cutoffs, whereas Clef explicitly counters this using Brier loss and RLCD calibration). |
| **Attribute Substitution** | Keyword matching over compositional logic | Choosing an option based on strong lexical overlap in the payload rather than resolving the full conditional state (e.g., matching a refund policy option just because the word "refund" is mentioned negatively). |

### **Structural Vulnerabilities in Decision Models**

> 1. **Schema Sensitivity & Semantic Leaks** Unlike fixed-head classifiers, decision models score arbitrary, runtime-defined schemas. If option descriptions overlap in latent embedding space (e.g., "Technical Support" vs. "Bug Report"), probability mass often splits unpredictably or collapses entirely toward whichever label has stronger pre-trained semantic alignment with the prompt.  
> 2. **No Space for Negative Inferences or Multi-Hop Logic** Because there is no intermediate generation or scratchpad, questions requiring multi-hop negation (e.g., *"Did the customer refuse the offer, except during the trial period?"*) force the single-pass attention layers to resolve compositional logic simultaneously. When attention heads fail to bind these relationships, the model reverts to superficial associative matching.  
> 3. **Calibration Artifacts (The Caution vs. Coverage Tradeoff)** To counter the AI equivalent of the human "overconfidence bias," architectures like Clef train with Brier loss and Reinforcement Learning for Calibrated Decisions (RLCD). However, this introduces its own systematic bias: when faced with subtle or out-of-distribution inputs, calibrated models can systematically undershoot confidence, pushing valid edge cases into rejection/fallback buckets.

In practical system design, decision models are best treated strictly as fast triage or routing gates. Whenever tasks demand compositional verification, counterfactual evaluation, or multi-step deduction, relying solely on single-pass System 1 models will exhibit systematic associative blind spots.

**Sources**

> 1. [What Is a Decision Model? How Jev and Clef Differ from LLMs](https://www.swarms.ai/blog/what-is-a-decision-model)  
> 2. [our open-source decision models, and new RL fine-tuning platform](https://blog.cloudflare.com/clef-decision-models/)  
> 3. [How System One Model's Jev and Clef Makes a Decision Without](https://medium.com/write-a-catalyst/how-system-one-models-jev-and-clef-makes-a-decision-without-writing-a-token-dac059aeff19)

---

