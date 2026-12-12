# Controlled editing rules

Version 1.0.0. These rules are operational tests, not general advice. Apply them in the order below. A rule fires only when its condition and guard are both satisfied. Cite the rule ID in every edit reason. If no rule fires, leave the sentence unchanged.

## Priority and conflict resolution

1. Case-specific `output_contract`, task instructions, supplied glossary, and supplied style guide.
2. Protected-span preservation and semantic preservation (`SP-*`).
3. Grammar/syntax (`GR-*`, `SY-*`) and punctuation (`PN-*`).
4. Terminology/abbreviations (`TM-*`).
5. Register/style (`ST-*`) and Chinese-influenced English (`CE-*`).
6. Formatting (`FM-*`).

A lower-priority rule may not undo a higher-priority requirement. When two same-priority rules conflict, make the smaller edit; break an equal-size tie by rule ID lexical order. If the choice remains unclear, retain the original and add an uncertainty item. Do not chain several optional rewrites in one sentence.

## Grammar and syntax

### GR-01 — Subject–verb agreement (主谓一致)

- **Detect:** The finite verb does not agree with its grammatical subject, not with an intervening noun. Typical evidence: `the results indicates`, `the set of samples were` when `set` is the intended head.
- **Edit:** Change only the verb, or only the erroneous head noun when the intended referent is explicit in the same sentence.
- **Guard:** Check collective nouns, uncountable nouns (`data` usage varies), inverted order, `there is/are`, and intervening prepositional phrases. Do not impose a dialect-specific plural on a usage already accepted by the supplied style guide.
- **Example:** `The results indicates an effect.` → `The results indicate an effect.`

### GR-02 — Locally invalid tense sequence (时态)

- **Detect:** A tense is incompatible with an explicit time expression or with the same clause's temporal frame, such as `in 2020, the sample is heated` for a reported completed procedure.
- **Edit:** Change the smallest verb phrase needed to restore the stated temporal relation.
- **Guard:** Do not globally convert Methods to past tense or Discussion to present tense. Present tense for figures, established knowledge, and manuscript-internal statements is valid.

### GR-03 — Voice only when grammatically required (语态)

- **Detect:** Passive or active voice creates a grammatical fault, an unidentified required agent, or a dangling modifier.
- **Edit:** Supply the agent explicit in the immediate source context or change only the faulty construction.
- **Guard:** Never infer an agent that is not stated. Do not convert passive voice merely because active voice is shorter.

### GR-04 — Article use (冠词)

- **Detect:** A singular countable common noun lacks a required determiner, or a definite article refers to no identifiable referent. Evidence must come from noun type and local reference, not from a preferred wording.
- **Edit:** Add, delete, or replace `a/an/the` only.
- **Guard:** Do not change articles in proper names, quoted text, established names of methods, or technical mass/count uses without a domain-specific basis.

### GR-05 — Preposition or licensed complement (介词与搭配)

- **Detect:** The wording violates a stable verbal/adjectival complement, such as `depend of`, `comprise of` in standard active use, or `discuss about`.
- **Edit:** Replace or delete the preposition, or use the minimal licensed verb form.
- **Guard:** Do not replace valid alternatives (`compare with` versus `compare to`) when both fit the intended relation. Record the exact collocation in the reason.

### GR-06 — Noun number and countability (名词单复数)

- **Detect:** Determiners, pronouns, or the immediate context require a different number, or a mass noun is incorrectly pluralized as a count noun.
- **Edit:** Change only the noun and grammatically dependent agreement markers.
- **Guard:** `studies` and `research` are not interchangeable in every context; technical plurals such as `phenomena` and domain-specific count uses require explicit evidence.

### GR-07 — Dangling or misattached introductory modifier (悬垂修饰)

- **Detect:** An introductory participle or `using/by/using-based` phrase has an implied actor different from the main-clause subject: `Using SEM, the pores were measured` when a human actor is meant.
- **Edit:** Make the explicit actor the main-clause subject, or revise the introductory phrase to state the intended relation.
- **Guard:** If no actor is stated in the source, prefer a non-agentive correction and flag residual ambiguity; never invent `we` in a text that disallows first person.

### GR-08 — Fragment or run-on (残句与粘连句)

- **Detect:** A punctuated sentence lacks a required finite clause, or two independent clauses are joined without a licensed connector.
- **Edit:** Add the missing local element, attach the fragment to its governing clause, or insert the least intrusive punctuation/conjunction.
- **Guard:** Do not repair headings, captions, bulleted fragments, or deliberately elliptical reviewer responses as though they were prose sentences.

### GR-09 — Faulty parallelism (平行结构)

- **Detect:** Coordinated items in the same syntactic slot have incompatible forms, such as `to measure, analyzing, and validation`.
- **Edit:** Change only the nonparallel forms to the established series pattern.
- **Guard:** Preserve item order, quantifiers, and all technical objects.

### GR-10 — Relative clause agreement and reference (关系从句)

- **Detect:** The relative pronoun or its verb disagrees with the clear antecedent, or the clause is attached to the wrong noun.
- **Edit:** Move the clause or change the smallest pronoun/verb form.
- **Guard:** Do not replace restrictive `that` with `which` or vice versa unless the case style guide requires it; punctuation changes can alter restriction and meaning.

### GR-11 — Incomplete comparison (比较结构)

- **Detect:** A comparative lacks a required element or compares incompatible objects, and the missing comparator is explicit in the sentence or immediately adjacent text.
- **Edit:** Add only the stated comparator or align the compared objects.
- **Guard:** Never invent a baseline, control group, or reference population. If the comparator is absent, retain and flag.

### GR-12 — Ambiguous pronoun created by an edit (代词指代)

- **Detect:** A proposed revision introduces a pronoun with two plausible antecedents or removes a necessary referent.
- **Edit:** Prefer another minimal correction that avoids the ambiguity; otherwise repeat the explicit source noun.
- **Guard:** Existing ambiguity should be flagged, not silently resolved by guessing.

### SY-01 — Sentence division (分句)

- **Detect:** A run-on, unrecoverable coordination, or syntactic ambiguity can be fixed only by division. Length alone is not an error.
- **Edit:** Split at an existing clause boundary; retain all connective logic, subjects, qualifiers, and citation associations. Use the fewest new sentences.
- **Guard:** Do not divide a conditional from its consequence, a hedge from its claim, or a citation from the proposition it supports.

### SY-02 — Misplaced modifier (修饰语位置)

- **Detect:** Local syntax makes a modifier attach to the wrong constituent, and the intended constituent is unambiguous.
- **Edit:** Move only the modifier or its minimal containing phrase.
- **Guard:** If both readings are plausible, preserve the original and add an uncertainty item describing both readings.

## Punctuation

### PN-01 — Comma splice (逗号粘连)

- **Detect:** Two independent clauses are joined only by a comma, with no coordinating conjunction.
- **Edit:** Use a semicolon, full stop, or the logically explicit existing conjunction; preserve relation and emphasis.
- **Guard:** Do not alter comma use in lists, quoted material, or languages whose punctuation conventions differ.

### PN-02 — Restrictive versus nonrestrictive punctuation (限定/非限定)

- **Detect:** Punctuation makes a clearly restrictive clause nonrestrictive, or vice versa, based on the immediate referent.
- **Edit:** Change only the relevant commas.
- **Guard:** If restriction is uncertain, do not guess; flag it.

### PN-03 — Compound-modifier hyphenation (复合修饰语连字符)

- **Detect:** A missing hyphen creates a genuine reading ambiguity, or the supplied style guide mandates the form.
- **Edit:** Add the hyphen and register the pair in the glossary.
- **Guard:** Do not globally hyphenate established open compounds, adverb–adjective combinations ending in `-ly`, chemical names, or protected terms.

### PN-04 — Complex-list punctuation (复杂列表)

- **Detect:** List items already contain commas and simple comma separation obscures item boundaries.
- **Edit:** Change only item-separating commas to semicolons; retain the final item's connector.
- **Guard:** Do not reorder list items or change item count.

### PN-05 — Number/unit typography (数字与单位排版)

- **Detect:** Spacing or typography violates an explicitly supplied style rule.
- **Edit:** Change whitespace or formatting markup only.
- **Guard:** Numeric value, sign, uncertainty, unit identity, exponent, and significant figures remain byte-for-byte equivalent. Without an explicit style rule, make no change.

## Terminology and abbreviations

### TM-01 — Supplied glossary precedence (术语表优先)

- **Detect:** A variant differs from a supplied canonical form for the same explicit concept ID.
- **Edit:** Replace only the variant; retain language, grammatical number, and required inflection.
- **Guard:** A conflict inside the supplied glossary blocks automatic normalization of the affected entries. Record the conflicting forms and locations.

### TM-02 — Unambiguous internal terminology drift (术语漂移)

- **Detect:** Two forms are explicitly defined as equivalent in the source, or one is an evident typographical/case/hyphenation variant of the other.
- **Edit:** Use the first defined full form, unless a supplied glossary says otherwise.
- **Guard:** Near-synonyms such as `accuracy`/`precision`, `efficiency`/`efficacy`, and `method`/`approach` are not automatically equivalent. Ambiguous variants remain unchanged and are flagged.

### TM-03 — First abbreviation definition (缩写首现)

- **Detect:** An abbreviation is used before any definition, and its full form is explicitly present elsewhere in the same definitional scope.
- **Edit:** At the first occurrence, use `full form (ABBR)` and remove only the later duplicate definition; otherwise leave later text untouched.
- **Guard:** Do not expand an abbreviation from domain knowledge alone. Abstract and main text may be separate scopes if the target style requires separate definitions. Do not alter reference-list titles or quoted reviewer text.

### TM-04 — Consistent abbreviation after definition (定义后缩写一致)

- **Detect:** The task, supplied style guide, or an explicit consistency requirement directs abbreviation use after definition, and full form and abbreviation then alternate without a scope reset.
- **Edit:** Only under that authorization, use the defined abbreviation in ordinary prose after first definition.
- **Guard:** Clear alternation between a full form and its abbreviation is not an error by itself; without explicit authorization, retain it. Retain full forms in headings, captions, abbreviations lists, or at scope resets when required. If the same abbreviation denotes multiple concepts, stop and flag.

### TM-05 — Case, hyphenation, and symbol form (大小写/连字符/符号)

- **Detect:** The same glossary concept has typographical variants not required by sentence position or syntax.
- **Edit:** Apply the canonical case and hyphenation only.
- **Guard:** Do not normalize mathematical symbols, gene/protein nomenclature, chemical formulae, or trade names without an explicit authoritative glossary.

### TM-06 — Bilingual concept alignment (双语术语对齐)

- **Detect:** The task requires bilingual output and the same concept is translated inconsistently across the two languages.
- **Edit:** Pair the source and target terms under one concept ID and use the supplied canonical translation.
- **Guard:** Do not back-translate a technical term into a different concept. Mark any unmatched source/target term rather than inventing an equivalent.

### TM-07 — Abbreviation collision (缩写冲突)

- **Detect:** One abbreviation has more than one full-form definition in the relevant scope.
- **Edit:** None automatically.
- **Guard:** Preserve all affected text and add a `terminology-conflict` uncertainty item with both definitions and locations.

## Semantic preservation

### SP-01 — Hedge-level conservation (限定强度守恒)

- **Detect:** Any proposed revision adds, removes, or changes the lexeme or epistemic force of a modal, evidential verb, probability expression, or intensity modifier listed in `hedging-taxonomy.md`.
- **Edit:** Revert that part of the revision to the original hedge lexeme and force.
- **Guard:** Pure language polishing does not authorize either strengthening or weakening. Agreement-only inflection that retains the same lexeme and force is allowed when a grammar rule requires it, such as `indicates → indicate` after `results`; tense/past-participle changes are not covered by this exception. A level change requires SP-02.

### SP-02 — Conditional evidence-supported hedge adjustment (限定词调整条件)

- **Detect:** The task explicitly requests evidence alignment, and the supplied scientific material directly contradicts the sentence's current certainty level.
- **Edit:** Make only the minimum level adjustment supported by the cited material; set `confidence=needs-review`, cite both source locations, and add a human-confirmation item.
- **Guard:** Never infer evidence strength from general disciplinary expectations. If material is incomplete, retain the original.

### SP-03 — Causation versus association (因果与相关)

- **Detect:** A revision crosses between `cause/lead to/drive` and `associate/correlate/predict`, or changes the direction of a causal relation.
- **Edit:** Revert to the original relational verb and direction.
- **Guard:** Association language is not merely a weaker causal claim; it is a different relation. Any evidence-alignment request follows SP-02.

### SP-04 — Negation and scope (否定范围)

- **Detect:** A revision changes the presence of negation, the negated constituent, or expressions such as `not necessarily`, `no evidence`, `only if`, and `unless`.
- **Edit:** Restore the original negation word order and scope even if another wording sounds smoother.
- **Guard:** `No evidence of X` and `evidence of no X` are not equivalent.

### SP-05 — Quantifier and frequency conservation (量词与频率)

- **Detect:** A revision changes `all`, `each`, `most`, `some`, `few`, `several`, `always`, `often`, `rarely`, numeric ranges, or approximate/exact quantification.
- **Edit:** Restore the original quantifier or range.
- **Guard:** Do not replace `some` with `many`, `about` with an exact value, or a plural with a universal statement.

### SP-06 — Condition and exception conservation (条件与例外)

- **Detect:** A revision detaches or changes an `if`, `when`, `provided that`, `except`, or scope-limiting phrase.
- **Edit:** Restore the complete condition/exception and its original attachment to the claim.
- **Guard:** Sentence division may not separate a condition from the proposition it limits.

### SP-07 — Modality and necessity (情态与必要性)

- **Detect:** A revision changes ability, permission, obligation, or necessity (`can`, `could`, `must`, `should`, `need to`) even when grammar remains valid.
- **Edit:** Restore the original modal and negation.
- **Guard:** In recommendations, `should` and `must` are not register-equivalent.

### SP-08 — Comparison set and degree (比较范围与程度)

- **Detect:** A revision changes a comparative/superlative, its baseline, direction, or degree (`higher`, `highest`, `superior`, `comparable`).
- **Edit:** Restore the original comparison; if a baseline is missing, flag rather than invent it.
- **Guard:** `Higher than the baselines` does not entail `the best method` in every comparison set.

### SP-09 — Unsupported absolute or promotional claim (绝对化/宣传化)

- **Detect:** `best`, `first`, `unprecedented`, `proves`, `completely`, or a similar absolute lacks direct support in the supplied material.
- **Edit:** For ordinary polishing, retain the claim and add an `unsupported-claim` uncertainty item. If the task explicitly requests register normalization, remove only promotional filler when a neutral wording is exactly equivalent; otherwise follow SP-02 and mark needs review.
- **Guard:** Do not silently turn an unsupported claim into a different empirical claim.

### SP-10 — Claim temporal scope (论断时间范围)

- **Detect:** A revision changes whether a result is tied to this study, a previous study, a general relation, or a proposed future activity.
- **Edit:** Restore the original tense/time phrase and study attribution.
- **Guard:** In grants, completed work and proposed work must remain distinct.

## Academic register

### ST-01 — Promotional or conversational filler (宣传化/口语填充)

- **Detect:** Expressions such as `a lot of`, `basically` used as a filler, `as everyone knows`, or `the best ever` conflict with the selected style profile.
- **Edit:** Use the smallest register-equivalent form, such as `many` for `a lot of` when the quantity remains non-specific; delete only a genuine discourse filler.
- **Guard:** `Significant` may be statistical; `novel`, `first`, and `best` may be substantive claims. Apply SP-08/SP-09 before editing.

### ST-02 — Person and voice fit (人称适配)

- **Detect:** The selected style profile or supplied guide explicitly disallows the current person, or person shifts within a prescribed response role.
- **Edit:** Make the smallest person/voice correction with an explicit agent.
- **Guard:** First-person `we` is acceptable in many journals and reviewer responses. Do not erase author agency by default.

### ST-03 — Exact redundancy (语义重复)

- **Detect:** Two adjacent expressions repeat the same non-technical content without adding scope or emphasis, such as `the reason is because` or `join together` in a non-technical context.
- **Edit:** Remove the redundant element while retaining the governing syntax.
- **Guard:** Do not delete deliberate emphasis, parallel rhetorical structure in a grant aim, or a technical modifier.

### ST-04 — Connector misuse or stacking (连接词)

- **Detect:** A connector expresses the wrong logical relation, or several connectors duplicate one relation (`But however`).
- **Edit:** Retain the connector matching the explicit relation and remove only the duplicate; if the relation is wrong but the intended relation is explicit locally, replace one connector.
- **Guard:** Never change concession to cause or addition to contrast merely for flow. If the intended relation is unclear, retain and flag.

### ST-05 — Statistical versus general significance (显著性)

- **Detect:** `significant` is replaced or intensified although the source reports a statistical test, or a general `substantial` is rewritten as statistically `significant` without a test.
- **Edit:** Revert to the original usage.
- **Guard:** Do not infer statistical significance from a large effect or a small stated variability.

## Chinese-influenced English

Use the detailed patterns and guards in `chinglish-patterns.md`.

### CE-01 — Empty framing

- **Detect:** A fixed frame adds no actor, evidence, or qualification beyond the main clause.
- **Edit:** Remove the frame and retain the original evidential verb and hedge.
- **Guard:** Do not remove attribution (`according to Smith`) or a necessary source qualifier.

### CE-02 — Literal prepositional chain

- **Detect:** A literal Chinese-derived chain produces unidiomatic but unambiguous syntax.
- **Edit:** Replace only the chain with the equivalent clause or verb phrase.
- **Guard:** Preserve comparison direction, correlation/causation category, and subject.

### CE-03 — Redundant nominalization

- **Detect:** `make/perform/carry out + article + noun + of` duplicates a licensed verb and adds no technical distinction.
- **Edit:** Use the corresponding verb with the same tense, voice, and modality.
- **Guard:** Do not replace established method names or delete hedges embedded around the noun.

### CE-04 — Misused logical connective

- **Detect:** A literal connective conflicts with the explicit local relation.
- **Edit:** Apply ST-04 using the smallest replacement.
- **Guard:** Do not use contrast to conceal an unclear causal relation; flag unresolved logic.

## Formatting and structure

### FM-01 — Markdown/LaTeX structural preservation (结构保持)

- **Detect:** A revision changes heading depth, list count, labels, environments, commands, math delimiters, or cross-reference targets outside the requested formatting task.
- **Edit:** Restore the original markup; polish only textual nodes.
- **Guard:** Never rename a `\label`, `\ref`, citation key, file path, or anchor.

### FM-02 — Citation and reference order (引用顺序)

- **Detect:** A revision renumbers, reorders, adds, or removes a citation or reference entry without an explicit task requirement.
- **Edit:** Restore the original citation token and order.
- **Guard:** Do not invent bibliographic metadata or DOI values.

### FM-03 — Protected Unicode and mathematical notation (字符与数学记号)

- **Detect:** Normalization changes Greek letters, superscripts, subscripts, minus signs, chemical formulae, or math markup.
- **Edit:** Revert to the original token.
- **Guard:** Visual similarity is not semantic equivalence.

## Edit-type vocabulary

Use only: `grammar`, `syntax`, `terminology`, `abbreviation`, `punctuation`, `style`, `register`, `chinglish`, `hedging`, `absolute-claim-softening`, `consistency`, `formatting`, `other-reviewed`.

Use `severity=error` for a demonstrable grammatical, syntactic, punctuation, consistency, or markup error; use `improvement` for register and clarity. Use `confidence=high` only when the condition and guard are both satisfied. Otherwise use `needs-review` and an uncertainty entry; revert semantic changes that cannot be validated.
