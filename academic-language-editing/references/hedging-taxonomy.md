# Hedging and claim-scope taxonomy

Version 1.0.0. Chinese: 限定强度与论断范围分级表. This is a preservation audit tool, not a license to replace every strong verb with a weaker one. Source wording controls the claim; the supplied scientific material controls any explicitly requested evidence-alignment task.

## 1. Epistemic and evidential strength

The levels below are broad audit classes. Context, negation, tense, and study design can change interpretation.

| Class | Typical expressions | Conservation test |
|---|---|---|
| Direct/strong | `prove`, `demonstrate`, `establish`, `show`, `confirm`, `is`, `does` | Keep the same evidential force and study attribution. Do not replace direct observation with proof or vice versa. |
| Intermediate | `indicate`, `suggest`, `support`, `is consistent with`, `appears to` | Do not upgrade to `demonstrate` or downgrade to mere speculation. `Support` and `suggest` are not always interchangeable. |
| Possibility/weak | `may`, `might`, `could`, `possibly`, `potentially`, `we hypothesize` | Retain possibility and any condition. Do not convert to future fact (`will`) or present fact (`is`). |
| Uncertainty/approximation | `about`, `approximately`, `roughly`, `unclear`, `remains to be determined` | Retain approximation and unresolved status. Do not remove `approximately` around a numeric value. |

`Show`, `indicate`, and `suggest` are not interchangeable style variants. If an edit changes the evidential lexeme, restore the original verb. An agreement-only inflection that retains the same lexeme and force is permitted when required by GR-01, such as `indicates → indicate` after the plural subject `results`; this exception does not authorize a tense change.

## 2. Relation type is separate from strength

| Relation | Examples | Required preservation |
|---|---|---|
| Causal | `cause`, `lead to`, `result in`, `drive`, `inhibit` | Preserve cause, effect, direction, polarity, and conditions. |
| Contributory | `contribute to`, `promote`, `facilitate`, `is implicated in` | Do not convert to sole or sufficient causation. |
| Associational | `be associated with`, `correlate with`, `covary with`, `predict` | Do not imply a causal mechanism. Positive and negative association remain distinct. |
| Comparative | `exceed`, `be higher than`, `outperform`, `be comparable to` | Preserve comparator, metric, direction, and comparison set. |
| Observational | `observe`, `detect`, `find`, `report` | Do not turn observation into explanation or general law. |

Forbidden by default: `X causes Y` ↔ `X is associated with Y`; `X predicts Y` → `X causes Y`; `X did not affect Y` → `X reduced Y`; `higher than A` → `best among all methods`.

## 3. Quantification, frequency, and scope

Preserve the exact class and numeric token:

- Universal: `all`, `every`, `each`, `always`, `no`, `none`, `never`.
- Majority/minority: `most`, `many`, `few`, `several`, `some`.
- Frequency: `frequently`, `often`, `occasionally`, `rarely`.
- Quantity: `at least`, `at most`, `more than`, `up to`, `approximately`, ranges, inequalities.
- Scope: `in this cohort`, `under the tested conditions`, `for the analyzed samples`, `within the studied range`.

`Some` does not entail `many`; `at least 10` is not `about 10`; `in the tested samples` is not a universal population claim.

## 4. Negation, conditions, and modality

Preserve the complete negated constituent and logical relation:

- `not significant` ≠ `significantly different` ≠ `no evidence of a difference`.
- `no evidence of X` ≠ `evidence of no X`.
- `not necessarily X` ≠ `not X`.
- `if X, then Y` ≠ `X and Y`; `only if` ≠ `if`; `unless` contains a negative condition.
- `can` (ability/possibility), `could` (possibility/conditional), `should` (recommendation/expectation), and `must` (necessity) are not style synonyms.

When dividing a sentence, retain the hedge, negation, condition, and claim in the same semantic unit. Repeat a condition only when necessary for grammatical completeness and semantic equivalence.

## 5. Allowed and prohibited transformations

| Transformation | Default for language polishing | Required action |
|---|---|---|
| Same wording retained | Allowed | Preferred. |
| Grammar correction around an unchanged hedge | Allowed | Compare hedge and scope after editing. |
| Same-level synonym | Usually prohibited unless exact in context | Apply only with a controlled rule and no scope difference. |
| Strong → intermediate or weak | Prohibited | Revert; use SP-02 only for an explicit evidence-alignment task. |
| Intermediate or weak → strong | Prohibited | Revert; never use fluency as justification. |
| Causal ↔ associational | Prohibited | Revert; relation category must remain unchanged. |
| Removing promotional filler | Conditionally allowed | Only if genuinely non-semantic; otherwise flag under SP-09. |
| Evidence-supported adjustment | Outside ordinary polishing | Require explicit task authorization, direct source support, needs-review confidence, and human confirmation. |

## 6. Two-channel semantic audit

### Channel A — Token and logical audit

For each edited sentence and each key claim, compare:

1. All numbers, signs, units, uncertainty intervals, equations, citation tokens, figure/table targets, and labels.
2. Hedge/evidential expressions from Section 1.
3. Relation category and direction from Section 2.
4. Negation, quantifier, frequency, modality, condition, exception, population, and temporal scope.
5. Subject/agent, object, comparison baseline, and citation-to-claim attachment.

Any unexplained mismatch fails the audit. Restore the original sentence or the smallest affected phrase.

### Channel B — Meaning audit for key claims

A key claim is a sentence containing a result, conclusion, causal/associational statement, comparison, numerical finding, limitation, future aim, or response to a reviewer. Privately paraphrase the original and revised sentence, or back-translate when bilingual output is requested. Compare:

- Who or what performs the action?
- What exactly is claimed about what?
- Under which population, condition, and time frame?
- How certain and frequent is the claim?
- Is the relation causal, associational, comparative, or observational?
- Which source or figure supports the statement?

Record `semantic_check=pass` only when all answers are equivalent. On failure, revert the sentence; add an uncertainty item if the grammatical error remains unresolved.

## 7. Audit report shorthand

For each edit, the Agent may append compact fields without replacing the required reason:

```text
protected_tokens: unchanged
hedge: may -> may (pass)
relation: association -> association (pass)
negation: not detected in either version (pass)
scope: tested samples -> tested samples (pass)
semantic_check: pass
```

These shorthand fields supplement, but never substitute for, a human-readable original/revised/type/reason record.
