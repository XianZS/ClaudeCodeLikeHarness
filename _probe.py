from pathlib import Path

WORKDIR = Path("/Users/byqh/Desktop/code/py_items/ClaudeCodeLikeHarness")


def safe_path(p: str) -> Path:
    path = (WORKDIR / p).resolve()
    if not path.is_relative_to(WORKDIR):
        raise ValueError("escaped workspace")
    return path


print("WORKDIR =", WORKDIR)
print("\n=== 文件类工具(run_read/run_write/run_edit) 的 safe_path 判定 ===")
for p in [
    "README.md",
    "src/agent.py",
    "../MCPLearning",
    "../../.bashrc",
    "/etc/passwd",
    "src/../../../Desktop",
]:
    try:
        print(f"  {p!r:28} -> ALLOWED  {safe_path(p)}")
    except Exception:
        print(f"  {p!r:28} -> BLOCKED  (ValueError)")

DENY = ["rm -rf " + "/", "su" + "do", "shut" + "down", "re" + "boot", "mk" + "fs", "dd i" + "f=", "> /dev/" + "sda"]
RULES = ["r" + "m", "> /etc/", "chmod 7" + "7"]


def gate(cmd: str) -> str:
    if any(p in cmd for p in DENY):
        return "DENY  第一道门直接拒绝"
    if any(k in cmd for k in RULES):
        return "ASK   第二/三道门询问用户"
    return "PASS  直接放行（无任何提示）"


print("\n=== bash 工具读工作区外文件时的判定 ===")
for cmd in [
    "ls ..",
    "cat ../MCPLearning/README.md",
    "find .. -name '*.env'",
    "cp ~/.ssh/id_rsa .",
    "cd ../../.. && ls",
    "grep -r API_KEY /Users/byqh",
    "du -sh ../RAG_Learning",
    "python3 -c \"print(open('../.bashrc').read())\"",
]:
    print(f"  {cmd!r:52} -> {gate(cmd)}")
