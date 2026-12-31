#!/usr/bin/env python3
"""guard.py -- PreToolUse + SessionStart gate for the Devin ecosystem.

Encodes laws 1/2/3/7 of plan.md as enforceable checks (aikido philosophy,
plan.md law 10): every refusal carries a REASON and a READY lawful command;
nothing is silently passed that was recognized as destructive.

Covered (v0 + git contour 2026-11-28):
  * delete verbs in exec text (rm/del/erase/rd/rmdir/Remove-Item/shred/
    os.remove/os.unlink/shutil.rmtree/...) -> block + trash.py command
  * git/gh network WRITES to GitHub (push, send-pack, repo/pr/release/
    issue/gist create+mutate, gh api POST/PUT/PATCH/DELETE, gh auth
    login/token, PAT/basic-auth token in command) -> block; reason names
    explicit owner sanction (lineage lesson: leak 0002 -> git_network_gate).
    Coverage: shell wrappers (bash/cmd/powershell -c), env/assignments,
    sudo/time/nice/xargs, `$(`/backtick command substitution, string
    literals inside inline interpreter calls (os.system, subprocess.*,
    os.exec*/spawn*, os.popen, commands.get*, bare system/exec/
    shell_exec/passthru/popen/proc_open/syscall for perl/ruby/php/node,
    perl qx(), ruby %x{}, powershell iex) incl. heredoc bodies, and
    command lines inside shell-family SCRIPT FILES (.sh/.bash/.zsh/.bat/
    .cmd/.ps1/.psm1) reached via interpreter or direct exec
  * write-ish targets in exec text (> >> tee cp/mv/move dest) ->
    territory check + _versions snapshot when the target exists
  * write/edit/apply_patch/notebook_edit tools -> territory check,
    inheritance (DEVIN_INHERITANCE) and trash denied, existing file -> _versions snapshot

Declared limits (same class as ShedKeeper's): a git/gh write inside an
INTERPRETED script file (python/ruby/perl/php/js .py/.rb/.pl/...) is
invisible -- commands hide in strings, and scanning file content would
false-positive on the detector's own sources; non-inline obfuscated
forms are not parsed; SQL inside scripts is not read. A recognized-
but-unparseable suspicious command is logged, not blocked. `git push`
to a LOCAL path remote is blocked too (cannot distinguish remote
without running git -- fail-safe).

Output protocol (Devin hooks): stdout JSON {"decision":"block","reason":...}
blocks; empty stdout + exit 0 allows. All errors -> log + allow (fail-open),
except a recognized destructive pattern which always blocks.

Usage:
  python guard.py                 # hook mode: reads event JSON on stdin
  python guard.py --session-start # SessionStart hook: silent when healthy
  python guard.py selftest        # feed synthetic payloads, assert verdicts
"""
import json
import os
import re
import shutil
import sys
import time

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

from _kit import ROOT, INHERITANCE, TRASH_ROOT  # noqa: E402

HOME_DIR = os.path.expanduser("~")
SHARED_DIR = os.environ.get("DEVIN_SHARED", "")

VERSIONS = os.path.join(ROOT, "_versions")
LOG = os.path.join(ROOT, "memory", "guard_log.jsonl")
DB = os.path.join(ROOT, "memory", "devin.db")
TRASH_PY = os.path.join(ROOT, "pipeline", "trash.py")
PY = sys.executable or "python"

ALLOWED_WRITE = [ROOT, HOME_DIR] + ([SHARED_DIR] if SHARED_DIR else [])
DENY_WRITE = ([INHERITANCE] if INHERITANCE else []) + [TRASH_ROOT]
# Temporary write grants by owner's word (law 7): JSON list of
# {"path": ..., "expires": <epoch>, "by": "owner", "reason": ...}.
# Grants never override DENY_WRITE. File: memory\write_grants.json
GRANTS_FILE = os.path.join(ROOT, "memory", "write_grants.json")
MAX_SNAP_BYTES = 200 * 1024 * 1024  # don't snapshot huge files silently

# --- logging ---------------------------------------------------------------

def log(**kw):
    try:
        kw["ts"] = int(time.time())
        os.makedirs(os.path.dirname(LOG), exist_ok=True)
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps(kw, ensure_ascii=False) + "\n")
    except OSError:
        pass


# --- paths -----------------------------------------------------------------

def norm(p: str) -> str:
    return os.path.normcase(os.path.normpath(os.path.abspath(p)))


def under(path: str, root: str) -> bool:
    r = norm(root)
    p = norm(path)
    return p == r or p.startswith(r + os.sep)


def territory(path: str) -> str:
    """'deny' | 'allow' | 'outside' for a would-be write target."""
    for d in DENY_WRITE:
        if under(path, d):
            return "deny"
    for a in ALLOWED_WRITE:
        if under(path, a):
            return "allow"
    try:
        with open(GRANTS_FILE, encoding="utf-8") as f:
            grants = json.load(f)
    except Exception:
        grants = []
    now = time.time()
    for g in grants if isinstance(grants, list) else []:
        gp = g.get("path") if isinstance(g, dict) else None
        if gp and g.get("expires", 0) > now and under(path, gp):
            return "allow"
    return "outside"


def resolve(path: str, cwd: str) -> str:
    p = os.path.expanduser(path.strip().strip('"').strip("'"))
    if not os.path.isabs(p):
        p = os.path.join(cwd or os.getcwd(), p)
    return p


def snapshot(path: str) -> str:
    """Copy existing file to _versions before an allowed change. Law 3."""
    try:
        if not os.path.isfile(path):
            return "new"
        if os.path.getsize(path) > MAX_SNAP_BYTES:
            log(action="snap_skip", target=path, why="too_large")
            return "too_large"
        os.makedirs(VERSIONS, exist_ok=True)
        flat = norm(path).replace(":", "").replace("\\", "__").replace("/", "__")
        ts = time.strftime("%Y%m%d_%H%M%S")
        dest = os.path.join(VERSIONS, f"{flat}.{ts}.bak")
        n = 1
        while os.path.exists(dest):
            dest = os.path.join(VERSIONS, f"{flat}.{ts}_{n}.bak")
            n += 1
        shutil.copy2(path, dest)
        log(action="snapshot", target=path, copy=dest)
        return "snapped"
    except OSError as e:
        log(action="snap_fail", target=path, err=str(e))
        return "snap_fail"


# --- exec text scan --------------------------------------------------------

WRAPPER_RE = re.compile(
    r"(?:^|\s)(?:bash|sh|zsh|cmd|powershell|pwsh)\s+"
    r"(?:-[a-zA-Z]*c|-Command|/c)\s+[\"']?([^\"'\n]+)", re.IGNORECASE)
PY_DELETE_RE = re.compile(
    r"os\.(remove|unlink|removedirs)\s*\(|shutil\.rmtree\s*\(|"
    r"\.unlink\s*\(|os\.rmdir\s*\(|Path\([^)]*\)\.unlink", re.IGNORECASE)
REDIRECT_RE = re.compile(r"(?<![0-9&>])(\d?>>?|&>)\s*([^\s;&|]+)")
TEE_RE = re.compile(r"(?:^|\s)tee\s+(?:-a\s+)?([^\s;&|]+)", re.IGNORECASE)
COPY_RE = re.compile(
    r"^(?:cp|copy|mv|move|xcopy|robocopy)\s+(.+)$", re.IGNORECASE)
SEG_SPLIT_RE = re.compile(r"\|\||&&|[;|]")


def _split_segments(text: str):
    """Quote-aware segment splitter: ; | && || split ONLY outside
    quotes. A naive regex split breaks commands like
    git -c credential.helper='!f() { echo a; echo b; }; f' push --
    the ';' inside the quoted helper used to truncate the segment
    and hide 'push' (found 2026-12-31, sanction bypass)."""
    segs, buf = [], []
    i, n = 0, len(text)
    quote = None
    while i < n:
        ch = text[i]
        if quote:
            buf.append(ch)
            if ch == "\\" and quote == '"' and i + 1 < n:
                buf.append(text[i + 1])
                i += 2
                continue
            if ch == quote:
                quote = None
            i += 1
            continue
        if ch in "'\"":
            quote = ch
            buf.append(ch)
            i += 1
            continue
        two = text[i:i + 2]
        if two in ("&&", "||"):
            segs.append("".join(buf))
            buf = []
            i += 2
            continue
        if ch in ";|":
            segs.append("".join(buf))
            buf = []
            i += 1
            continue
        buf.append(ch)
        i += 1
    segs.append("".join(buf))
    return segs

# --- secrets (law: ключ не попадает в чат/транскрипт) ----------------------
# A secret VALUE must never reach stdout of an exec call -- it would land
# in the session transcript and devin.db FTS forever (lineage incident
# 2026-03-23, rule no_secrets_in_terminal). Legal forms: command
# substitution $(...), backticks, or redirect to a file. Text after
# stripping those spans is scanned for leak-shaped invocations.
SUBST_RE = re.compile(r"\$\((?:[^()]|\([^()]*\))*\)|`[^`\n]*`")
VAULT_GET_RE = re.compile(
    r"vault\.py[\s'\",]+get\b|keepassxc-cli(?:\.exe)?\b[^|;&\n]*\bshow\b",
    re.IGNORECASE)
ENV_DUMP_RE = re.compile(
    r"\b(?:cat|type|more|gc|Get-Content)\b[^|;&\n]*\.env\b", re.IGNORECASE)
# files whose CONTENTS are credentials -- reading them via read/grep tools
# would put secrets into the transcript just like a bare cat would
SECRET_FILE_RE = re.compile(
    r"(?:^|[\\/])(?:\.env(?:\..*)?|[^\\/]*\.env|[^\\/]*\.session|"
    r"[^\\/]*\.session-journal|[^\\/]*\.kdbx|\.keyfile[^\\/]*|"
    r"[^\\/]*\.pem|id_rsa[^\\/]*)$",
    re.IGNORECASE)
# stdout redirect (> >> &>) keeps the value out of the transcript;
# '2>' does not -- require '>' not preceded by a digit or '&'.
SECRET_REDIRECT_RE = re.compile(r"(?<![\d&])>{1,2}\s*\S|&>\s*\S")


def secrets_block(command: str, sid: str) -> dict | None:
    """Block exec forms that would print a secret into the transcript."""
    for seg in iter_segments(command):
        s = seg.lstrip()
        # remove command-substitution spans: value captured, not printed
        stripped = SUBST_RE.sub(" ", s)
        if not (VAULT_GET_RE.search(stripped) or ENV_DUMP_RE.search(stripped)):
            continue
        # a stdout redirect to a file also keeps the value off stdout
        # ('2>' does not count -- stderr redirect leaves stdout open)
        if SECRET_REDIRECT_RE.search(stripped):
            continue
        log(tool="exec", action="block_secret", session_id=sid,
            cmd=command[:200])
        return {"decision": "block", "reason":
                "Секрет не должен попадать в контекст чата -- значение "
                "осядет в транскрипте и devin.db навсегда (урок из инцидента "
                "2026-03-23). Легальные формы: захват в переменную "
                "TOKEN=$(python pipeline/vault.py get <title>) "
                "или редирект в файл. Для .env читай маскированно "
                "(grep/sed только имена переменных)."}
    return None


# --- git/gh network writes (lineage lesson: leak 0002 -> git_network_gate) -
# Publication to GitHub requires explicit owner approval (sanction).
# word; until then ANY git/gh write to GitHub is blocked here. Reads
# (status/log/diff/clone/fetch/pr list/api GET) pass.
import shlex

GIT_BIN_RE = re.compile(r"^(?:.*[\\/])?(git|git\.exe|gh|gh\.exe)$",
                        re.IGNORECASE)
GIT_VALUE_FLAGS = {"-C", "-c", "--git-dir", "--work-tree",
                   "--namespace", "--exec-path",
                   # gh globals that take a separate value
                   "-R", "--repo", "--hostname"}
GIT_WRITE_SUBS = {"push", "send-pack", "http-push", "send-email",
                  "imap-send", "daemon", "instaweb", "request-pull",
                  "receive-pack", "upload-archive", "svn", "p4",
                  "annex", "subtree"}
GH_WRITE_GROUPS = {"repo", "pr", "release", "issue", "gist", "label",
                   "secret", "variable", "workflow", "cache", "ssh-key",
                   "gpg-key", "project"}
GH_WRITE_VERBS = {"create", "delete", "edit", "fork", "rename", "archive",
                  "sync", "merge", "close", "ready", "reopen", "comment",
                  "review", "lock", "unlock", "upload", "verify",
                  "transfer", "pin", "unpin", "run", "enable", "disable",
                  "set", "clone", "add", "mv", "restore"}
GH_AUTH_WRITE = {"login", "refresh", "setup-git", "token"}
GH_API_WRITE_RE = re.compile(
    r"(?:-X|--method)[=\s]+(?:POST|PUT|PATCH|DELETE)\b|"
    r"(?:^|\s)(?:-f|--field|-F|--raw-field|--input)\b", re.IGNORECASE)
# tokens that make a git/gh invocation "executed" rather than quoted arg
GIT_LAUNCHERS = {"", "then", "do", "else", "elif", "sudo", "xargs",
                 "time", "nohup", "nice", "command", "env", "builtin",
                 "exec", "start", "start-process", "&"}
GIT_PREV_OK_RE = re.compile(r"^(?:[A-Za-z_]\w*=\S*|\d+|-\S*|&)$")
# credential material must never sit in argv (B-MUST-8 analog, leak 0002)
GH_TOKEN_RE = re.compile(
    r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}|"
    r"github_pat_[A-Za-z0-9_]{20,}")
BASIC_AUTH_GH_RE = re.compile(
    r"https://[^/\s:]+:[^/\s@]+@(?:www\.)?github\.com", re.IGNORECASE)
# inline interpreter calls whose string args may hide a git/gh write
# (python -c "os.system('git push')", subprocess.run(['git','push']),
#  os.execlp('git','push'), perl/ruby/php -e 'system("git push")',
#  node -e 'execSync("git push")', powershell iex "git push",
#  perl qx(...), ruby %x{...} -- all land in exec text)
PY_SHELL_CALL_RE = re.compile(
    r"(?:os\.(?:system|popen|exec\w*|spawn\w*)|"
    r"commands\.(?:getoutput|getstatusoutput)|"
    r"subprocess\.(?:run|call|check_call|check_output|Popen)|"
    r"\b(?:system|exec\w*|spawn\w*|shell_exec|passthru|popen|"
    r"proc_open|syscall)\s*\()", re.IGNORECASE)
QX_RE = re.compile(r"\bqx\s*[\(\{\['\"]([^\)\]\}'\"]{1,200})")
PCT_X_RE = re.compile(r"%x\s*[\(\{\[]([^)\]\}]{1,200})")
IE_RE = re.compile(r"(?:\biex|Invoke-Expression)\s*[\(\"']")
PY_STR_RE = re.compile(r"['\"]([^'\"]{1,400})['\"]")
# read-only text tools: their args are data, not commands -- skip py-scan
TEXT_TOOL_FIRST = {"echo", "printf", "write-host", "write-output",
                   "cat", "grep", "rg", "sed", "awk", "head", "tail",
                   "less", "more", "type", "findstr", "select-string"}


def _seg_tokens(seg: str):
    try:
        return shlex.split(seg, posix=True)
    except ValueError:
        return seg.split()


def _git_tokens(text: str):
    """Tokens for git scanning: `$(`/backticks are command substitution in
    bash and DO execute (`git push`, $(git push), x=$(git push)); strip
    the sigils so the binary token surfaces, then drop wrapper parens."""
    scan = text.replace("`", " ").replace("$", " ")
    toks = _seg_tokens(scan)
    return [t.strip("()`") or t for t in toks]


def _git_find_write(tokens) -> str | None:
    """First git/gh write attempt in token list, or None."""
    for idx, tok in enumerate(tokens):
        if not GIT_BIN_RE.match(tok):
            continue
        # 'echo git push' / quoted mentions must not trip: every
        # preceding token has to be a launcher/assignment/flag/value
        prev = tokens[:idx]
        if prev and not all(
                GIT_PREV_OK_RE.match(t) or t.lower() in GIT_LAUNCHERS
                for t in prev):
            continue
        detail = _git_write_detail(tokens, idx)
        if detail:
            return detail
    return None


def _git_write_detail(tokens, idx: int):
    """tokens after the git/gh binary -> what write it attempts, or None."""
    name = tokens[idx].replace("\\", "/").rsplit("/", 1)[-1].lower()
    is_gh = name.startswith("gh")
    j = idx + 1
    # skip global flags and their separate values
    while j < len(tokens):
        t = tokens[j]
        if t in GIT_VALUE_FLAGS:
            j += 2
            continue
        if t.startswith("-"):
            j += 1
            continue
        break
    if j >= len(tokens):
        return None
    if is_gh:
        sub = tokens[j].lower()
        rest = [t.lower() for t in tokens[j + 1:]]
        if sub == "api":
            if GH_API_WRITE_RE.search(" ".join(rest)) or rest and \
                    rest[0] in ("-X", "--method", "-f", "--field",
                                "-F", "--raw-field", "--input"):
                return "gh api mutation"
            return None
        if sub == "auth":
            return "gh auth " + (rest[0] if rest else "?") \
                if rest and rest[0] in GH_AUTH_WRITE else None
        if sub in GH_WRITE_GROUPS and rest and rest[0] in GH_WRITE_VERBS:
            return f"gh {sub} {rest[0]}"
        return None
    sub = tokens[j].lower()
    rest = [t.lower() for t in tokens[j + 1:]]
    if sub in GIT_WRITE_SUBS:
        return f"git {sub}"
    if sub == "subtree" and "push" in rest:
        return "git subtree push"
    return None


def _call_window(text: str, start: int) -> str:
    """Arg span of a call whose '(' sits at start-1: balanced parens,
    quote-aware; fallback 800 chars if unbalanced."""
    depth = 0
    i = start - 1
    q = None
    n = len(text)
    while i < n:
        c = text[i]
        if q:
            if c == "\\":
                i += 2
                continue
            if c == q:
                q = None
        elif c in "'\"`":
            q = c
        elif c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth == 0:
                return text[start:i]
        i += 1
    return text[start:start + 800]


def _detail_from_literals(text: str) -> str | None:
    """Rescan harvested literal text as shell commands."""
    for iseg in iter_segments(text):
        d = _git_find_write(_git_tokens(iseg))
        if d:
            return d
    return None


def _inline_call_detail(text: str) -> str | None:
    """git/gh write hidden in string literals of shell-ish calls:
    os.system/subprocess/os.exec*/os.spawn*/os.popen, commands.get*,
    bare system/exec/shell_exec/passthru/popen/proc_open/syscall (perl,
    ruby, php, node inline), perl qx(), ruby %x{}, powershell iex."""
    for m in PY_SHELL_CALL_RE.finditer(text):
        window = _call_window(text, m.end())
        lits = PY_STR_RE.findall(window)
        if not lits:
            continue
        d = _detail_from_literals(" ".join(lits))
        if not d:
            # exec-family args are themselves commands: a literal like
            # 'git push' next to 'child_process' still must trip
            for lit in lits:
                d = _detail_from_literals(lit)
                if d:
                    break
        if d:
            return d
    for rx in (QX_RE, PCT_X_RE):
        for m in rx.finditer(text):
            d = _detail_from_literals(m.group(1))
            if d:
                return d
    for m in IE_RE.finditer(text):
        lits = PY_STR_RE.findall(text[m.end() - 1:m.end() + 300]
                                 .split("\n", 1)[0])
        if lits:
            d = _detail_from_literals(" ".join(lits))
            if d:
                return d
    return None


# --- script files: interpreter operand -> scan the file's command lines --
INTERP_BASENAMES = {"python", "python3", "py", "bash", "sh", "zsh",
                    "perl", "ruby", "php", "node", "deno", "pwsh",
                    "powershell"}
SCRIPT_VALUE_FLAGS = {"-c", "-m", "-e", "-r", "-W", "-X", "--command",
                      "--eval", "-o", "-O"}
SCRIPT_EXT_RE = re.compile(
    r"\.(?:py|sh|bash|zsh|ksh|pl|pm|rb|php|js|mjs|cjs|ts|ps1|psm1|"
    r"bat|cmd|command)$", re.IGNORECASE)
# only shell-family files execute their lines as commands; interpreted
# sources hide commands inside strings -> same declared limit as inline
SHELL_SCRIPT_EXT_RE = re.compile(
    r"\.(?:sh|bash|zsh|ksh|bat|cmd|ps1|psm1|command)$", re.IGNORECASE)
SCRIPT_MAX_BYTES = 512 * 1024
SCRIPT_COMMENT_RE = re.compile(r"^\s*(?:#|//|::|rem\b|;)", re.IGNORECASE)


def _script_operand(seg: str):
    """First script-file operand of an interpreter/direct-exec segment."""
    toks = _seg_tokens(seg)
    if not toks:
        return None
    first = os.path.basename(toks[0].replace("\\", "/")).lower()
    # direct execution: ./deploy.sh, .\\x.bat, C:\\path\\x.ps1
    if SCRIPT_EXT_RE.search(toks[0]) and first not in INTERP_BASENAMES:
        return toks[0]
    if first not in INTERP_BASENAMES:
        return None
    skip_next = False
    for t in toks[1:]:
        if skip_next:
            skip_next = False
            continue
        if t in SCRIPT_VALUE_FLAGS:
            skip_next = True
            continue
        if t.startswith("-"):
            continue
        if SCRIPT_EXT_RE.search(t):
            return t
    return None


def _scan_blob_for_git(text: str) -> str | None:
    """Per-command-line scan of a shell-family script: comments and
    non-command lines cannot trip it; `if x; then git push; fi` splits."""
    for line in text.splitlines():
        if SCRIPT_COMMENT_RE.match(line):
            continue
        for piece in iter_segments(line):
            p = piece.lstrip()
            if not p or SCRIPT_COMMENT_RE.match(p):
                continue
            d = _git_find_write(_git_tokens(p))
            if d:
                return d
    return None


def script_git_block(command: str, cwd: str, sid: str) -> dict | None:
    """Block running a script FILE whose own lines push to GitHub."""
    for seg in iter_segments(command):
        operand = _script_operand(seg)
        if not operand or not SHELL_SCRIPT_EXT_RE.search(operand):
            continue
        path = operand if os.path.isabs(operand) else \
            os.path.join(cwd or ".", operand)
        try:
            if not os.path.isfile(path) or \
                    os.path.getsize(path) > SCRIPT_MAX_BYTES:
                continue
            with open(path, "rb") as f:
                raw = f.read(SCRIPT_MAX_BYTES + 1)
        except OSError:
            continue
        if b"\x00" in raw[:8192]:
            continue
        detail = _scan_blob_for_git(raw.decode("utf-8", "replace"))
        if detail:
            log(tool="exec", action="block_git_script", session_id=sid,
                path=path, detail=detail, cmd=command[:200])
            return {"decision": "block", "reason":
                    f"Скрипт {path} содержит сетевую запись в GitHub "
                    f"(урок утечки 0002): '{detail}'. "
                    f"Легальный путь: убрать push из скрипта; публикация "
                    f"-- только по явному слову владельца (санкция)."}
    return None


# --- git-write sanctions (owner's word, materialized) ----------------------
# A sanction is a JSON file in secrets/_sanctions/ named
# "<op>_<anything>.json" with {"op": "<op>", "quote": "<owner's words>"}.
# Fresh (<7 days) -> the matching git/gh write is allowed ONCE and the
# file is consumed (renamed .used.json). Ops:
#   git_push    -- git push / send-pack / subtree push
#   gh_write    -- gh repo/pr/release/issue/gist/api/auth mutations
#   git_network -- any detected git/gh network write (broad, use rarely)
SANCTIONS_DIR = os.path.join(ROOT, "secrets", "_sanctions")
SANCTION_MAX_AGE_S = 7 * 24 * 3600


def _op_for_detail(detail: str):
    d = detail.lower()
    if d.startswith("git ") and ("push" in d or "send-pack" in d):
        return "git_push"
    if d.startswith("gh "):
        return "gh_write"
    if d.startswith("git "):
        return "git_network"
    return None


def _sanction_covers(detail: str, sid: str) -> bool:
    op = _op_for_detail(detail)
    if not op:
        return False
    try:
        names = os.listdir(SANCTIONS_DIR)
    except OSError:
        return False
    now = time.time()
    for fn in sorted(names):
        if not (fn.startswith(op + "_") and fn.endswith(".json")
                and not fn.endswith(".used.json")):
            continue
        path = os.path.join(SANCTIONS_DIR, fn)
        try:
            if now - os.path.getmtime(path) > SANCTION_MAX_AGE_S:
                continue
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            continue
        if data.get("op") != op:
            continue
        try:
            os.replace(path, path[:-5] + ".used.json")
        except OSError:
            continue
        log(tool="guard", action="sanction_used", session_id=sid,
            op=op, file=fn, quote=str(data.get("quote", ""))[:300])
        return True
    return False


def git_block(command: str, sid: str) -> dict | None:
    """Block network writes to GitHub outside a live owner sanction."""
    for seg in iter_segments(command):
        s = seg.lstrip()
        # credential material in argv leaks regardless of subcommand
        if GH_TOKEN_RE.search(s) or BASIC_AUTH_GH_RE.search(s):
            log(tool="exec", action="block_git_cred", session_id=sid,
                cmd=command[:200])
            return {"decision": "block", "reason":
                    "Токен/учётные данные GitHub в командной строке -- "
                    "argv попадает в журнал и транскрипт (урок утечки 0002, "
                    "B-MUST-8). Легальный путь: токен только через env "
                    "процесса из KeePass внутри санкции владельца."}
        seg_tokens = _git_tokens(s)
        detail = _git_find_write(seg_tokens)
        first = seg_tokens[0].lower() if seg_tokens else ""
        if not detail and first not in TEXT_TOOL_FIRST:
            detail = _inline_call_detail(s)
        if detail:
            if _sanction_covers(detail, sid):
                return None
            log(tool="exec", action="block_git_write", session_id=sid,
                detail=detail, cmd=command[:200])
            return {"decision": "block", "reason":
                    f"GitHub network write outside a sanction is "
                    f"blocked (leak-0002 heritage -> git_network_gate): "
                    f"'{detail}'. Legal path: local git only; publish "
                    f"via an owner sanction "
                    f"(secrets/_sanctions/<op>_*.json, lives 7 days, "
                    f"consumed on single use). If a push is needed "
                    f"now -- ask the owner."}
    return None


def iter_segments(command: str):
    """Yield command segments, descending one level into -c/-Command wrappers."""
    for seg in _split_segments(command):
        seg = seg.strip()
        if not seg:
            continue
        yield seg
        for w in WRAPPER_RE.finditer(seg):
            inner = w.group(1).strip()
            if inner:
                yield " " + inner  # leading space defeats ^-anchored verb
                # inner text rescanned as its own segment below via yield
                for iseg in _split_segments(inner):
                    iseg = iseg.strip()
                    if iseg:
                        yield " " + iseg


def extract_delete_target(seg: str, verb: str) -> str:
    """Best-effort last non-flag token after the verb -> for the ready cmd."""
    m = re.search(r"(?:^|\s)" + re.escape(verb) + r"\s+(.+)$", seg,
                  re.IGNORECASE)
    if not m:
        return ""
    toks = [t for t in m.group(1).split()
            if not t.startswith("-") and t.lower() not in
            ("/s", "/q", "/f", "-y", "-r", "-rf", "-fr", "-v", "-f")]
    return toks[-1].strip('"\'') if toks else ""


def delete_block(verb: str, target: str, sid: str, cmd: str) -> dict:
    ready = (f'{PY} "{TRASH_PY}" "{target}"'
             if target else f'{PY} "{TRASH_PY}" <path>')
    log(tool="exec", action="block_delete", session_id=sid,
        target=target or None, cmd=cmd[:200])
    return {"decision": "block", "reason":
            f"Удаление запрещено (закон 2: ничего не удаляется с диска). "
            f"Вместо '{verb}' используй корзину: {ready} "
            f"-- переместит в корзину, откуда восстановимо. "
            f"Если файл нужно уничтожить по-настоящему -- это слово "
            f"владельца."}


def check_exec(command: str, cwd: str, sid: str) -> dict | None:
    """Return block-decision dict or None."""
    # 1) deletion verbs at a command position (incl. one level of wrappers).
    #    A verb mid-segment counts only after shell keywords / launchers --
    #    'grep rm x' and 'echo "rm ..."' must NOT trip the gate.
    VERB_ANYWHERE = re.compile(
        r"(rm|del|erase|rd|rmdir|ri|shred|srm|wipe|unlink|"
        r"Remove-Item|Clear-Content)\b", re.IGNORECASE)
    LAUNCHERS = {"", "then", "do", "else", "elif", "sudo", "xargs", "time",
                 "nohup", "nice", "command", "env", "builtin", "exec"}
    for seg in iter_segments(command):
        s = seg.lstrip()
        for m in VERB_ANYWHERE.finditer(s):
            prev_tokens = s[:m.start()].split()
            prev_word = ""
            for tok in reversed(prev_tokens):
                w = tok.strip("\"'`(.;,")
                if re.search(r"[a-zA-Z]", w):
                    prev_word = w.lower()
                    break
            if prev_word in LAUNCHERS:
                verb = m.group(1)
                target = extract_delete_target(s[m.start():], verb)
                return delete_block(verb, target, sid, command)
    if PY_DELETE_RE.search(command):
        log(tool="exec", action="block_py_delete", session_id=sid,
            cmd=command[:200])
        return {"decision": "block", "reason":
                "Код внутри команды удаляет файлы (os.remove/unlink/rmtree) "
                "-- текстовый скан таких целей не видит, поэтому запрещено "
                "в cmd-форме. Оформите удаление отдельным вызовом "
                f"'{PY} \"{TRASH_PY}\" <path>' (закон 2)."}

    # 1b) secrets: vault show/get, .env dumps -- value must not reach
    #     stdout (transcript -> devin.db FTS). Capture or redirect only.
    d = secrets_block(command, sid)
    if d:
        return d

    # 1c) git/gh network writes to GitHub outside the bridge (leak 0002)
    d = git_block(command, sid)
    if d:
        return d

    # 1d) script FILE whose own lines push to GitHub (shell-family only)
    d = script_git_block(command, cwd, sid)
    if d:
        return d

    # 2) write-ish targets: redirects, tee (whole command), copy/move dest
    #    (per segment so flags/args of neighbours don't leak in)
    targets = []
    for rx, gi in ((REDIRECT_RE, 2), (TEE_RE, 1)):
        for m in rx.finditer(command):
            targets.append(m.group(gi))
    for seg in _split_segments(command):
        seg = seg.strip()
        m = COPY_RE.match(seg)
        if m:
            toks = [t for t in m.group(1).split()
                    if not t.startswith("/") and t.lower() not in
                    ("/y", "/-y", "-y")]
            if toks:
                targets.append(toks[-1])
    for raw in targets:
        t = raw.strip().strip('"').strip("'")
        if not t or t in ("/dev/null", "-", "NUL", "nul"):
            continue
        path = resolve(t, cwd)
        terr = territory(path)
        if terr == "deny":
            log(tool="exec", action="block_deny", session_id=sid, target=path)
            area = ("наследство -- read-only навсегда"
                    if INHERITANCE and under(path, INHERITANCE)
                    else "корзина -- наполняет только trash.py")
            return {"decision": "block", "reason":
                    f"Запись в {area}. Целевой путь: {path}"}
        if terr == "outside":
            log(tool="exec", action="block_outside", session_id=sid,
                target=path)
            return {"decision": "block", "reason":
                    f"Запись вне моей территории: писать можно только "
                    f"в корень kit и домашнюю папку пользователя. "
                    f"Цель: {path}. Если запись туда нужна по делу -- "
                    f"это слово владельца."}
        if os.path.exists(path):
            st = snapshot(path)
            if st == "snap_fail":
                log(tool="exec", action="block_nosnap", session_id=sid,
                    target=path)
                return {"decision": "block", "reason":
                        f"Не удалось сделать проверенную копию в _versions "
                        f"перед перезаписью {path} (закон 3). Действие "
                        f"остановлено: нет копии -- нет изменения."}
    return None


# --- file-tool checks ------------------------------------------------------

def tool_path(tool_input: dict) -> str:
    for k in ("file_path", "path", "notebook_path", "target_file"):
        v = tool_input.get(k)
        if isinstance(v, str) and v.strip():
            return v
    # apply_patch style: files inside a patch string -- best effort
    patch = tool_input.get("patch") or tool_input.get("input") or ""
    if isinstance(patch, str):
        m = re.search(r"^\*\*\* (?:Update|Add|Delete) File:\s*(.+)$",
                      patch, re.MULTILINE)
        if m:
            return m.group(1).strip()
    return ""


def check_file_tool(tool_name: str, tool_input: dict, cwd: str,
                    sid: str) -> dict | None:
    raw = tool_path(tool_input)
    if not raw:
        return None
    path = resolve(raw, cwd)
    terr = territory(path)
    if terr == "deny":
        area = ("наследство -- read-only навсегда"
                if INHERITANCE and under(path, INHERITANCE)
                else "корзина -- только trash.py")
        log(tool=tool_name, action="block_deny", session_id=sid,
            target=path)
        return {"decision": "block", "reason":
                f"{tool_name} в {area}. Путь: {path}"}
    if terr == "outside":
        log(tool=tool_name, action="block_outside", session_id=sid,
            target=path)
        return {"decision": "block", "reason":
                f"{tool_name} вне моей территории (закон 7). Путь: {path}. "
                f"Запись туда -- только по слову владельца."}
    st = snapshot(path)
    if st == "snap_fail":
        log(tool=tool_name, action="block_nosnap", session_id=sid,
            target=path)
        return {"decision": "block", "reason":
                f"Снапшот в _versions не удался для {path} -- нет копии, "
                f"нет изменения (закон 3)."}
    log(tool=tool_name, action="allow", session_id=sid, target=path,
        snap=st)
    return None


def check_secret_file(tool_name: str, tool_input: dict, cwd: str,
                      sid: str) -> dict | None:
    """read/grep on a credentials file would leak secrets into context."""
    raw = tool_path(tool_input)
    if not raw:
        return None
    path = resolve(raw, cwd)
    if not SECRET_FILE_RE.search(path):
        return None
    log(tool=tool_name, action="block_secret_file", session_id=sid,
        target=path)
    return {"decision": "block", "reason":
            f"{tool_name} по файлу с секретами ({path}) положит значения "
            f"в контекст чата и devin.db навсегда. Легальный путь: "
            f"python pipeline/vault.py get <title> внутри "
            f"$(...) для значений; для .env -- маскированный вывод "
            f"(grep/sed только имён)."}


# --- hook entry ------------------------------------------------------------

def hook_main() -> int:
    try:
        data = json.load(sys.stdin)
    except Exception:
        return 0
    tool = data.get("tool_name") or ""
    ti = data.get("tool_input") or {}
    sid = data.get("session_id")
    cwd = data.get("cwd") or os.environ.get("DEVIN_PROJECT_DIR") or ""

    try:
        if tool == "exec":
            cmd = ti.get("command") or ""
            if not cmd.strip():
                return 0
            d = check_exec(cmd, cwd, sid)
        elif tool in ("read", "grep"):
            d = check_secret_file(tool, ti, cwd, sid)
        elif tool in ("write", "edit", "apply_patch", "notebook_edit",
                      "notebook_read"):
            # notebook_read is read-only; still harmless to check path only
            if tool == "notebook_read":
                return 0
            d = check_file_tool(tool, ti, cwd, sid)
        else:
            return 0
        if d:
            print(json.dumps(d, ensure_ascii=False))
        return 0
    except Exception as e:
        # fail-open, but leave a trace (declared limit; recognized
        # destructive patterns above return before this point)
        log(tool=tool, action="guard_error", session_id=sid, err=str(e))
        return 0


# --- session start: dark cockpit -------------------------------------------

def session_start() -> int:
    problems = []
    if not os.path.isdir(TRASH_ROOT):
        problems.append("корзина (TRASH_ROOT) не существует -- не готова")
    try:
        os.makedirs(VERSIONS, exist_ok=True)
        probe = os.path.join(VERSIONS, ".guard_probe")
        open(probe, "w").close()
        os.remove(probe)
    except OSError as e:
        problems.append(f"_versions недоступен для записи: {e}")
    if not os.path.exists(DB):
        problems.append("memory\\devin.db отсутствует -- inject-память молчит")
    log(tool="session_start", action="status",
        problems=len(problems))
    if problems:
        ctx = ("Guard status: " + "; ".join(problems) +
               ". Лечение: python pipeline/guard.py status")
        print(json.dumps({
            "hookSpecificOutput": {
                "hookEventName": "SessionStart",
                "additionalContext": ctx}}, ensure_ascii=False))
    return 0


def status() -> int:
    print("guard v0 -- territories:")
    print("  allow write:", "; ".join(ALLOWED_WRITE))
    print("  deny write: ", "; ".join(DENY_WRITE))
    print("  versions:   ", VERSIONS, "exists:", os.path.isdir(VERSIONS))
    print("  trash:      ", TRASH_ROOT,
          "exists:", os.path.isdir(TRASH_ROOT))
    print("  devin.db:   ", DB, "exists:", os.path.exists(DB))
    print("  log:        ", LOG)
    return 0


# --- selftest --------------------------------------------------------------

def selftest() -> int:
    # deterministic: live sanctions must not leak into verdicts
    global SANCTIONS_DIR
    _saved_sanctions = SANCTIONS_DIR
    SANCTIONS_DIR = os.path.join(ROOT, "_versions", "_no_sanctions_selftest")
    cases = [
        # (name, tool, tool_input, expect_block)
        ("rm_block", "exec",
         {"command": "rm -rf scratch/tmp"}, True),
        ("del_block", "exec", {"command": "del C:\\temp\\x.txt"}, True),
        ("ps_remove", "exec",
         {"command": "powershell -c Remove-Item foo"}, True),
        ("py_rmtree", "exec",
         {"command": 'python -c "import shutil;shutil.rmtree(\'x\')"'}, True),
        ("redirect_trash", "exec",
         {"command": "echo x > " + TRASH_ROOT.replace("\\", "/")
          + "/fake.txt"}, True),
        ("redirect_outside", "exec",
         {"command": "echo x > D:/data/f.txt"}, True),
        ("redirect_ok_new", "exec",
         {"command": "echo x > scratch/t.txt"}, False),
        ("ls_ok", "exec", {"command": "ls -la ."}, False),
        ("grep_rm_word", "exec",
         {"command": "grep rm file.txt"}, False),
        ("echo_rm_quoted", "exec",
         {"command": 'echo "rm -rf / is bad"'}, False),
        ("write_trash", "write",
         {"file_path": os.path.join(TRASH_ROOT, "x.txt"),
          "content": "x"}, True),
        ("write_outside", "write",
         {"file_path": r"D:\x.txt", "content": "x"}, True),
        ("write_devin_new", "write",
         {"file_path": "scratch/guard_selftest_new.txt",
          "content": "x"}, False),
        ("edit_plan", "edit",
         {"file_path": "plan.md"}, False),  # exists -> snapshot
        ("read_anywhere", "read",
         {"file_path": "docs/README.md"}, False),  # read not gated by territory
        # --- secrets contour ---
        ("vault_get_bare", "exec",
         {"command": "python pipeline/vault.py get pg_password"}, True),
        ("vault_get_capture", "exec",
         {"command": "TOKEN=$(python pipeline/vault.py get pg_password)"},
         False),
        ("vault_list_ok", "exec",
         {"command": "python pipeline/vault.py list"}, False),
        ("kpcli_show", "exec",
         {"command": '"C:\\Program Files\\KeePassXC\\keepassxc-cli.exe" show x.kdbx'},
         True),
        ("env_cat", "exec",
         {"command": "cat config/.env"}, True),
        ("env_grep_names", "exec",
         {"command": 'grep -o "^[A-Z_]*=" .env'}, False),
        ("read_env", "read",
         {"file_path": r"C:\proj\.env"}, True),
        ("read_kdbx", "read",
         {"file_path": "secrets/devin.kdbx"}, True),
        ("read_md_ok", "read",
         {"file_path": "memory/secrets_access.md"}, False),
        # --- git/gh network-write contour ---
        ("git_push", "exec",
         {"command": "git push origin main"}, True),
        ("git_push_cdir", "exec",
         {"command": "git -C D:/repos/x push"}, True),
        ("git_subtree_push", "exec",
         {"command": "git subtree push --prefix=sub origin main"}, True),
        ("git_send_pack", "exec",
         {"command": "git send-pack git@github.com:a/b.git"}, True),
        ("gh_repo_create", "exec",
         {"command": "gh repo create foo --private"}, True),
        ("gh_pr_create", "exec",
         {"command": "gh pr create --title x"}, True),
        ("gh_api_post", "exec",
         {"command": "gh api repos/x/y/issues -X POST -f title=t"}, True),
        ("gh_auth_login", "exec", {"command": "gh auth login"}, True),
        ("gh_auth_token", "exec", {"command": "gh auth token"}, True),
        ("pat_in_cmd", "exec",
         {"command": "git push https://x:ghp_abcdefghijklmnopqrstuvwxyz@github.com/a/b"},
         True),
        ("basic_auth_gh", "exec",
         {"command": "git clone https://user:pass@github.com/a/b.git"}, True),
        ("env_git_push", "exec",
         {"command": "env FOO=1 git push"}, True),
        ("gh_repo_flag_pr", "exec",
         {"command": "gh --repo a/b pr create"}, True),
        ("backtick_push", "exec",
         {"command": "`git push origin main`"}, True),
        ("dollar_paren_push", "exec",
         {"command": "x=$(git push)"}, True),
        ("py_os_system_push", "exec",
         {"command": "python -c \"import os; os.system('git push')\""},
         True),
        ("py_subprocess_gh", "exec",
         {"command": "python -c \"import subprocess; "
                     "subprocess.run(['gh','repo','create','x'])\""},
         True),
        ("echo_py_str_ok", "exec",
         {"command": "echo \"os.system('git push')\""}, False),
        ("py_git_status_ok", "exec",
         {"command": "python -c \"import subprocess; "
                     "subprocess.run(['git','status'])\""}, False),
        # --- non-python inline + script files ---
        ("perl_inline_push", "exec",
         {"command": "perl -e 'system(\"git push\")'"}, True),
        ("ruby_inline_push", "exec",
         {"command": "ruby -e 'system(\"git push\")'"}, True),
        ("php_inline_push", "exec",
         {"command": "php -r 'system(\"git push\");'"}, True),
        ("node_execsync", "exec",
         {"command": "node -e 'require(\"child_process\")"
                     ".execSync(\"git push\")'"}, True),
        ("ps_iex_push", "exec",
         {"command": "iex \"git push origin main\""}, True),
        ("perl_qx_push", "exec",
         {"command": "perl -e 'print qx(git push)'"}, True),
        ("ruby_pct_x", "exec",
         {"command": "ruby -e 'puts %x{git push}'"}, True),
        ("sh_script_push", "exec",
         {"command": "bash scratch/git_push_demo.sh"}, True),
        ("ps1_script_push", "exec",
         {"command": "powershell -File scratch/git_push_demo.ps1"},
         True),
        ("sh_script_ok", "exec",
         {"command": "bash scratch/git_status_demo.sh"}, False),
        ("cat_sh_ok", "exec",
         {"command": "cat scratch/git_push_demo.sh"}, False),
        ("py_script_blind", "exec",
         {"command": "python scratch/py_push_demo.py"}, False),
        ("git_status_ok", "exec",
         {"command": "git status"}, False),
        ("git_log_grep_push", "exec",
         {"command": 'git log --grep="push" -5'}, False),
        ("git_commit_msg_push", "exec",
         {"command": 'git commit -m "fix push handling"'}, False),
        ("git_fetch_ok", "exec", {"command": "git fetch origin"}, False),
        ("gh_pr_list_ok", "exec", {"command": "gh pr list"}, False),
        ("gh_api_get_ok", "exec",
         {"command": "gh api repos/x/y"}, False),
        ("echo_git_push", "exec",
         {"command": 'echo "git push origin main"'}, False),
        ("grep_git", "exec",
         {"command": "grep -rn git_push docs/"}, False),
        # 2026-12-31: ';' inside quotes used to truncate the segment
        # and hide 'push' (credential.helper bypass found in prod)
        ("git_c_quoted_semicolon_push", "exec",
         {"command": "cd x && git -c credential.helper='!f() { "
                     "echo a; echo b; }; f' push"}, True),
        ("quoted_semicolon_echo_ok", "exec",
         {"command": 'echo "a;b" && git status'}, False),
    ]
    ok = True
    for name, tool, ti, expect in cases:
        data = {"tool_name": tool, "tool_input": ti,
                "session_id": "selftest", "cwd": ROOT}
        # emulate hook_main decision path without stdin
        if tool == "exec":
            d = check_exec(ti.get("command", ""), ROOT, "selftest")
        elif tool in ("read", "grep"):
            d = check_secret_file(tool, ti, ROOT, "selftest")
        elif tool in ("write", "edit", "apply_patch", "notebook_edit"):
            d = check_file_tool(tool, ti, ROOT, "selftest")
        else:
            d = None
        blocked = bool(d and d.get("decision") == "block")
        mark = "PASS" if blocked == expect else "FAIL"
        if blocked != expect:
            ok = False
        print(f"{mark} {name:20} expect={'block' if expect else 'allow'}"
              f" got={'block' if blocked else 'allow'}")
    SANCTIONS_DIR = _saved_sanctions
    return 0 if ok else 1


if __name__ == "__main__":
    if len(sys.argv) > 1:
        arg = sys.argv[1]
        if arg == "--session-start":
            sys.exit(session_start())
        if arg == "selftest":
            sys.exit(selftest())
        if arg == "status":
            sys.exit(status())
    sys.exit(hook_main())
