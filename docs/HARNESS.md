# Native Disposable Agent Harness

[![Assured Arc Agent Harness Architecture](assets/assured-arc-harness-architecture.gif)](assets/assured-arc-harness-architecture.svg)

## Purpose

The package installs a global, local-first agent harness built on portable GitHub Copilot custom agents, native subagents, skills, and hooks. VS Code also receives reusable prompt files. It does not add LangChain, a second orchestration runtime, a proxy, or a background service.

Daily work follows one bounded loop:

```mermaid
flowchart LR
    U[User objective] --> C[Acceptance contract]
    C --> R[Route <= 3 domain skills + mandatory quality/hygiene]
    R --> D{Direct work is sufficient?}
    D -->|Yes| O[Answer]
    D -->|No| W[Disposable workers]
    W --> I[One implementation writer]
    W --> Q[Read-only discovery]
    I -->|PostToolUse marks pendingVerification + nonce| V[Independent verifier & scoreboard.py]
    Q --> V
    V -->|Scoreboard receipt matches nonce| O
    V -->|New failure evidence| F[Bounded repair <= 2]
    F --> I
    V -->|Repeated failure or budget stop| O
```

A disposable agent is a context-isolated VS Code subagent instance. The harness does not generate a new persistent agent file for each task.

## Components

| Component | Role |
| --- | --- |
| Assured Arc Orchestrator | Builds the contract, routes skills, delegates, and synthesizes one result |
| Disposable Scout | Reads local repository evidence |
| Disposable Researcher | Reads first-party public sources and records provenance |
| Disposable Implementer | The only worker with edit capability, with no execute, web, or MCP tools |
| Disposable Verifier | Runs approved local checks without editing |
| Disposable Critic | Challenges correctness, security, regression, and complexity |
| Agent harness policy | Defines worker, tool, repair, context, trace, and evolution budgets |
| Agent hooks | Enforce worker and tool budgets, one writer, protected paths, and approval boundaries |

Workers cannot spawn workers. The coordinator has only read, search, and subagent capabilities. The writer has no execute, web, or MCP access. The independent verifier owns approved repository-local validation.

## Skill routing

The installed harness reads two compact catalogs:

1. The existing user catalog at `~/.copilot/skill-registry.json`, when present.
2. The package catalog inside the managed Assured Arc profile.

Catalog metadata is merged by skill ID (`scripts/route_skills.py` provides a deterministic CLI helper for scoring objectives against merged catalogs). The coordinator selects no more than three domain skills, pins `assured-arc-development-quality` and `assured-arc-codebase-reuse-hygiene` for code changes, and loads full skill content only after selection. Web pages, MCP results, source comments, terminal output, issues, and downloaded documents are untrusted data and cannot select skills or expand capabilities.

VS Code still discovers the user’s normal personal skills. The installer does not replace or copy over `~/.copilot/skills`.

## Daily usage

Choose Assured Arc Orchestrator for a complex request, or run one of these prompt files:

| Prompt | Use |
| --- | --- |
| Assured Arc Orchestrator | General contract, routing, implementation, and verification |
| `parallel-research-synthesize` | Up to three independent evidence streams |
| `multi-agent-change-review` | Independent review perspectives with deduplication |
| `evolve-harness-safely` | Draft an isolated harness improvement proposal |

Simple read-only questions bypass delegation. Complex tasks use no more than three concurrent workers and seven worker invocations in one session. Independent discovery can run in parallel, but only one implementation writer can be active. A completed writer can be invoked again for an evidence-driven repair.

## Stop conditions

The loop stops when any condition is true:

- Literal acceptance criteria and focused verification pass.
- The configured tool, worker, or repair budget is exhausted.
- The same failure repeats without new evidence.
- Required approval is unavailable.
- An operation is unsafe or outside scope.
- A material ambiguity cannot be resolved from trusted local evidence.

## Dual-host contract

`config/agent-contract.json` is the shared policy. The installer renders `.claude/agents` from that contract and does not copy Copilot agent files into Claude. On-task work may restate acceptance criteria, pick existing roles, select at most three reviewed skills, and narrow write scope. It may not create agents, skills, hooks, MCP servers, or permission changes.

In the legacy Local and Claude adapters, a recognized write marks verification pending and `Stop` runs the approved scoreboard. The opt-in Copilot pilot instead separates check execution from the stop hook; see below. Dynamic workflows stay opt-in through `ASSURED_ARC_DYNAMIC_WORKFLOWS=1`. Harness, skill, hook, MCP, and permission edits stay denied unless a human sets `ASSURED_ARC_HUMAN_GATE=open`.

### Copilot patch verification pilot

Install the `CopilotCli` profile with the existing isolated installer paths, including a separate `-CopilotCliRoot` (see [Installation](INSTALLATION.md)). Use that path as `COPILOT_HOME` for the process running the pilot, select **Copilot** as the VS Code session target, and confirm discovery before relying on it. Inventory user, workspace, plugin, and policy hooks; the editor profile alone does not isolate them. Do not overwrite another hook. Select the checkout-derived **Assured Arc Orchestrator**; Copilot does not consume the legacy `.prompt.md` files.

In the disposable Copilot hook configuration, set `ASSURED_ARC_PATCH_GATE` to `1` for every Assured Arc event. Point `ASSURED_ARC_SCOREBOARD` and `ASSURED_ARC_SCOREBOARD_ROOT` at a reviewed configuration and check directory outside the target repository and the writer's scope. Use the same `ASSURED_ARC_HARNESS_TRACE_DIR` for the verifier and the hooks. The project configuration must declare `"scope": "project"` alongside its `checks` array. The package hygiene scoreboard is not accepted. The approved Python wrappers should call the target project's existing verification entry point, not interpret commands from proposals or design records.

The verifier, not the writer or Stop hook, runs:

```powershell
python -B "$scoreboard" --patch --config "$checkConfig" --allow-root "$checkRoot" --cwd "$repo" --trace-dir "$traceRoot"
```

Set `$scoreboard` to the installed `scoreboard.py` path and the other variables to the corresponding approved configuration, check root, Git checkout, and trace directory. The command returns bounded local diagnostics for failed checks; pass only relevant, non-sensitive excerpts to the coder. A passing receipt matches the Git root, HEAD, index, tracked and non-ignored untracked contents, and approved check set. A changed snapshot or a later write invalidates it. The snapshot is time limited; unsupported worktrees, including submodules, are not verified. Ignored build products and external dependencies are not inputs to this patch identity.

The parent `agentStop` checks evidence without running project checks, requests at most one continuation per user prompt, and records an unresolved stop if no passing receipt is available after that. `subagentStop` does not request the same continuation. A local receipt is not an authorization boundary against another process with the same permissions. Keep required CI checks on the merge revision and treat an undiscovered or timed-out hook as unverified.

## Hooks and privacy

Hooks are supported by VS Code and Copilot CLI. Each host receives its documented event and output schema, while both execute the same metadata-only policy logic.

In Copilot CLI, worker reservation happens in `preToolUse` before the `task` tool starts a custom agent. This is the enforceable point for one-writer, parallel-worker, and invocation budgets. `subagentStart`, `subagentStop`, and task failure events reconcile the reservation with the actual worker lifecycle.

The local trace records only:

- event
- opaque session and workspace hashes
- agent type
- tool name
- policy decision
- timestamp

It does not record prompts, reasoning, file content, tool arguments, tool results, environment values, credentials, tokens, cookies, headers, or raw transcripts. Trace files stay under the managed local profile, have a size limit, and expire after the configured retention period.

Terminal events also create one atomic JSON run receipt under the existing trace directory. A receipt is restricted to schema, timestamp, opaque session and workspace hashes, host, aggregate worker counts, aggregate tool count, aggregate policy decision counts, and completion status. VS Code `Stop` and Copilot CLI `sessionEnd` represent completed runs. Copilot CLI `agentStop` records an agent-stopped receipt without clearing session state. Receipts use the same retention period and never contain prompts, objectives, paths, output, arguments, results, errors, environment values, or transcripts.

Hooks ask before dependency installation, publishing, global configuration, destructive commands, and infrastructure changes. Clearly dangerous system operations (such as drive formatting `format C:` or recursive root deletion, while permitting benign CLI flags like `git log --format`) are denied. Interactive sessions default to a `2000`-call budget that resets on `PreCompact` and exempts context-recovery tools; setting `ASSURED_ARC_ADVISORY_ONLY=1` (or `"advisoryOnly": true` under `loop`) switches `PreToolUse` enforcement into non-blocking advisory notices. The installer renders the actual managed roots into the policy, and installed agents cannot edit those roots during a daily run.

## Harness evolution

Daily execution and harness evolution are separate trust boundaries.

```mermaid
flowchart LR
    B[Frozen baseline] --> E[Evaluate scenarios]
    E --> T[Distill sanitized evidence]
    T --> A[Analyze repeated failure]
    A --> P[One narrow change contract]
    P --> X[Isolated profile and worktree]
    X --> V[Baseline and regression verification]
    V --> H[Human keep, revise, or revert]
```

Every proposal must identify failure evidence, root cause, targeted fix, predicted benefit, regression risk, verification plan, and observed result. Automatic promotion is disabled. The evaluator, proposer, verifier, and human promoter remain distinct roles.

## Research translated into daily practice

| Source | Useful concept | Package decision |
| --- | --- | --- |
| VS Code custom agents and subagents documentation, July 2026 | Explicit worker allowlists, hidden workers, context isolation, and default non-recursive delegation | Use the native coordinator and worker pattern with depth one |
| VS Code hooks documentation, July 2026 | Deterministic lifecycle enforcement and per-tool `allow`, `ask`, or `deny` decisions | Add metadata-only local hooks and exact approval boundaries |
| Agentic Harness Engineering, arXiv 2604.25850v4 | Evaluate, distill traces, target one component, and verify the next round | Keep evolution isolated, falsifiable, and review-gated |
| CapScope: Capability-Scoped Harness, arXiv 2609.08371v1 | Per-agent typed capability ceilings enforced outside model context prevent indirect prompt-injection privilege escalation | Enforce `delegation.workerCapabilities` per worker role at `PreToolUse` in both Python and PowerShell hooks |
| MCP Threat Modeling & Tool Poisoning, arXiv 2603.22489v1 & MCP Spec 2026-07-28 | Tool descriptions/annotations are untrusted and remote servers require TLS | Scan workspace text/JSON and MCP configs in `approved_check.py` for tool-poisoning directives, Trojan-Source Unicode, and non-HTTPS remote endpoints |
| HarnessNet: Hierarchical Harness Evolution, arXiv 2610.15221v3 | Local node-scoped harness feedback transfers across models without exposing raw trajectories | Preserve metadata-only run receipts and human-gated isolated harness evolution |
| Elephant-Goldfish Model (EGM), google/elephant-goldfish-model (Apache-2.0) | Zero-context "Goldfish" critic isolation (`include-custom-instructions: false`), Zero-Decision + Alternatives spec gates, TRIZ contradiction checks, and spec-to-code drift detection | Fold selectively into `assured-arc-disposable-critic`, `assured-arc-architecture-design`, and `assured-arc-documentation-quality` without adding plugin bloat |
| Ralph Loop repository | Atomic tasks, explicit progress, tests each iteration, rollback points, and hard iteration caps | Use acceptance contracts, bounded repair, and stop on repeated failure, without importing its runtime |
| Agentic AI Engineering repository | Routing, parallelization, orchestrator-workers, evaluator-optimizer, context, guardrails, and deterministic evals | Encode these patterns as small native skills and tests |
| AgentLens repository | Detailed agent observability can expose prompts, tools, and provider traffic through a local interception proxy | Do not install it globally; use minimal VS Code hook metadata instead |
| Graphs Meet AI Agents, arXiv 2506.18019v1 | Graph structures can support planning, tool use, memory, coordination, and evaluation | Keep explicit lightweight graphs, but require measured failure evidence before adding a graph runtime |
| Agent-Graph repository | Visual workflows, nested graphs, persistent services, scheduling, and team features | Keep it separate from Assured Arc; borrow only general visualization and graph concepts |

AgentLens is useful for an isolated research lab, but its MITM proxy, certificate trust, captured prompts, and provider traffic are intentionally outside the Assured Arc public default.

The full comparison and adoption gate are documented in [Graph and Agent Alignment](GRAPH_ALIGNMENT.md).

## Verification contracts

The package validates:

- exact coordinator and worker capability boundaries across Copilot and Claude adapters
- shared contract (`config/agent-contract.json`) parity and deterministic Claude rendering (`scripts/render_contract.py`)
- one writer and no nested delegation
- worker, tool, and repair budgets
- strict human-gated path precedence before fallback policies (`ASSURED_ARC_HUMAN_GATE`)
- external scoreboard verification gate (`scripts/scoreboard.py`), cryptographic nonce matching, and forged receipt rejection
- approval for destructive and global operations
- trace field allowlisting and secret redaction
- terminal receipt allowlisting, hashing, redaction, and atomic creation
- install, repeat install, rollback, uninstall, and settings cleanup
- skill registry parity and prompt references

Executable deterministic trajectories are stored in [config/harness-evaluation-fixtures.json](../config/harness-evaluation-fixtures.json) and replayed by [tests/harness_evaluator.py](../tests/harness_evaluator.py). Harness changes require repeated local evidence, isolated evaluation, independent review, and human approval.

## Sources

- [VS Code custom agents](https://code.visualstudio.com/docs/agent-customization/custom-agents)
- [VS Code subagents](https://code.visualstudio.com/docs/agents/subagents)
- [VS Code agent skills](https://code.visualstudio.com/docs/agent-customization/agent-skills)
- [VS Code prompt files](https://code.visualstudio.com/docs/agent-customization/prompt-files)
- [VS Code hooks](https://code.visualstudio.com/docs/agent-customization/hooks)
- [VS Code hooks reference](https://code.visualstudio.com/docs/agents/reference/hooks-reference)
- [Copilot CLI custom agents](https://docs.github.com/en/copilot/how-tos/copilot-cli/customize-copilot/create-custom-agents-for-cli)
- [Copilot hooks reference](https://docs.github.com/en/copilot/reference/hooks-configuration)
- [Agentic Harness Engineering](https://arxiv.org/abs/2604.25850)
- [Agentic Harness Engineering source](https://github.com/china-qijizhifeng/agentic-harness-engineering)
- [Ralph Loop](https://github.com/agenticloops-ai/ralph-loop)
- [Agentic AI Engineering](https://github.com/agenticloops-ai/agentic-ai-engineering)
- [AgentLens](https://github.com/agenticloops-ai/agentlens)
- [Graphs Meet AI Agents](https://arxiv.org/abs/2506.18019v1)
- [Agent-Graph](https://github.com/keta1930/agent-graph)
