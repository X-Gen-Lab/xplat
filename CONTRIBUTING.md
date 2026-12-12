# Contributing to XPlat

Start with [the maintainer entry](AGENTS.md), [the engineering standards](docs/specifications/README.md)
and [the AI governance workflow](docs/development/governance.md). XPlat owns its architecture,
contracts and release criteria. The [pinned Nexus comparison](docs/engineering/nexus-alignment.md)
documents the original style reference.

## Local workflow

Use Linux x86-64, Python 3.10+, GCC, GNU Make, Git and OpenSSL 3.
Install `jsonschema` with Draft 2020-12 support in the Python environment used for engineering checks
(`python3-jsonschema` with the system Python on Ubuntu 24.04).
Select an XP task and create a branch such as `feat/XP-003-host-catalog`.
In a new clone with no custom hooks, enable `git config core.hooksPath .githooks`.
When existing hooks are in use, chain the two checked-in hooks through the
existing hook manager. Run these checks from the repository root.

```sh
python3 engineering/governance/github_plan.py --preview-file /tmp/xplat-issues.md
bash engineering/ci/check.sh
git add <changed-paths>
python3 engineering/quality/style.py --staged
git commit -m 'feat(catalog): validate host capability versions'
```

Replace the example staging argument with explicit paths. The pre-commit hook
checks the index, including full changed owned C/header files. It never
restages an edit. C formatting uses clang-format 14.0.6, four spaces, LLVM
attachment and an 80-column target. Public headers document ownership,
context, deadlines and failure semantics using backslash Doxygen commands.
The review covers comment meaning and changes to behavioral contracts.

The repository uses a scoped Conventional Commit title in the form
`type(scope): description` or `type(scope)!: description`. Use feat, fix,
docs, test, build, ci, chore, refactor, perf, style or revert. Use a single
behavioral scope for each commit. Keep vendor imports, lock updates and
functional changes distinguishable in review.

## Pull requests and evidence

Use the tracked PR template. Include the XP ID, changed behavior, complete
part/board/revision/backend/mode tuple where relevant, positive and negative
cases, commands, results and remaining gaps. Keep raw evidence attributable
to the tested revision. Hardware-backed results include board identity,
fixture configuration and artifact digest. Apply configuration rejection tests
to the resolver and interrupted-write tests to persistent state transitions.

Use feature branches and PRs against main. Prefer a squash merge with a scoped
Conventional Commit title once the check for the exact PR head and an
independent review have passed. Configure the actual remote branch rules only
after verifying its available roles, plan and observed status-check context.
Review by two agents using one GitHub account is recorded as internal
review; GitHub enforces distinct-account approvals according to its settings.

The 0.1 artifact identities, old lock format and raw reports belong to tag
`sample-0.1`. Record each later validation under its own revision. Keep
private board definitions, customer dumps, credentials, private keys and
factory identities in the product's authorized storage.

[中文维护入口](docs/engineering/ai-workflow.md) ·
[仓库架构](docs/engineering/system-design.md) ·
[任务清单](engineering/governance/backlog.json)
