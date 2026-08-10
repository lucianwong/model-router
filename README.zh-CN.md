# model-router

[English](README.md) | **简体中文**

为 AI 编程工具落地分层模型路由：**主模型终审 + 订阅制子代理模型池 + fallback 链 + thinking 分层 + 可选前后端专用代理**。

每个工具独立目录、独立安装脚本、独立 CLI —— 只装你用的：

| 工具 | 目录 | 命令 | 能力 |
| --- | --- | --- | --- |
| [Pi](https://github.com/earendil-works/pi-coding-agent) | [`pi/`](pi/) | `model-router-pi` | 完整：主模型 / 子代理池 + fallback / 前端 / 后端 |
| [Claude Code](https://docs.anthropic.com/en/docs/claude-code) | [`claude-code/`](claude-code/) | `model-router-claude` | 主模型 / 子模型 / 全局 best-effort 回退 / 前端 / 后端 |
| codex / kimi code / zcode | _规划中_ | | |

## 架构

```
用户
 │
 ▼
主模型（你订阅的最强模型）  ◄── 唯一终审者
 │    ├─ 理解需求 / 规划 / 核心编码
 │    ├─ 委派 ──► 子代理模型池（按优先级排列，自动 fallback）
 │    │             ├─ 深度组 (reviewer/planner/oracle/advisor)：max 思考
 │    │             └─ 执行组 (worker/scout/researcher/...)：high 思考
 │    ├─ 前端任务 ──► 前端专用代理（可选）
 │    └─ 后端任务 ──► 后端专用代理（可选）
 ▼
主模型审查所有子代理产出（强审弱），修复、验证、交付
```

设计原则：

1. **主模型终审**：子代理永不审查主会话产出。
2. **订阅制优先**：模型池优先放包月订阅模型，按量计费的 API 模型只放链尾兜底。
3. **thinking 分层**：深度推理角色用 max，执行角色用 high，避免全量 max 浪费。
4. **纯文本约束**：纯文本子代理注入无视觉声明；视觉任务走"多模态解析 → 文字转述"链路。
5. **自动 fallback**：池顺序即优先级。Pi 会把主模型追加为每条子代理链的可靠最终兜底；Claude Code 写入 `fallbackModel: [主模型]`，但官方未保证这个全局链一定处理 `CLAUDE_CODE_SUBAGENT_MODEL` 的失败请求，因此该路径属于 best-effort。

## 快速开始

要求：Python ≥ 3.9（仅用标准库，零依赖）。

### Pi

```bash
curl -fsSL https://raw.githubusercontent.com/lucianwong/model-router/main/pi/install.sh | bash
```

```bash
model-router-pi models                 # 列出可用模型（pi --list-models）
model-router-pi set \
  --main "zai-coding-cn/glm-5.2:max" \
  --sub  "zai-coding-cn/glm-5.2,kimi-coding/k3,deepseek/deepseek-v4-flash" \
  --frontend "kimi-coding/k3:max" \
  --backend  "deepseek/deepseek-v4-flash:high"
model-router-pi status                 # 查看当前路由
```

写入 `~/.pi/agent/settings.json`（主模型、9 个内置子代理的模型/thinking/fallback/纯文本约束、watchdog 关闭），以及可选的专用代理 `~/.agents/frontend.md` / `~/.agents/backend.md`。主模型会去重后自动追加到每条子代理/专用代理 fallback 链尾，子模型请求失败时回到主模型执行。

### Claude Code

```bash
curl -fsSL https://raw.githubusercontent.com/lucianwong/model-router/main/claude-code/install.sh | bash
```

```bash
model-router-claude models             # 模型别名 + 当前供应商模型映射
model-router-claude set --main opus --sub sonnet \
  --frontend k3 --backend sonnet --text-only
model-router-claude status             # 密钥始终掩码显示
```

映射关系：主模型 → `~/.claude/settings.json` 的 `model`；子模型 → `env.CLAUDE_CODE_SUBAGENT_MODEL`；全局 best-effort 回退 → `fallbackModel: [主模型]`；前后端专用 → `~/.claude/agents/{frontend,backend}.md` 的 `model` frontmatter。单次启动时传入的 `claude --fallback-model` 会覆盖持久化链。Claude Code 当前没有文档化的“子代理请求失败必回主模型”能力，因此本适配器不做过度承诺。

使用自定义供应商（如 Kimi/GLM 接入 claude code）时，`--main`/`--sub` 直接填供应商模型名（如 `k3`），`models` 命令会显示当前 env 映射供参考。

## 安全

- `--main` 与 `--sub` 必填；`--frontend` / `--backend` 可选。
- 所有写入都是原子操作，且先备份（`*.bak-<时间戳>`）。
- `--dry-run` 只预览不落盘。
- 配置里的密钥永不打印，`status` 一律掩码（`set (…abcd)`）。
- 无法识别的模型给警告，不静默失败。

## 开发

```bash
python3 -m unittest discover -s pi/tests
python3 -m unittest discover -s claude-code/tests
bash -n pi/install.sh && bash -n claude-code/install.sh
```

新增工具适配：复制一个工具目录，实现同名的 `models` / `status` / `set` 三个命令即可，目录相互独立。

## License

[MIT](LICENSE)
