#!/usr/bin/env python3
"""
model-router-claude — claude code 分层模型路由配置工具

架构映射（claude code 机制）：
  - 主模型      → ~/.claude/settings.json 的 "model" 字段
  - 子模型      → settings.json "env"."CLAUDE_CODE_SUBAGENT_MODEL"（子代理全局默认模型）
  - 前端/后端专用 → ~/.claude/agents/frontend.md / backend.md（frontmatter model 字段）
  - fallback   → settings.json 的 "fallbackModel"；主模型作为全局兜底（Claude Code 未承诺子代理失败时必定应用）

命令:
  models   列出可用模型别名与当前 env 模型映射
  status   查看当前模型路由配置（密钥自动掩码）
  set      修改主模型 / 子模型 / 前后端专用模型

示例:
  model-router-claude models
  model-router-claude set --main opus --sub sonnet --frontend k3 --backend sonnet
  model-router-claude status

说明:
  - --main 与 --sub 必填；--frontend / --backend 可选。
  - 模型可以是别名（opus/sonnet/haiku）或完整模型 ID；
    使用自定义供应商（如 Kimi/GLM 接入）时填该供应商的模型名亦可。
  - 所有写入前自动备份，写入为原子操作；--dry-run 仅预览。
  - 路径可用环境变量覆盖（便于测试）：CLAUDE_SETTINGS / CLAUDE_AGENTS_DIR。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime

KNOWN_ALIASES = ["opus", "sonnet", "haiku"]

FRONTEND_PROMPT = (
    "你是前端项目与前端相关任务的专用代理。优先承担 UI/UX、页面实现与还原、React/Vue/Vite、"
    "CSS/组件、交互状态、前端调试、测试和前端代码审查。严格遵循当前项目的 AGENTS.md、原型和既有设计系统；"
    "保持改动聚焦，不重构无关代码。完成后报告改动文件、验证命令、结果及残余风险。主会话负责最终审查与收口。"
)
BACKEND_PROMPT = (
    "你是后端项目与后端相关任务的专用代理。优先承担 API 设计、业务逻辑、数据库、缓存、消息队列、"
    "性能优化、后端调试、测试和后端代码审查。严格遵循当前项目的 AGENTS.md 与既有架构约定；"
    "保持改动聚焦，不重构无关代码；不执行未授权的部署、迁移或数据库写操作。"
    "完成后报告改动文件、验证命令、结果及残余风险。主会话负责最终审查与收口。"
)

SPECIALISTS = {
    "frontend": {
        "description": "前端项目与相关任务专用代理：UI/UX、页面实现/还原、样式交互、前端调试、测试与代码审查；此类任务应优先路由给它。",
        "prompt": FRONTEND_PROMPT,
    },
    "backend": {
        "description": "后端项目与相关任务专用代理：API、业务逻辑、数据库、缓存、消息队列、后端调试、测试与代码审查；此类任务应优先路由给它。",
        "prompt": BACKEND_PROMPT,
    },
}


def default_settings_path() -> str:
    return os.environ.get("CLAUDE_SETTINGS", os.path.expanduser("~/.claude/settings.json"))


def default_agents_dir() -> str:
    return os.environ.get("CLAUDE_AGENTS_DIR", os.path.expanduser("~/.claude/agents"))


def mask(value: str) -> str:
    if not value:
        return "(unset)"
    if len(value) <= 8:
        return "set (…)"
    return f"set (…{value[-4:]})"


def atomic_write_json(path: str, data: dict) -> None:
    directory = os.path.dirname(path)
    fd, tmp = tempfile.mkstemp(dir=directory, prefix=".tmp-", suffix=".json")
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
            f.write("\n")
        os.replace(tmp, path)
    except BaseException:
        os.unlink(tmp)
        raise


def atomic_write_text(path: str, content: str) -> None:
    directory = os.path.dirname(path)
    fd, tmp = tempfile.mkstemp(dir=directory, prefix=".tmp-", suffix=".md")
    try:
        with os.fdopen(fd, "w") as f:
            f.write(content)
        os.replace(tmp, path)
    except BaseException:
        os.unlink(tmp)
        raise


def backup(path: str) -> str | None:
    if not os.path.exists(path):
        return None
    bak = f"{path}.bak-{datetime.now():%Y%m%d-%H%M%S-%f}"
    shutil.copy2(path, bak)
    return bak


def read_agent_frontmatter(path: str) -> dict:
    meta: dict[str, str] = {}
    try:
        with open(path) as f:
            text = f.read()
    except OSError:
        return meta
    m = re.match(r"^---\n(.*?)\n---\n", text, re.S)
    if not m:
        return meta
    for line in m.group(1).splitlines():
        if ":" in line and not line.startswith((" ", "-")):
            key, _, value = line.partition(":")
            meta[key.strip()] = value.strip()
    return meta


def specialist_file_content(kind: str, model: str, text_only: bool) -> str:
    spec = SPECIALISTS[kind]
    prompt = spec["prompt"]
    if text_only:
        prompt = (
            "【纯文本约束】你是纯文本模型，无视觉输入能力：不能查看/分析图片、视频、截图等视觉内容。"
            "如果任务需要视觉证据，明确报告该限制，由主会话负责查看视觉内容并把结果以文字转述给你。\n\n"
            + prompt
        )
    return f"""---
name: {kind}
description: {spec["description"]}
model: {model}
tools: Read, Grep, Glob, LS, Bash, Edit, Write
---

{prompt}
"""


def load_settings(path: str) -> dict:
    if not os.path.exists(path):
        return {}
    with open(path) as f:
        return json.load(f)


# ---------------------------------------------------------------- commands

def cmd_models(args) -> int:
    print("== 内置模型别名 ==")
    for a in KNOWN_ALIASES:
        print(f"  {a}")
    print("\n（也可填完整模型 ID；自定义供应商接入时填供应商的模型名，如 k3、glm-5.2 等）")

    s = load_settings(args.settings)
    env = s.get("env", {})
    mapping = {k: v for k, v in env.items()
               if k.startswith("ANTHROPIC_DEFAULT_") and k.endswith("_MODEL")}
    if mapping:
        print("\n== 当前 env 模型映射（自定义供应商） ==")
        for k, v in sorted(mapping.items()):
            print(f"  {k} = {v}")
    if shutil.which("claude"):
        try:
            out = subprocess.run(["claude", "--version"], capture_output=True,
                                 text=True, timeout=15)
            print(f"\nclaude code 版本: {out.stdout.strip() or out.stderr.strip()}")
        except subprocess.TimeoutExpired:
            pass
    else:
        print("\n⚠️  未检测到 claude CLI。")
    return 0


def cmd_status(args) -> int:
    s = load_settings(args.settings)
    if not s:
        print(f"❌ settings.json 不存在或为空: {args.settings}", file=sys.stderr)
        return 1

    print("== 主模型 ==")
    print(f"  model = {s.get('model', '(未设置)')}")

    env = s.get("env", {})
    print("\n== 子模型（CLAUDE_CODE_SUBAGENT_MODEL） ==")
    print(f"  {env.get('CLAUDE_CODE_SUBAGENT_MODEL', '(未设置，子代理跟随主模型)')}")
    fallback = s.get("fallbackModel", [])
    if isinstance(fallback, str):
        fallback = [fallback]
    print(f"  全局 fallback（best-effort）: {' → '.join(fallback) if fallback else '(未设置)'}")

    print("\n== 专用代理 ==")
    found = False
    for kind in SPECIALISTS:
        path = os.path.join(args.agents_dir, f"{kind}.md")
        meta = read_agent_frontmatter(path)
        if meta:
            found = True
            print(f"  {kind}: model={meta.get('model', '?')}  ({path})")
    if not found:
        print(f"  (未配置；目录 {args.agents_dir} 下无 frontend.md / backend.md)")

    print("\n== env 模型映射 / 密钥（已掩码） ==")
    for k, v in sorted(env.items()):
        if "TOKEN" in k or "KEY" in k or "SECRET" in k:
            print(f"  {k} = {mask(v)}")
        elif "MODEL" in k or "BASE_URL" in k:
            print(f"  {k} = {v}")
    return 0


def cmd_set(args) -> int:
    for label, value in (("--main", args.main), ("--sub", args.sub),
                         ("--frontend", args.frontend), ("--backend", args.backend)):
        if value and (value.startswith("-") or any(c in value for c in " \t\n,\"'")):
            print(f"❌ 参数错误: {label} 含非法字符: {value!r}", file=sys.stderr)
            return 2
    for label, value in (("--main", args.main), ("--sub", args.sub)):
        if value not in KNOWN_ALIASES and "/" not in value and "[" not in value \
                and not re.fullmatch(r"[A-Za-z0-9._-]+", value):
            print(f"❌ 参数错误: {label} 模型名无法识别: {value!r}", file=sys.stderr)
            return 2
    for label, value in (("--frontend", args.frontend), ("--backend", args.backend)):
        if value and value in KNOWN_ALIASES:
            continue
        if value and not re.fullmatch(r"[A-Za-z0-9._\-\[\]/]+", value):
            print(f"❌ 参数错误: {label} 模型名无法识别: {value!r}", file=sys.stderr)
            return 2
        if value and value not in KNOWN_ALIASES:
            print(f"ℹ️  {label} 使用非内置别名 '{value}'，请确认该模型在你的供应商下可用。",
                  file=sys.stderr)

    s = load_settings(args.settings)
    s["model"] = args.main
    s.setdefault("env", {})["CLAUDE_CODE_SUBAGENT_MODEL"] = args.sub
    # Claude Code 持久化全局 fallback 链。官方文档未明确保证它覆盖
    # CLAUDE_CODE_SUBAGENT_MODEL 的失败请求，因此这里只能提供 best-effort 回退。
    s["fallbackModel"] = [args.main]

    agent_files: dict[str, str] = {}
    for kind in SPECIALISTS:
        value = getattr(args, kind)
        if value:
            agent_files[os.path.join(args.agents_dir, f"{kind}.md")] = \
                specialist_file_content(kind, value, text_only=args.text_only)

    if args.dry_run:
        preview = dict(s)
        if "env" in preview:
            preview["env"] = {k: (mask(v) if any(t in k for t in ("TOKEN", "KEY", "SECRET")) else v)
                              for k, v in preview["env"].items()}
        print("== dry-run：将写入的 settings.json（密钥已掩码） ==")
        print(json.dumps(preview, ensure_ascii=False, indent=2))
        for path, content in agent_files.items():
            print(f"\n== dry-run：将写入 {path} ==\n{content}")
        return 0

    os.makedirs(os.path.dirname(args.settings), exist_ok=True)
    bak = backup(args.settings)
    if bak:
        print(f"🔒 已备份: {bak}")
    atomic_write_json(args.settings, s)
    print(f"✅ 已写入 {args.settings}")

    if agent_files:
        os.makedirs(args.agents_dir, exist_ok=True)
        for path, content in agent_files.items():
            if os.path.exists(path):
                print(f"🔒 已备份: {backup(path)}")
            atomic_write_text(path, content)
            print(f"✅ 已写入 {path}")

    print("\n📌 当前路由:")
    print(f"  主模型: {args.main}")
    print(f"  子模型: {args.sub}")
    print(f"  全局 fallback: {args.main}（best-effort；Claude Code 未保证子代理级失败回退）")
    for kind in SPECIALISTS:
        value = getattr(args, kind)
        if value:
            print(f"  {kind} 专用: {value}")
    print("\n⚠️  提示: 已写入 fallbackModel=[主模型]，但 Claude Code 官方未承诺该链覆盖"
          " CLAUDE_CODE_SUBAGENT_MODEL 的失败请求；CLI 的 --fallback-model 可在单次启动时覆盖它。"
          " settings 修改在下次启动 claude 后生效。")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(
        prog="model-router-claude",
        description="claude code 分层模型路由配置工具（主模型 + 子模型 + 前后端专用代理）",
    )
    ap.add_argument("--settings", default=default_settings_path(), help=argparse.SUPPRESS)
    ap.add_argument("--agents-dir", default=default_agents_dir(), help=argparse.SUPPRESS)
    sub = ap.add_subparsers(dest="command", required=True)

    sub.add_parser("models", help="列出可用模型别名与当前 env 模型映射")
    sub.add_parser("status", help="查看当前模型路由配置（密钥掩码）")

    sp = sub.add_parser("set", help="修改模型路由")
    sp.add_argument("--main", required=True, help="主模型（必填）：opus/sonnet/haiku 或完整模型 ID")
    sp.add_argument("--sub", required=True, help="子模型（必填）：子代理全局默认模型")
    sp.add_argument("--frontend", default="", help="前端专用模型（可选）")
    sp.add_argument("--backend", default="", help="后端专用模型（可选）")
    sp.add_argument("--text-only", action="store_true",
                    help="为前后端专用代理追加纯文本约束（使用无视觉模型时建议开启）")
    sp.add_argument("--dry-run", action="store_true", help="仅预览，不写入")

    args = ap.parse_args()
    return {"models": cmd_models, "status": cmd_status, "set": cmd_set}[args.command](args)


if __name__ == "__main__":
    sys.exit(main())
