#!/bin/sh
# Upgrade the legacy root installation; run only after reviewing this script.
set -eu

base=/root
config=$base/.docker-tools/compose-all.conf
bin=$base/bin
revision=86122bd20f5e86f1aab3fa706b383ee92ecebc01
url=https://raw.githubusercontent.com/daelmaselli/compose-all/$revision/compose-all

fail() {
    echo "Error: $*" >&2
    exit 1
}

[ "$(id -u)" -eq 0 ] || fail "run as root"
command -v python3 >/dev/null || fail "Python 3.11 or later is required"
python3 -c 'import sys; sys.exit(sys.version_info < (3, 11))' || fail "Python 3.11 or later is required"
command -v curl >/dev/null || fail "curl is required"
for file in "$config" "$bin/compose-all" "$bin/compose-all-check-build" "$bin/compose-all-check-state"; do
    [ -f "$file" ] && [ ! -L "$file" ] || fail "missing or symbolic-link file: $file"
done

umask 077
work=$(mktemp -d "$base/.compose-all-upgrade.XXXXXXXX")
trap 'rm -rf "$work"' EXIT HUP INT TERM
curl -fsSL "$url" -o "$work/compose-all" || fail "download failed"
python3 -m py_compile "$work/compose-all" || fail "downloaded command is invalid"

# Parse literal Bash assignments without executing the configuration.
python3 - "$config" "$work/compose-all.conf" <<'PY'
import json
import pathlib
import re
import shlex
import sys
import tomllib


def fail(message):
    """Stop before changing the installation on unsupported input."""
    raise SystemExit(f"Error: {message}")


def array(lines, name, values):
    """Append a readable TOML string array."""
    lines.append(f"{name} = [")
    lines.extend(f"  {json.dumps(value, ensure_ascii=True)}," for value in values)
    lines.append("]")


def check_comments(text):
    """Reject unquoted hashes that shlex would mistake for comments."""
    quote = None
    comment = False
    previous = "\n"
    for char in text:
        if comment:
            if char == "\n":
                comment = False
        elif quote:
            if char == quote:
                quote = None
        elif char in "'\"":
            quote = char
        elif char == "#":
            if not (previous.isspace() or previous == "("):
                fail("unquoted # inside a word is not supported")
            comment = True
        previous = char


source = pathlib.Path(sys.argv[1]).read_text()
if any("\\" in line for line in source.splitlines() if not line.lstrip().startswith("#")):
    fail("backslashes in configuration are not supported")
check_comments(source)
lexer = shlex.shlex(source, posix=True, punctuation_chars="()")
lexer.whitespace_split = True
lexer.commenters = "#"
try:
    tokens = list(lexer)
except ValueError as error:
    fail(f"invalid Bash configuration: {error}")

values = {}
index = 0
while index < len(tokens):
    token = tokens[index]
    index += 1
    match = re.fullmatch(r"([A-Za-z_][A-Za-z0-9_]*)=(.*)", token, re.DOTALL)
    if not match:
        fail(f"unsupported Bash syntax near {token!r}")
    name, value = match.groups()
    if name in values:
        fail(f"duplicate assignment: {name}")
    if not value and index < len(tokens) and tokens[index] == "(":
        index += 1
        value = []
        while index < len(tokens) and tokens[index] != ")":
            value.append(tokens[index])
            index += 1
        if index == len(tokens):
            fail(f"unterminated array: {name}")
        index += 1
    values[name] = value

allowed = {
    "COMPOSE_BASE_DIR", "SERVIZI", "COMPOSE_UPDATE_WATCH_SECONDS",
    "COMPOSE_UPDATE_MIN_FREE_GIB", "COMPOSE_UPDATE_MIN_FREE_PERCENT",
    "COMPOSE_UPDATE_CONTAINERD_ROOT", "COMPOSE_UPDATE_EXTRA_SPACE_PATHS",
    "COMPOSE_UPDATE_STATE_DIR",
}
for name, value in values.items():
    if name not in allowed and not re.fullmatch(r"SERVIZI_[A-Za-z0-9_]+", name):
        fail(f"unsupported setting: {name}")
    parts = value if isinstance(value, list) else [value]
    if any(any(char in part for char in "$`\\\n\r;&|<>*?[]{}~") for part in parts):
        fail(f"expansions or escape sequences are not supported: {name}")

base = values.get("COMPOSE_BASE_DIR")
services = values.get("SERVIZI")
if not isinstance(base, str) or not base.startswith("/"):
    fail("COMPOSE_BASE_DIR must be a literal absolute path")
if not isinstance(services, list) or not services:
    fail("SERVIZI must be a non-empty array")
lines = [f"compose_base_dir = {json.dumps(base, ensure_ascii=True)}"]
array(lines, "services", services)
lists = [(name[8:].lower(), value) for name, value in values.items() if name.startswith("SERVIZI_")]
if len({name for name, _ in lists}) != len(lists):
    fail("list names differ only by letter case")
if lists:
    lines.extend(["", "[lists]"])
    for name, value in lists:
        if not isinstance(value, list):
            fail(f"SERVIZI_{name.upper()} must be an array")
        array(lines, name, value)

updates = {
    "COMPOSE_UPDATE_WATCH_SECONDS": "watch_seconds",
    "COMPOSE_UPDATE_MIN_FREE_GIB": "min_free_gib",
    "COMPOSE_UPDATE_MIN_FREE_PERCENT": "min_free_percent",
    "COMPOSE_UPDATE_CONTAINERD_ROOT": "containerd_root",
    "COMPOSE_UPDATE_EXTRA_SPACE_PATHS": "extra_space_paths",
    "COMPOSE_UPDATE_STATE_DIR": "state_dir",
}
lines.extend(["", "[update]"])
for old, new in updates.items():
    if old not in values:
        continue
    value = values[old]
    if old == "COMPOSE_UPDATE_EXTRA_SPACE_PATHS":
        if not isinstance(value, list):
            fail(f"{old} must be an array")
        array(lines, new, value)
    elif old in ("COMPOSE_UPDATE_CONTAINERD_ROOT", "COMPOSE_UPDATE_STATE_DIR"):
        if not isinstance(value, str):
            fail(f"{old} must be a string")
        lines.append(f"{new} = {json.dumps(value, ensure_ascii=True)}")
    else:
        if not isinstance(value, str) or not re.fullmatch(r"[0-9]+", value):
            fail(f"{old} must be a non-negative integer")
        number = int(value)
        if (old == "COMPOSE_UPDATE_WATCH_SECONDS" and number == 0) or (old == "COMPOSE_UPDATE_MIN_FREE_PERCENT" and number > 100):
            fail(f"{old} is out of range")
        lines.append(f"{new} = {number}")

result = "\n".join(lines) + "\n"
tomllib.loads(result)
pathlib.Path(sys.argv[2]).write_text(result)
PY

backup=$base/compose-all-backup-$(date +%Y%m%d-%H%M%S).tar.gz
[ ! -e "$backup" ] || fail "backup already exists: $backup"
tar -czf "$backup" -C "$base" bin/compose-all bin/compose-all-check-build bin/compose-all-check-state .docker-tools/compose-all.conf || fail "backup failed"
echo "Backup created: $backup"
install -m 0755 "$work/compose-all" "$bin/compose-all"
install -m 0600 "$work/compose-all.conf" "$config"
rm "$bin/compose-all-check-build" "$bin/compose-all-check-state"
echo "Upgrade complete. Restore with: tar -xzf $backup -C $base"
