# Plan

Task type: **document** (see the protocol's table). The reviewer judges audience fit, accuracy and that every
acceptance criterion is addressed; it re-checks a sample of citations and import claims against the code.

## Step 1: module inventory
- What: classify every `waiter_brain/*.py` module as BRAIN, USE-CASE or MIXED, with its package imports and what
  ties it to the restaurant (names, ids, rules), with `path:line` evidence.
- Files: `docs/BRAIN_INDEPENDENCE.md` (new: Summary placeholder-free stub, Method, Module inventory)
- Verify: dod.sh check 3 passes (imports match the code); reviewer spot-checks 5 rows.

## Step 2: requirement-by-requirement
- What: one row per B01–B19 with one verdict and `path:line` evidence.
- Files: `docs/BRAIN_INDEPENDENCE.md`
- Verify: dod.sh check 2 passes; reviewer re-checks 5 random citations and every IMPLEMENTED verdict.

## Step 3: target architecture and a second use case
- What: the proposed split (a `neurons` brain package with goal, role, tasks, episodes, constraint and learning
  hooks; `waiter` as a use case), the public API it would expose, and a worked sketch of a second use case mapped
  onto goal / role / tasks to show the requirement holds.
- Files: `docs/BRAIN_INDEPENDENCE.md`
- Verify: reviewer checks the sketch needs no brain change and that the design keeps the allergen guarantees.

## Step 4: changes needed, summary, link
- What: a prioritised change list (files, effort, risk) covering every gap; the summary with verdict counts;
  link from README.md.
- Files: `docs/BRAIN_INDEPENDENCE.md`, `README.md`
- Verify: `bash .harness/dod.sh` fully green.

## Final
Reviewer on the full diff against Base: accuracy, every AC, no code change; `bash .harness/dod.sh` green.
