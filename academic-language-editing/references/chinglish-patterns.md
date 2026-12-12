# Chinese-influenced English patterns

Version 1.0.0. Chinese: 中式英语与直译腔判定表. These patterns are candidates, not automatic errors. A correction is allowed only when the detection condition is met and the guard preserves the author's meaning. Cite both the relevant `CE-*` rule and any grammar/semantic rule involved.

| ID | Detection pattern | Minimal correction | Guard / counterexample |
|---|---|---|---|
| CP-01 | `According to [results/data], it can be seen that CLAUSE` | `The results/data indicate(s) CLAUSE` only when the original evidential force is `indicate`; otherwise remove the empty frame while retaining the original verb and hedge. | `According to Smith (2020)` is attribution, not empty framing. Do not turn `may show` into `shows`. |
| CP-02 | `With the increase of X, Y increases` | `As X increases, Y increases` | Preserves co-variation; does not establish causation. Keep explicit time/condition phrases. |
| CP-03 | `make/perform/carry out an analysis of X` | `analyze X` | Match tense, voice, and modality. Retain `analysis` if it names a specific method or object. |
| CP-04 | `make an investigation of X` | `investigate X` | Do not change `an investigation by [body]` when the noun identifies an event or report. |
| CP-05 | `has the ability to VERB` | `can VERB` | Ability only; do not use for legal permission or a model's estimated probability. |
| CP-06 | `the reason is because CLAUSE` | `the reason is that CLAUSE` or `because CLAUSE` with the smallest governing-syntax repair | Preserve causal attribution and any hedge. |
| CP-07 | `researches` used as the plural of uncountable research activity | `research` | If separate studies are intended and explicit, use `studies`; do not infer a study count. |
| CP-08 | `discuss about X` | `discuss X` | `Discussion about X` is valid noun syntax. |
| CP-09 | `emphasis was paid to X` | `emphasis was placed on X` or `X was emphasized`, choosing the smallest valid form | Do not strengthen `some emphasis` to `strong emphasis`. |
| CP-10 | `on the contrary` introduces a different topic or comparison, not a negated proposition | `in contrast` only when the local relation is explicitly contrastive | `On the contrary` is valid when directly rejecting the preceding proposition. |
| CP-11 | `besides` introduces a conflicting rather than additive claim | `however` only when the contrast is explicit | Do not use a connector change to invent contrast between compatible statements. |
| CP-12 | `But however`, `Although ... but ...`, `Because ... so ...` in standard English | Retain one connector that expresses the original relation | Do not delete a connector needed in a quoted passage or another language's convention. |
| CP-13 | `X plays an important role in Y` used as an empty intensified preface | Retain unless the case style specifically targets verbosity; then `X contributes to Y` only if contribution is already the stated relation | `Important` may be a substantive claim. Do not silently remove it under ordinary polishing; flag under SP-09 if unsupported. |
| CP-14 | `more and more X` in formal prose | `increasingly X` for adjectives/adverbs or `an increasing number of X` for count nouns | Preserve direction and non-specific quantity; do not replace with `most`. |
| CP-15 | `a lot of` in formal prose | `many` for count nouns or `much` for mass nouns | Keep approximate/non-specific quantity; do not substitute `numerous` if it implies a stronger amount. |
| CP-16 | `in order to` in a word-limited abstract | `to` | Only when the infinitive clearly expresses purpose; retain where needed to avoid ambiguity. |
| CP-17 | `it is well known that CLAUSE` | Flag as unsupported consensus; do not silently delete the consensus claim | If the task explicitly permits register normalization and a source supports only the clause, revise under SP-02 with needs-review. |
| CP-18 | `obviously`, `of course`, `as everyone knows` used as discourse fillers | Delete only if no evidential or logical scope is carried | If the expression marks an actual inference or assumption, retain and flag rather than change the argument. |
| CP-19 | Literal `through [noun], we can know that CLAUSE` | `From [noun], we infer that CLAUSE` only if inference is stated; otherwise retain the original evidential verb | `Observe`, `show`, `infer`, and `prove` differ in strength. |
| CP-20 | `the [noun] of [noun]` chain with three or more nominal layers and a clear verb relation | Recast only the smallest chain into a verb or possessive phrase | Do not alter technical ontology, ownership, or measured quantity; no wholesale sentence rewrite. |

## Common non-errors

Do not change a sentence solely because it contains `we`, passive voice, `carry out`, `with the development of`, a long noun phrase, or a Chinese author name. These forms can be valid. Require a specific rule violation and state why the replacement is equivalent.

## Information-structure repairs

Chinese-to-English editing sometimes requires changing the grammatical subject or moving a topic phrase. Such a repair is allowed only when all conditions hold:

1. The original English has a demonstrable agreement, reference, dangling-modifier, or information-attachment fault.
2. The new subject is explicit in the source sentence or immediate context.
3. Agent, action, object, polarity, relation, and qualifier remain unchanged.
4. The revision is smaller than any alternative full-sentence rewrite.
5. Both semantic-audit channels pass.

Otherwise retain the sentence and describe the unresolved issue in `uncertainty`.
