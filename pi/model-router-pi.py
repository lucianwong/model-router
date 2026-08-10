#!/usr/bin/env python3
"""
model-router-pi — pi (pi.dev) 分层模型路由配置工具

架构：主模型终审 + 订阅制子代理模型池 + fallback 链 + thinking 分层 + 可选前后端专用代理。

命令:
  models   列出 pi 当前可用模型（调用 pi --list-models）
  status   查看当前模型路由配置
  set      修改主模型 / 子代理模型池 / 前后端专用模型

示例:
  model-router-pi models
  model-router-pi set \
    --main "zai-coding-cn/glm-5.2:max" \
    --sub  "zai-coding-cn/glm-5.2,kimi-coding/k3,deepseek/deepseek-v4-flash" \
    --frontend "kimi-coding/k3:max" \
    --backend  "deepseek/deepseek-v4-flash:high"
  model-router-pi status

说明:
  - --main 与 --sub 必填；--frontend / --backend 可选。
  - --sub 逗号分隔按优先级排列：首项为子代理主选模型，其余为 fallback；主模型自动追加为最终兜底。
  - 深度组 (reviewer/planner/oracle/advisor) 默认 thinking=max；
    执行组 (worker/delegate/scout/researcher/context-builder) 默认 thinking=high。
  - 所有写入前自动备份，写入为原子操作；--dry-run 仅预览。
  - 路径可用环境变量覆盖（便于测试）：PI_SETTINGS / PI_AGENTS_DIR。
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

TEXT_ONLY_PROMPT = (
    "【纯文本约束】你是纯文本模型，无视觉输入能力：不能查看/分析图片、视频、截图等视觉内容。"
    "如果任务需要视觉证据，明确报告该限制，由主会话负责查看视觉内容并把结果以文字转述给你。"
)

DEEP_AGENTS = ["advisor", "oracle", "planner", "reviewer"]
EXEC_AGENTS = ["context-builder", "delegate", "researcher", "scout", "worker"]
ALL_AGENTS = DEEP_AGENTS + EXEC_AGENTS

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
        "aliases": "frontend-worker, ui-developer",
        "description": "前端项目与相关任务专用代理：UI/UX、页面实现/还原、样式交互、前端调试、测试与代码审查；此类任务应优先路由给它。",
        "prompt": FRONTEND_PROMPT,
    },
    "backend": {
        "aliases": "backend-worker, api-developer",
        "description": "后端项目与相关任务专用代理：API、业务逻辑、数据库、缓存、消息队列、后端调试、测试与代码审查；此类任务应优先路由给它。",
        "prompt": BACKEND_PROMPT,
    },
}

VALID_THINKING = {"off", "minimal", "low", "medium", "high", "xhigh", "max"}


def default_settings_path() -> str:
    return os.environ.get("PI_SETTINGS", os.path.expanduser("~/.pi/agent/settings.json"))


def default_agents_dir() -> str:
    return os.environ.get("PI_AGENTS_DIR", os.path.expanduser("~/.agents"))


def parse_model(spec: str) -> tuple[str, str, str | None]:
    """'provider/model' 或 'provider/model:thinking' -> (provider, model, thinking)"""
    spec = spec.strip()
    if not spec:
        raise ValueError("空模型规格")
    thinking = None
    if ":" in spec:
        spec, thinking = spec.rsplit(":", 1)
        if thinking not in VALID_THINKING:
            raise ValueError(f"未知 thinking 级别 '{thinking}'（可选: {sorted(VALID_THINKING)}）")
    if "/" not in spec:
        raise ValueError(f"模型必须是 provider/model 格式: {spec}")
    provider, model = spec.split("/", 1)
    if not provider or not model:
        raise ValueError(f"模型必须是 provider/model 格式: {spec}")
    return provider, model, thinking


def fetch_pi_models() -> list[tuple[str, str]]:
    """调用 pi --list-models，返回 [(provider, model), ...]；pi 不可用时返回 []。"""
    try:
        out = subprocess.run(
            ["pi", "--list-models"], capture_output=True, text=True, timeout=30
        )
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return []
    if out.returncode != 0:
        return []
    models = []
    for line in out.stdout.splitlines()[1:]:  # 跳过表头
        parts = line.split()
        if len(parts) >= 2 and "/" not in parts[0]:
            models.append((parts[0], parts[1]))
    return models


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


def build_agent_overrides(primary: str, fallbacks: list[str],
                          deep_thinking: str, exec_thinking: str) -> dict:
    overrides = {}
    for agent in ALL_AGENTS:
        overrides[agent] = {
            "model": primary,
            "thinking": deep_thinking if agent in DEEP_AGENTS else exec_thinking,
            "fallbackModels": fallbacks,
            "systemPromptMode": "append",
            "systemPrompt": TEXT_ONLY_PROMPT,
        }
    return overrides


def specialist_file_content(kind: str, model: str, thinking: str,
                            fallbacks: list[str]) -> str:
    spec = SPECIALISTS[kind]
    fb = ", ".join(fallbacks)
    return f"""---
name: {kind}
description: {spec["description"]}
aliases: {spec["aliases"]}
tools: read, grep, find, ls, bash, edit, write, contact_supervisor
model: {model}
fallbackModels: {fb}
thinking: {thinking}
systemPromptMode: append
inheritProjectContext: true
inheritSkills: false
defaultContext: fork
acceptanceRole: writer
---

{spec["prompt"]}
"""


def read_agent_frontmatter(path: str) -> dict:
    """极简 frontmatter 解析（仅顶层 key: value），避免引入 YAML 依赖。"""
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


# ---------------------------------------------------------------- commands

def cmd_models(_args) -> int:
    models = fetch_pi_models()
    if not models:
        print("❌ 无法获取模型列表：请确认 pi 已安装且在 PATH 中（pi --list-models）。", file=sys.stderr)
        return 1
    print(f"{'provider/model':<44} {'context':>8}  images")
    try:
        out = subprocess.run(["pi", "--list-models"], capture_output=True, text=True, timeout=30)
        print(out.stdout.rstrip())
    except (FileNotFoundError, subprocess.TimeoutExpired):
        for provider, model in models:
            print(f"{provider}/{model}")
    return 0


def cmd_status(args) -> int:
    settings_path = args.settings
    if not os.path.exists(settings_path):
        print(f"❌ settings.json 不存在: {settings_path}", file=sys.stderr)
        return 1
    with open(settings_path) as f:
        s = json.load(f)

    print("== 主模型 ==")
    print(f"  {s.get('defaultProvider', '?')}/{s.get('defaultModel', '?')}"
          f"  thinking={s.get('defaultThinkingLevel', '?')}")

    sub = s.get("subagents", {})
    overrides = sub.get("agentOverrides", {})
    # 主选以 agentOverrides 为准（defaultModel 只兜底未覆盖的 agent）
    primary = overrides.get("reviewer", {}).get("model") or sub.get("defaultModel", "?")
    fallbacks: list[str] = []
    for agent in ALL_AGENTS:
        fb = overrides.get(agent, {}).get("fallbackModels")
        if fb:
            fallbacks = fb
            break
    print("\n== 子代理 ==")
    print(f"  主选: {primary}")
    print(f"  fallback 链: {', '.join(fallbacks) if fallbacks else '(无)'}")
    deep = overrides.get("reviewer", {}).get("thinking", "?")
    exec_ = overrides.get("worker", {}).get("thinking", "?")
    print(f"  thinking: 深度组={deep}  执行组={exec_}  (defaultThinking={sub.get('defaultThinking', '?')})")
    wd = sub.get("watchdog", {})
    print(f"  watchdog: {'enabled' if wd.get('enabled') else 'disabled'}")

    print("\n== 专用代理 ==")
    agents_dir = args.agents_dir
    found = False
    for kind in SPECIALISTS:
        path = os.path.join(agents_dir, f"{kind}.md")
        meta = read_agent_frontmatter(path)
        if meta:
            found = True
            print(f"  {kind}: {meta.get('model', '?')}  thinking={meta.get('thinking', '?')}"
                  f"  ({path})")
    if not found:
        print(f"  (未配置；目录 {agents_dir} 下无 frontend.md / backend.md)")

    enabled = s.get("enabledModels", [])
    print("\n== enabledModels (Ctrl+P 循环) ==")
    for m in enabled:
        print(f"  {m}")
    return 0


def cmd_set(args) -> int:
    try:
        main_provider, main_model, main_thinking = parse_model(args.main)
        pool_raw = [m.strip() for m in args.sub.split(",") if m.strip()]
        if not pool_raw:
            raise ValueError("--sub 至少需要一个子代理模型")
        pool = []  # [(full, thinking)]
        for item in pool_raw:
            p, m, t = parse_model(item)
            pool.append((f"{p}/{m}", t))
    except ValueError as e:
        print(f"❌ 参数错误: {e}", file=sys.stderr)
        return 2

    main_full = f"{main_provider}/{main_model}"
    primary = pool[0][0]
    # 子代理请求失败时，主模型永远作为 fallback 链尾的最终兜底；去重且不回退到自身。
    fallbacks = list(dict.fromkeys(
        [m for m, _ in pool[1:]] + ([main_full] if main_full != primary else [])
    ))

    # 校验模型是否存在（pi 可用时）；仅警告不阻断
    known = {f"{p}/{m}" for p, m in fetch_pi_models()}
    to_check = [main_full, primary, *fallbacks]
    for kind in ("frontend", "backend"):
        spec = getattr(args, kind)
        if spec:
            try:
                p, m, _ = parse_model(spec)
                to_check.append(f"{p}/{m}")
            except ValueError as e:
                print(f"❌ 参数错误: {e}", file=sys.stderr)
                return 2
    if known:
        for m in to_check:
            if m not in known:
                print(f"⚠️  警告: '{m}' 不在 pi --list-models 输出中，请确认拼写与认证。", file=sys.stderr)
    else:
        print("⚠️  警告: 未检测到 pi，跳过模型存在性校验。", file=sys.stderr)

    settings_path = args.settings
    if not os.path.exists(settings_path):
        print(f"❌ settings.json 不存在: {settings_path}", file=sys.stderr)
        return 1
    with open(settings_path) as f:
        settings = json.load(f)

    settings["defaultProvider"] = main_provider
    settings["defaultModel"] = main_model
    settings["defaultThinkingLevel"] = main_thinking or args.main_thinking
    settings["subagents"] = {
        "defaultModel": primary,
        "defaultThinking": args.exec_thinking,
        "agentOverrides": build_agent_overrides(primary, fallbacks,
                                                args.deep_thinking, args.exec_thinking),
        "watchdog": {
            "enabled": False,
            "main": {"enabled": False, "model": primary, "thinking": "high"},
        },
    }
    enabled = list(dict.fromkeys(
        [main_full, primary, *fallbacks]
        + [m for m in settings.get("enabledModels", []) if m]
    ))
    settings["enabledModels"] = enabled

    agent_files: dict[str, str] = {}
    for kind in SPECIALISTS:
        spec = getattr(args, kind)
        if not spec:
            continue
        p, m, t = parse_model(spec)
        model = f"{p}/{m}"
        thinking = t or args.specialist_thinking
        fb = [x for x in [primary, *fallbacks] if x != model]
        agent_files[os.path.join(args.agents_dir, f"{kind}.md")] = \
            specialist_file_content(kind, model, thinking, fb)

    if args.dry_run:
        print("== dry-run：将写入的 settings.json 关键字段 ==")
        print(json.dumps({
            "defaultProvider": settings["defaultProvider"],
            "defaultModel": settings["defaultModel"],
            "defaultThinkingLevel": settings["defaultThinkingLevel"],
            "subagents": settings["subagents"],
            "enabledModels": settings["enabledModels"],
        }, ensure_ascii=False, indent=2))
        for path, content in agent_files.items():
            print(f"\n== dry-run：将写入 {path} ==\n{content}")
        return 0

    bak = backup(settings_path)
    if bak:
        print(f"🔒 已备份: {bak}")
    atomic_write_json(settings_path, settings)
    print(f"✅ 已写入 {settings_path}")

    if agent_files:
        os.makedirs(args.agents_dir, exist_ok=True)
        for path, content in agent_files.items():
            if os.path.exists(path):
                bak = backup(path)
                print(f"🔒 已备份: {bak}")
            atomic_write_text(path, content)
            print(f"✅ 已写入 {path}")

    print("\n📌 当前路由:")
    print(f"  主模型: {main_provider}/{main_model} (thinking={settings['defaultThinkingLevel']})")
    print(f"  子代理: {primary} → {' → '.join(fallbacks) if fallbacks else '(无 fallback)'}")
    print(f"  thinking 分层: 深度组={args.deep_thinking}  执行组={args.exec_thinking}")
    for kind in SPECIALISTS:
        spec = getattr(args, kind)
        if spec:
            print(f"  {kind} 专用: {spec}")
    print("\n⚠️  提示: 主会话默认模型需重启 pi 后生效；子代理与专用代理配置即时生效。")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(
        prog="model-router-pi",
        description="pi 分层模型路由配置工具（主模型 + 子代理池 + fallback + 前后端专用代理）",
    )
    ap.add_argument("--settings", default=default_settings_path(), help=argparse.SUPPRESS)
    ap.add_argument("--agents-dir", default=default_agents_dir(), help=argparse.SUPPRESS)
    sub = ap.add_subparsers(dest="command", required=True)

    sub.add_parser("models", help="列出 pi 可用模型（pi --list-models）")

    sub.add_parser("status", help="查看当前模型路由配置")

    sp = sub.add_parser("set", help="修改模型路由")
    sp.add_argument("--main", required=True, help="主模型 provider/model[:thinking]（必填）")
    sp.add_argument("--sub", required=True,
                    help="子代理模型池，逗号分隔按优先级；首项主选，其余为 fallback 链（必填）")
    sp.add_argument("--frontend", default="", help="前端专用模型 provider/model[:thinking]（可选）")
    sp.add_argument("--backend", default="", help="后端专用模型 provider/model[:thinking]（可选）")
    sp.add_argument("--main-thinking", default="max", help="主模型未带后缀时的默认 thinking（默认 max）")
    sp.add_argument("--deep-thinking", default="max", help="深度组 thinking（默认 max）")
    sp.add_argument("--exec-thinking", default="high", help="执行组 thinking（默认 high）")
    sp.add_argument("--specialist-thinking", default="max", help="前后端专用代理默认 thinking（默认 max）")
    sp.add_argument("--dry-run", action="store_true", help="仅预览，不写入")

    args = ap.parse_args()
    return {"models": cmd_models, "status": cmd_status, "set": cmd_set}[args.command](args)


if __name__ == "__main__":
    sys.exit(main())
