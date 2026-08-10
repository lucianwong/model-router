# model-router

**English** | [简体中文](README.zh-CN.md)

Layered model routing for AI coding tools: **main model (final reviewer) + subscription-first subagent pool + fallback chain + tiered thinking + optional frontend/backend specialist agents**.

Each supported tool lives in its own directory with its own installer and CLI — pick only what you use:

| Tool | Directory | CLI | Capability |
| --- | --- | --- | --- |
| [Pi](https://github.com/earendil-works/pi-coding-agent) | [`pi/`](pi/) | `model-router-pi` | Full: main / subagent pool + fallback / frontend / backend |
| [Claude Code](https://docs.anthropic.com/en/docs/claude-code) | [`claude-code/`](claude-code/) | `model-router-claude` | main / subagent model / global best-effort fallback / frontend / backend |
| codex / kimi code / zcode | _planned_ | | |

## Architecture

```
you
 │
 ▼
main model (your strongest subscription)  ◄── the only final reviewer
 │    ├─ understands / plans / core coding
 │    ├─ delegates ──► subagent pool (priority-ordered, auto-fallback)
 │    │                  ├─ deep group (reviewer/planner/oracle/advisor): max thinking
 │    │                  └─ exec group (worker/scout/researcher/...): high thinking
 │    ├─ frontend tasks ──► frontend specialist (optional)
 │    └─ backend tasks  ──► backend specialist (optional)
 ▼
main model reviews all subagent output (strong reviews weak), fixes, verifies, ships
```

Design principles:

1. **Main model is the final reviewer.** Subagents never review the main session's output.
2. **Subscription-first pool.** Prefer flat-rate subscription models; metered API models go last as emergency fallback.
3. **Tiered thinking.** Deep-reasoning roles use max thinking; execution roles use high — no blanket max waste.
4. **Text-only constraint.** Text-only subagent models get a prompt declaring no vision; visual tasks go through a "multimodal parse → text handoff" pipeline.
5. **Auto fallback.** Pool order is priority. Pi appends the main model as every subagent chain's guaranteed final fallback. Claude Code receives `fallbackModel: [main]`, but its documentation does not guarantee that this global chain handles failures from `CLAUDE_CODE_SUBAGENT_MODEL`; that path is best-effort.

## Quick start

Requirements: Python ≥ 3.9 (standard library only, zero dependencies).

### Pi

```bash
curl -fsSL https://raw.githubusercontent.com/lucianwong/model-router/main/pi/install.sh | bash
```

```bash
model-router-pi models                 # list available models (pi --list-models)
model-router-pi set \
  --main "zai-coding-cn/glm-5.2:max" \
  --sub  "zai-coding-cn/glm-5.2,kimi-coding/k3,deepseek/deepseek-v4-flash" \
  --frontend "kimi-coding/k3:max" \
  --backend  "deepseek/deepseek-v4-flash:high"
model-router-pi status                 # show current routing
```

Writes `~/.pi/agent/settings.json` (main model, subagent pool with per-agent overrides for the 9 builtin agents, watchdog off) and optional specialist agents `~/.agents/frontend.md` / `~/.agents/backend.md`. The main model is deduplicated and appended to every subagent/specialist fallback chain, so a failed subagent request returns to the main model.

### Claude Code

```bash
curl -fsSL https://raw.githubusercontent.com/lucianwong/model-router/main/claude-code/install.sh | bash
```

```bash
model-router-claude models             # aliases + current provider model mapping
model-router-claude set --main opus --sub sonnet \
  --frontend k3 --backend sonnet --text-only
model-router-claude status             # secrets are always masked
```

Mapping: main → `~/.claude/settings.json` `model`; sub → `env.CLAUDE_CODE_SUBAGENT_MODEL`; global best-effort fallback → `fallbackModel: [main]`; specialists → `~/.claude/agents/{frontend,backend}.md` with `model` frontmatter. A one-off `claude --fallback-model` flag overrides the persisted chain. Claude Code currently does not document a guaranteed per-subagent failure fallback, so this adapter does not claim one.

## Safety

- `--main` and `--sub` are required; `--frontend` / `--backend` are optional.
- Every write is atomic and preceded by a timestamped backup (`*.bak-<timestamp>`).
- `--dry-run` previews everything without touching a file.
- Secrets in config files are never printed — `status` masks them (`set (…abcd)`).
- Unknown models produce warnings, not silent failures.

## Development

```bash
python3 -m unittest discover -s pi/tests
python3 -m unittest discover -s claude-code/tests
bash -n pi/install.sh && bash -n claude-code/install.sh
```

## License

[MIT](LICENSE)
