# Project workflow

Read `conventions.md` for repository scope and naming. Preserve uncommitted
user work. Real data, credentials, outputs and API logs stay outside Git.
Current work is committed locally on `office-khang`; do not infer permission
to push, merge main, upload data or incur new API cost from this file.

## Long-running extraction

When using an isolated exec tool, run `run-extraction-500.sh start --foreground`
as a managed long-running exec session. A nohup child can be cleaned up when
its exec invocation ends. On the user's ordinary terminal, plain `start` is
available. Confirm `runner_active` and checkpoint progress before saying a
worker is running; a printed PID or launch message is not sufficient.
Preserve the runner lock, shared token ledger and uncertain requests.

## Discussion archives

For a substantial design discussion, comparison of alternatives or experiment
decision, read `skills/discussion-archive/SKILL.md`. If the user has requested
an archive for that topic, update it as the discussion progresses. Otherwise
suggest saving the important discussion at the end without blocking the task.
Use Vietnamese `docs/drafts/others/chat-<topic>.md`; distinguish proposals,
approvals, implemented results and unconfirmed conclusions. Do not copy raw
chat, credentials or real case text into documentation committed to Git.
Routine status messages do not each require an archive.
