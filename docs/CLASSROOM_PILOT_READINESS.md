# Classroom Evaluation Readiness

This document describes the work required before QORA can make claims about learning outcomes. It is a planning checklist, not ethics approval and not evidence that a study has happened.

## Current status

- No external classroom records or human-participant outcomes are included in this repository.
- Synthetic benchmark results test code-defined cases and simulated learners. They cannot show that lessons or tutoring improve real learning.
- QORA already has consent tracking, cohort labels, pseudonymized export/import, retention tools, and experiment metrics. These features prepare data workflows; they do not recruit participants or validate the product.

## Before enrolling a class

1. Obtain review and approval from the responsible institution or ethics body, and document the study protocol and data-retention plan.
2. For minors, follow the institution's requirements for guardian permission and learner assent. Participation must be optional and must not affect grades or access to ordinary instruction.
3. Decide the primary outcome, comparison condition, assessment instruments, analysis plan, sample-size rationale, and stopping rules before collecting data. Have the study lead choose these with appropriate research support; do not infer them from synthetic runs.
4. Give participants and guardians a clear explanation of what is recorded, who can access it, how long it is kept, and how to withdraw. Use the consent endpoints and verify withdrawal and purge behavior before enrollment.
5. Keep identity/contact details separate from exported research records. Do not export free-text prompts or include names, emails, school IDs, or class rosters in research bundles.

## Suggested evaluation sequence

- Use comparable pre-test and post-test assessments, followed by a delayed-retention assessment if the approved protocol includes one.
- Compare the adaptive experience with a defined baseline. If the design is observational or single-arm, report associations and do not claim causal improvement.
- Record the condition, assessment phase, score, and timing consistently. QORA's research event schema supports `pre_test`, `practice`, `post_test`, and `delayed_retention` phases.
- Analyze only records with the required consent and cohort provenance. Report missing assessments, group sizes, effect sizes, uncertainty intervals, and the limits of the study design.
- Use `/v1/research/experiments` with `source="live_consented"` for eligible live records or `source="imported_dataset"` for a validated bundle. Keep `synthetic_benchmark` reports separate.

## Claim gate

Until approved participant data has been collected and analyzed, acceptable claims are limited to implementation behavior on tests and synthetic benchmarks. A classroom learning claim requires a completed approved study with real participant outcomes, adequate coverage for the stated population, and results that support the claim.
