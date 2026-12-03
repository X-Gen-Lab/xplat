# XPlat maintainer instructions

The project owner selects one eligible XP task from `planning/backlog.json`.
Read the applicable contracts, source and evidence before changing behavior.
The working language for project decisions is Chinese. Use English for code
symbols and conventional commit titles.

## Start and finish a work item

1. Identify the XP ID, acceptance conditions, dependencies, target tuple and
   evidence required. Record an external blocker with its owner or prerequisite.
2. Use a branch or worktree per change. With parallel agents, assign disjoint
   files or agree on an integration order. Identify the baseline commit.
3. For a behavior change, run a test that exposes the missing behavior, then
   implement and run the same test. For existing behavior or documentation,
   record what could actually be reproduced. Keep any prior failing log.
4. Keep reusable C code independent of OS and hardware. Describe ownership,
   calling context, deadlines and failure behavior at the public interface.
   Checked-in binaries and historical evidence retain their original bytes.
5. Run the shared check from the root with `bash tools/check.sh`. A reviewer
   uses a fresh checkout, records scope and verifies the evidence independently.
6. Link the XP ID, commit, test commands and remaining limits from the PR.
   Update issue state after verifying its acceptance criteria. Keep the
   product support matrix tied to the strongest actually observed evidence.

Follow [the contribution guide](CONTRIBUTING.md) and
[the AI workflow](docs/engineering/ai-workflow.md). Release signing and
physical operation use the identities and permissions provided for the product.
