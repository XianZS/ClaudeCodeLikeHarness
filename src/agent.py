import os
import subprocess
from dotenv import load_dotenv
from anthropic import Anthropic
from pathlib import Path

try:
    import readline

    # macOS 的 libedit 在处理中文输入时有退格问题，这四行修复它
    readline.parse_and_bind("set bind-tty-special-chars off")
    readline.parse_and_bind("set input-meta on")
    readline.parse_and_bind("set output-meta on")
    readline.parse_and_bind("set convert-meta off")
except ImportError:
    pass

load_dotenv()
WORKDIR = Path.cwd()
MODEL = os.getenv("MODEL_NAME")
SYSTEM = (
    "You are an intelligent agent, "
    f"and your current working directory is {WORKDIR}"
    "that you can solve problems raised by users by calling tools."
)
client = Anthropic(
    api_key=os.getenv("API_KEY", "ms-xxx"),
    base_url=os.getenv("BASE_URL", "https://example.com"),
)
TOOLS = [
    {
        "name": "bash",
        "description": "Run a shell command.",
        "input_schema": {
            "type": "object",
            "properties": {"command": {"type": "string"}},
            "required": ["command"],
        },
    },
    {
        "name": "read_file",
        "description": "Read file contents.",
        "input_schema": {
            "type": "object",
            "properties": {"path": {"type": "string"}, "limit": {"type": "integer"}},
            "required": ["path"],
        },
    },
    {
        "name": "write_file",
        "description": "Write content to a file.",
        "input_schema": {
            "type": "object",
            "properties": {"path": {"type": "string"}, "content": {"type": "string"}},
            "required": ["path", "content"],
        },
    },
    {
        "name": "edit_file",
        "description": "Replace exact text in a file once.",
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "old_text": {"type": "string"},
                "new_text": {"type": "string"},
            },
            "required": ["path", "old_text", "new_text"],
        },
    },
    {
        "name": "glob",
        "description": "Find files matching a glob pattern.",
        "input_schema": {
            "type": "object",
            "properties": {"pattern": {"type": "string"}},
            "required": ["pattern"],
        },
    },
]


def run_bash(command: str) -> str:
    dangerous = ["rm -rf /", "sudo", "shutdown", "reboot", "> /dev/"]
    if any(d in command for d in dangerous):
        return "Error: Dangerous command blocked."
    try:
        r = subprocess.run(
            command,
            shell=True,
            cwd=os.getcwd(),
            capture_output=True,
            text=True,
            timeout=120,
        )
        out = (r.stdout + r.stderr).strip()
        return out[:5000] if out else "(no output)"
    except subprocess.TimeoutExpired:
        return "Error: Timeout Error (120s)"
    except Exception as error:
        return f"[Error]: {error}"


def safe_path(p: str) -> Path:
    # 判断是否发生了“路径逃逸”
    path = (WORKDIR / p).resolve()
    if not path.is_relative_to(WORKDIR):
        raise ValueError
    return path


def run_read(path: str, limit: int | None = None) -> str:
    try:
        lines = safe_path(path).read_text().splitlines()
        if limit and limit < len(lines):
            lines = lines[:limit] + [f"... {len(lines)-limit} more lines ..."]
        return "\n".join(lines)
    except FileNotFoundError:
        raise "未找到相关文件"
    except Exception as e:
        return f"Error: {e}"


def run_write(path: str, content: str) -> str:
    try:
        file_path = safe_path(path)
        file_path.parent.mkdir(parents=True, exist_ok=True)
        file_path.write_text(content)
        return f"Wrote {len(content)} words to {path}"
    except Exception as e:
        return f"Error: {e}"


def run_edit(path: str, old_text: str, new_text: str) -> str:
    try:
        file_path = safe_path(path)
        text = file_path.read_text()
        if old_text not in text:
            return f"Error: text not found in {path}"
        file_path.write_text(text.replace(old_text, new_text, 1))
        return f"Edited {path}"
    except FileNotFoundError:
        return "file not found"
    except Exception as e:
        return f"[Error]: {e}"


def run_glob(pattern: str) -> str:
    import glob as g

    try:
        results = []
        for match in g.glob(pattern, root_dir=WORKDIR):
            if (WORKDIR / match).resolve().is_relative_to(WORKDIR):
                results.append(match)
        return "\n".join(results) if results else "(no matches)"
    except Exception as e:
        return f"[Error]: {e}"


TOOL_HANDLERS = {
    "bash": run_bash,
    "read_file": run_read,
    "write_file": run_write,
    "edit_file": run_edit,
    "glob": run_glob,
}

# ═══════════════════════════════════════════════════════════
#  NEW in s04: Hook System (s03 permission logic now via hooks)
# ═══════════════════════════════════════════════════════════

HOOKS = {
    # 用户输入
    "UserPromptSubmit": [],
    # 工具使用前
    "PreToolUse": [],
    # 工具使用后
    "PostToolUse": [],
    # 退出
    "Stop": [],
}


def register_hook(event: str, callback):
    # 注册循环外挂钩
    if event not in HOOKS:
        raise ValueError(f"钩子函数注册失败-{event}")
    else:
        HOOKS[event].append(callback)


def trigger_hooks(event: str, *args):
    # event 为四种情况
    for callback in HOOKS[event]:
        # 循环遍历当前情况的挂钩函数
        result = callback(*args)
        if not result:
            return result
    return None


# ═══════════════════════════════════════════════════════════
#  NEW in s03: Three-Gate Permission Pipeline
# ═══════════════════════════════════════════════════════════

# --- 第一道门：硬拒绝门控
DENY_LIST = [
    "rm -rf /",
    "sudo",
    "shutdown",
    "reboot",
    "mkfs",
    "dd if=",
    "> /dev/sda",
]


def check_deny_list(command: str) -> str | None:
    """
    只要包含违规命令，那么就自动拒绝。
    """
    for pattern in DENY_LIST:
        if pattern in command:
            return f"Blocked: '{pattern}' is on the deny list"
    return None


# --- 第二道门：规则匹配，是否越过工作区等。
PERMISSION_RULES = [
    {
        "tools": ["write_file", "edit_file"],
        "check": lambda args: not (WORKDIR / args.get("path", ""))
        .resolve()
        .is_relative_to(WORKDIR),
        "message": "writing outside workspace",
    },
    {
        "tools": ["bash"],
        "check": lambda args: any(
            kw in args.get("command", "") for kw in ["rm", "> /etc/", "chmod 77"]
        ),
        "message": "potentially destructive command",
    },
]


def check_rules(tool_name: str, args: dict) -> str | None:
    for rule in PERMISSION_RULES:
        if tool_name in rule["tools"] and rule["check"](args):
            return rule["message"]
    return None


# --- 第三道门：用户交互门控
def ask_user(tool_name: str, args: dict, reason: str) -> str:
    print(f"\n\033[33m ⚠️ {reason}\033[0m")
    print(f"    Tool: {tool_name}({args})")
    choice = input("  Allow? [y/n]").strip().lower()
    return "allow" if choice.startswith("y") else "deny"


# --- 校验管道：链接三道门
# def check_permission(block) -> bool:
#     # 进入第一道门控
#     if block.name == "bash":
#         reason = check_deny_list(block.input.get("command", ""))
#         if reason:
#             print(f"\n\033[31m 🙅🏻‍♀️ {reason}\033[0m")
#             return False
#     # 进入第二道门控
#     reason = check_rules(block.name, block.input)
#     # 进入第三道门控
#     if reason:
#         decision = ask_user(block.name, block.input, reason)
#         if decision == "deny":
#             return False
#     return True


# --- 设置权限校验钩子
def permission_hook(block) -> bool:
    # 进入第一道门控
    if block.name == "bash":
        reason = check_deny_list(block.input.get("command", ""))
        if reason:
            print(f"\n\033[31m 🙅🏻‍♀️ {reason}\033[0m")
            return "Permission denied by deny list."
    # 进入第二道门控
    reason = check_rules(block.name, block.input)
    # 进入第三道门控
    if reason:
        decision = ask_user(block.name, block.input, reason)
        if decision == "deny":
            return "Permission denied by user."
    else:
        return "Permission denied by user."
    return None


# --- 设置日志钩子
def log_hook(block):
    """
    --- PerToolUse: log every tool call.
    """
    from pathlib import Path
    from datetime import datetime

    args_preview = str(list(block.input.values())[:2])[:60]
    logs = f"\033[90m[Hook] {block.name}({args_preview})\033[0m"
    print(logs)
    log_file = Path("/Users/byqh/Desktop/code/py_items/ClaudeCodeLikeHarness/src/logs")
    log_file.mkdir(exist_ok=True, parents=True)
    with open(log_file / "logs.txt", mode="a", encoding="utf-8") as file:
        file.write(f"[{str(datetime.now().date())}]\n" + logs + "\n")
    return None


def large_output_hook(block, output):
    """
    PostToolUse: warn on large output.
    """
    if len(str(output)) > 100000:
        print(
            f"\033[33m[HOOK] ⚠ Large output from {block.name}: {len(str(output))} chars\033[0m"
        )
    return None


def context_inject_hook(query: str):
    """
    UserPromptSubmit hook: log user input before it reaches the LLM.
    """
    print(f"\033[90m[HOOK] UserPromptSubmit: working in {WORKDIR}\033[0m")
    return None


def summary_hook(messages: list):
    """
    Stop hook: print summary when loop is about to exit.
    """
    tool_count = sum(
        1
        for m in messages
        for b in (m.get("content") if isinstance(m.get("content"), list) else [])
        if isinstance(b, dict) and b.get("type") == "tool_result"
    )
    print(f"\033[90m[HOOK] Stop: session used {tool_count} tool calls\033[0m")
    return None


# 注册挂钩函数
register_hook("UserPromptSubmit", context_inject_hook)
register_hook("PreToolUse", permission_hook)
register_hook("PreToolUse", log_hook)
register_hook("PostToolUse", large_output_hook)
register_hook("Stop", summary_hook)


def agent_loop(messages: list):
    while True:
        response = client.messages.create(
            model=MODEL,
            system=SYSTEM,
            messages=messages,
            tools=TOOLS,
            max_tokens=8000,
        )
        messages.append({"role": "assistant", "content": response.content})
        if response.stop_reason != "tool_use":
            # 调用“程序退出时挂钩”函数
            force = trigger_hooks("Stop", messages)
            if force:
                messages.append({"role": "user", "content": force})
                continue
            return
        results = []
        for block in response.content:
            if block.type != "tool_use":
                continue
            blocked = trigger_hooks(
                "PreToolUse", block
            )  # 在工具调用前，将当前block传入“工具调用前钩子”函数
            if blocked:
                results.append(
                    {
                        "type": "tool_result",
                        "tool_use_id": block.id,
                        "content": str(blocked),
                    }
                )
                continue
            handler = TOOL_HANDLERS.get(block.name)
            output = handler(**block.input) if handler else f"Unknown: {block.name}"
            trigger_hooks(
                "PostToolUse", block, output
            )  # 在工具调用后，将当前block传入“工具调用后钩子”函数
            results.append(
                {
                    "type": "tool_result",
                    "tool_use_id": block.id,
                    "content": output,
                }
            )
        messages.append({"role": "user", "content": results})


if __name__ == "__main__":
    history = []
    while True:
        try:
            query = input("\033[36ms01 >> \033[0m")
        except (EOFError, KeyboardInterrupt):
            break
        if query in ("q", "quit", "exit"):
            break
        history.append({"role": "user", "content": query})
        agent_loop(history)
        response_content = history[-1]["content"]
        if isinstance(response_content, list):
            for block in response_content:
                if getattr(block, "type", None) == "text":
                    print(block.text)
        print()
