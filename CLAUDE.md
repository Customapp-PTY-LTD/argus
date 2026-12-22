# Customapp-PTY-LTD/argus

## Agent Fleet

To run, submit, or hand off a plan to the dev agents, follow the rule in
`.claude/rules/agent-fleet-submit.md` - it covers the 330-minute plan-size check, the push-to-dev-agent flow, and a
safety checklist (13 items) that predicts most of what gets your plan blocked.

## Git hygiene (multi-actor)

Fleet runs, Cursor, and Claude Code sessions all land commits on this repo. Before ANY git
operation here, follow `.claude/rules/git-hygiene.md` - fetch-first branching, one actor per
worktree, no direct commits on the base branch, and the stuck-local-dev rescue.

## Fleet test gate

How this repo's tests gate a fleet merge - and where the gate is set (a PR to the
`agent-fleet` repo's `config/repos.json`, not here) - is in `.claude/rules/fleet-test-gate.md`. Follow it when
asked to gate tests, turn the gate on/off, or explain why a change merged untested.

## AWS Lambda runtimes

Before creating, updating, or deploying any AWS Lambda function in this repo, follow
`.claude/rules/lambda-runtime.md` - Node.js Lambdas use `nodejs24.x` or newer, never an older runtime.

## Database and code conventions

Before drafting or reviewing any plan that touches the database (new tables, functions,
RLS, migrations), read `BluePrint/supabase-database-rules.md` in full - and check
`BluePrint/` generally for this repo's other conventions before writing JS/UI code.