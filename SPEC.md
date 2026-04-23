---
project: aim-toolkit
version: 0.1.0
companion-to: REQUIREMENTS.md
---

# SPEC — AIM Toolkit CLI and File Contracts

This document specifies the exact interface, file formats, and exit codes for the AIM toolkit. It is the contract side of REQUIREMENTS.md and is consumed during AIM's Blueprint step (Step 1) for the toolkit's own implementation.

---

## 1. Invocation

```
aim <subcommand> [arguments] [flags]
aim --help
aim --version
```

The `aim` dispatcher is a single executable. Subcommands may be implemented as Python entry points or as shell scripts called by the dispatcher; this is an implementation detail not exposed to users.

---

## 2. Global Flags

Available on all subcommands:

| Flag | Effect |
|---|---|
| `--help`, `-h` | Print subcommand help and exit 0 |
| `--quiet`, `-q` | Suppress informational output; errors still go to stderr |
| `--debug` | Enable the `X-Agent-Debug: true` equivalent: verbose logging to `.ai/debug/<correlation-id>.log` |
| `--config PATH` | Override the default config file path (default: `.ai/config.toml`) |

---

## 3. Subcommand Contracts

### 3.1 `aim init`

**Synopsis:** `aim init [--force]`

**Purpose:** Bootstrap AIM state in the current git repository.

**Preconditions:**
- Current working directory is inside a git repository (at the top level).
- REQUIREMENTS.md exists and is tagged with `aim-role: requirements` in its frontmatter (or matches AGENT.md's convention fallback).
- `DEEPSEEK_API_KEY` is set if template generation is requested.

**Actions:**
1. Creates `.ai-templates/` directory if absent.
2. Creates `.ai/` directory and ensures it is in `.gitignore`.
3. Reads REQUIREMENTS.md, calls DeepSeek to decompose ACs into phases, writes `.ai-templates/phase-1.md`, `phase-2.md`, etc.
4. Creates `.ai/TODO.md` from the phase template summaries.
5. Creates `.ai/costs.jsonl` (empty).
6. If `--force` is not set and any of these files exist, prompts before overwriting.

**Outputs:**
- stdout: summary of phases created and estimated cost of the init call.
- Exit codes: see §5.

---

### 3.2 `aim phase-start N`

**Synopsis:** `aim phase-start <N> [--base BRANCH] [--no-aider]`

**Purpose:** Create an isolated worktree for phase N and launch aider configured for DeepSeek.

**Preconditions:**
- `.ai-templates/phase-N.md` exists.
- No existing worktree at `../<repo>.aim/phase-N`.
- No existing branch `aim/phase-N` (or branch exists but is an ancestor of base, i.e. safe to restart).

**Actions:**
1. Determines the base branch (default `main`, overrideable with `--base`).
2. Runs `git worktree add ../<repo>.aim/phase-N -b aim/phase-N <base>`.
3. Creates `.ai/` inside the worktree, copies `.ai-templates/phase-N.md` to `.ai/phase-N.md`.
4. Unless `--no-aider`, launches aider with:
   ```
   aider --model deepseek/deepseek-chat \
         --read <main-repo-path>/REQUIREMENTS.md \
         --read <main-repo-path>/AGENT.md \
         --read .ai/phase-N.md \
         --message "Start Phase N. Follow AIM. Begin with Step 0 Sentinel."
   ```
   The working directory is the worktree path.

**Outputs:**
- stdout: worktree path, branch name, next-step guidance.
- Exit codes: see §5.

---

### 3.3 `aim validate N`

**Synopsis:** `aim validate <N> [--model MODEL] [--test-command CMD]`

**Purpose:** Run fresh-context validation of phase N against ACs.

**Preconditions:**
- Worktree for phase N exists.
- `DEEPSEEK_API_KEY` is set.

**Actions:**
1. Changes working directory to the phase-N worktree.
2. Runs the configured test command (default `pytest`, overrideable), capturing stdout and stderr to `.ai/logs/phase-N-validate-<timestamp>.log`.
3. Collects `git diff main...HEAD` output.
4. Constructs a DeepSeek API request with:
   - System prompt: the Validator prompt (see §4.1).
   - User message: REQUIREMENTS.md content + phase-N.md content + git diff + test log.
   - Model: `deepseek/deepseek-reasoner` by default, overrideable with `--model`.
5. Appends the response under a new timestamped section in `.ai/phase-N.md`:
   ```
   ## Validation Attempt — <ISO-8601 timestamp>

   [full model response here]
   ```
6. Logs a cost entry to `.ai/costs.jsonl` (see §4.3).

**Outputs:**
- stdout: "APPROVED" or "GAPS FOUND (N)" summary line, path to phase-N.md for details.
- Exit codes:
  - 0: approved (response contains `AIM_PHASE_APPROVED: phase-N`).
  - 10: gaps found.
  - 20: API error.
  - Others: see §5.

---

### 3.4 `aim phase-merge N`

**Synopsis:** `aim phase-merge <N> [--keep-branch]`

**Purpose:** Merge phase-N into main, enforcing all gates.

**Preconditions (all enforced, failure blocks the operation):**
1. Worktree for phase N exists and has no uncommitted changes.
2. `.ai/phase-N.md` contains `AIM_PHASE_APPROVED: phase-N` in its most recent validation section.
3. Test suite passes when run in the phase-N worktree.
4. `git merge --no-ff --no-commit aim/phase-N` into main does not produce conflicts (dry-run check).

**Actions:**
1. Runs all four precondition checks. Any failure exits with a specific code (see §5) and a diagnostic message.
2. Switches to the main worktree.
3. Runs `git merge --no-ff aim/phase-N -m "Merge Phase N: <title from phase-N.md>"`.
4. Runs the test suite on main. If it fails, runs `git reset --hard HEAD~1` to roll back the merge and exits non-zero.
5. On test pass, removes the phase-N worktree via `git worktree remove`.
6. Unless `--keep-branch`, deletes the branch `aim/phase-N`.
7. Updates `.ai/TODO.md` to check off the phase.

**Outputs:**
- stdout: merge commit SHA, test result summary, cleanup confirmation.
- Exit codes: see §5.

---

### 3.5 `aim phase-rollback N`

**Synopsis:** `aim phase-rollback <N> [--delete-branch] [--cleanup]`

**Purpose:** Discard a phase's worktree (and optionally branch) without merging.

**Actions:**
1. If the phase-N worktree exists, runs `git worktree remove --force ../<repo>.aim/phase-N`.
2. If `--delete-branch`, runs `git branch -D aim/phase-N`.
3. If `--cleanup`, additionally prunes stale worktree metadata via `git worktree prune`.

**Outputs:**
- stdout: what was removed.
- Exit codes: see §5. Missing worktree is not an error with `--cleanup`; is an error without it.

---

### 3.6 `aim status`

**Synopsis:** `aim status [--json]`

**Purpose:** Show toolkit state at a glance.

**Actions:**
1. Enumerates all worktrees matching `../<repo>.aim/phase-*`.
2. For each, reads `.ai/phase-N.md` and determines the most recent validation state: NONE, GAPS, APPROVED.
3. Reads `.ai/costs.jsonl` to compute per-phase and total spend.
4. Reads `.ai/TODO.md` to identify merged phases.

**Outputs:**
- stdout (default): human-readable table, one row per phase, columns: phase, branch, worktree path, validation state, cost so far.
- stdout (`--json`): machine-readable JSON equivalent.
- Exit code: 0 always (status is informational).

---

### 3.7 `aim cost`

**Synopsis:** `aim cost [--phase N] [--since DATE]`

**Purpose:** Report DeepSeek API spend.

**Actions:**
1. Reads `.ai/costs.jsonl`.
2. Filters by phase and/or date if flags are given.
3. Aggregates by phase and by model.

**Outputs:**
- stdout: table of costs with columns: phase, subcommand, model, calls, input tokens, output tokens, USD.
- Exit code: 0 always.

---

## 4. File Formats

### 4.1 Validator system prompt (§3.3 step 4)

Stored in the package as a template, substituted per invocation:

```
You are a strict AIM Validator. You have no implementation context; your job is to
audit phase N of an AIM-driven project against its Acceptance Criteria.

You will receive:
1. REQUIREMENTS.md (the project's source of truth, including numbered ACs).
2. phase-N.md (this phase's scope and prior validation history).
3. git diff between main and the phase-N branch (the changes being validated).
4. Full test suite output from the phase-N worktree.

Your output must be one of:

(a) APPROVAL — on the first line emit exactly:
    AIM_PHASE_APPROVED: phase-N
    Then a confirmation block stating which ACs were verified by which tests.

(b) GAP REPORT — using this exact structure, one block per unmet AC:

    ## Gap Report — Phase N

    ### ❌ AC-XX: [requirement text]
    **What the implementation does:** ...
    **What the requirement expects:** ...
    **Root cause:** ...
    **Suggested fix:** [concrete code/test change] OR **Open question:** [ask the user]

You must never approve a phase where:
- Tests are failing.
- An AC covered by this phase has no corresponding passing test.
- The diff introduces changes outside the phase's declared scope.

Be strict. Your role is to catch what the implementation agent's bias missed.
```

### 4.2 `.ai/phase-N.md` structure

Generated initially from template, appended to by the toolkit and by aider:

```markdown
# Phase N — <Title>

## Scope
<phases scope from template>

## Acceptance Criteria covered
- AC-XX
- AC-YY

## Tasks
- [ ] Step 0 — Sentinel
- [ ] Step 1 — Blueprint
- [ ] Step 2 — Red Loop
- [ ] Step 3 — Green Loop
- [ ] Step 4 — Wire
- [ ] Step 5 — Validation

## Notes
<aider and agent notes accumulate here>

## Validation Attempt — 2026-04-23T14:30:00Z
<validator output>

## Validation Attempt — 2026-04-23T15:45:00Z
<later validator output>
```

The toolkit only appends to this file; it never rewrites existing content. Audit trail is preserved by construction.

### 4.3 `.ai/costs.jsonl`

One JSON object per line, each representing one DeepSeek API call made by the toolkit:

```json
{"ts": "2026-04-23T14:30:12Z", "phase": 2, "subcommand": "validate", "model": "deepseek/deepseek-reasoner", "input_tokens": 4823, "output_tokens": 912, "usd": 0.0241, "correlation_id": "v-abc123"}
```

### 4.4 `.ai/config.toml`

```toml
[project]
name = "myapp"
main_branch = "main"

[paths]
# Override defaults if needed
worktree_parent = "../myapp.aim"
requirements = "REQUIREMENTS.md"
agent_md = "AGENT.md"

[models]
implementation = "deepseek/deepseek-chat"
validation = "deepseek/deepseek-reasoner"

[test]
command = "pytest"
timeout_seconds = 300

[pricing]
# USD per 1M tokens; update as DeepSeek pricing changes
"deepseek/deepseek-chat" = { input = 0.27, output = 1.10 }
"deepseek/deepseek-reasoner" = { input = 0.55, output = 2.19 }
```

### 4.5 `.gitignore` entries managed by `aim init`

```
.ai/
!.ai-templates/
```

---

## 5. Exit Codes

Standardized across all subcommands:

| Code | Meaning |
|---|---|
| 0 | Success |
| 1 | Generic error (catch-all; should be rare with specific codes below available) |
| 2 | Invalid arguments or flags |
| 3 | Not inside a git repository |
| 4 | Missing required file (REQUIREMENTS.md, phase template, AGENT.md) |
| 5 | Missing `DEEPSEEK_API_KEY` |
| 10 | Validation found gaps (for `aim validate`) |
| 11 | Merge gate failed: uncommitted changes in worktree |
| 12 | Merge gate failed: no approval marker in phase-N.md |
| 13 | Merge gate failed: tests failed in worktree |
| 14 | Merge gate failed: merge conflicts |
| 15 | Merge succeeded but post-merge tests failed; merge was rolled back |
| 20 | DeepSeek API error |
| 21 | DeepSeek API authentication error (401) |
| 22 | DeepSeek API rate-limit exceeded after retries |
| 30 | Git error (worktree creation, branch operation, merge) |
| 40 | Worktree already exists / branch conflict at phase-start |
| 41 | Worktree missing when required |
| 50 | Test runner exited non-zero |
| 99 | Interrupted by user (SIGINT) |

Subcommands document which of these they can emit in their `--help` output.

---

## 6. Logging Conventions

- All log output goes to stderr.
- Each invocation generates a correlation ID of the form `<cmd>-<base36-timestamp>-<4char-random>`, e.g. `validate-lz1x-a8f2`.
- Log lines are prefixed with the correlation ID in non-JSON mode.
- With `--debug`, full request and response payloads are written to `.ai/debug/<correlation-id>.log`. API keys are redacted.
- Cost tracking entries (§4.3) use the same correlation ID, enabling trace correlation with debug logs.

---

## 7. Directory Layout Post-Install

```
<repo>/                              # main worktree
├── REQUIREMENTS.md                  # source of truth, aim-role: requirements
├── SPEC.md                          # this file
├── AGENT.md                         # AIM protocol, loaded as aider rules
├── INIT.md                          # bootstrap instructions
├── .gitignore                       # includes .ai/, excludes .ai-templates/
├── .ai-templates/                   # committed, generated by aim init
│   ├── phase-1.md
│   ├── phase-2.md
│   └── ...
├── .ai/                             # gitignored, per-worktree state
│   ├── TODO.md                      # master checklist on main
│   ├── config.toml                  # toolkit config
│   ├── costs.jsonl                  # cumulative cost log (main only)
│   └── debug/                       # debug payloads (if --debug used)
└── <project source>

<repo>.aim/                          # sibling directory, never committed
├── phase-1/                         # worktree on branch aim/phase-1
│   ├── .ai/
│   │   ├── phase-1.md               # active phase state
│   │   └── logs/
│   │       └── phase-1-validate-*.log
│   └── <project source at that branch>
├── phase-2/
└── ...
```

---

## 8. Test Strategy for the Toolkit Itself

The toolkit is developed using AIM, so it eats its own dog food. Per-phase testing:

- **Phase 1 (init):** unit tests for frontmatter detection, AC extraction, template file generation. Integration test that runs `aim init` in a temp git repo and asserts the expected file tree.
- **Phase 2 (phase-start):** unit tests for worktree path calculation, branch name validation. Integration test that creates a worktree, asserts it exists with the correct branch checked out.
- **Phase 3 (validate):** unit tests for prompt construction and cost accounting. Integration test with a recorded DeepSeek response fixture (no live API call in CI).
- **Phase 4 (phase-merge):** unit tests for each gate check. Integration test with all four gates passing and with each failing individually.
- **Phase 5 (rollback, status, cost):** unit and integration tests per subcommand.

All tests produce captured stdout/stderr to conform with AIM's "observe always" principle.
