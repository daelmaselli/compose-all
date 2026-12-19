#!/bin/sh
# Upgrade an existing root installation; run only after reviewing this script.
set -eu

base=/root
config=$base/.docker-tools/compose-all.conf
revision=main
url=https://raw.githubusercontent.com/daelmaselli/compose-all/$revision/compose-all

fail() {
    echo "Error: $*" >&2
    exit 1
}

[ "$(id -u)" -eq 0 ] || fail "run as root"
command -v python3 >/dev/null || fail "Python 3.8 or later is required"
python3 -c 'import sys; sys.exit(sys.version_info < (3, 8))' || fail "Python 3.8 or later is required"
command -v curl >/dev/null || fail "curl is required"
command -v gzip >/dev/null || fail "gzip is required"
[ -f "$config" ] && [ ! -L "$config" ] || fail "missing or symbolic-link configuration: $config"
if [ -f "$base/bin/compose-all" ] && [ -f /usr/local/bin/compose-all ]; then
    fail "multiple installations found; select the installation manually"
elif [ -f "$base/bin/compose-all" ] && [ ! -L "$base/bin/compose-all" ]; then
    command_path=$base/bin/compose-all
elif [ -f /usr/local/bin/compose-all ] && [ ! -L /usr/local/bin/compose-all ]; then
    command_path=/usr/local/bin/compose-all
else
    fail "no regular compose-all executable found"
fi

umask 077
work=$(mktemp -d "$base/.compose-all-upgrade.XXXXXXXX")
trap 'rm -rf "$work"' EXIT HUP INT TERM
curl -fsSL "$url" -o "$work/compose-all" || fail "download failed"
python3 -m py_compile "$work/compose-all" || fail "downloaded command is invalid"

# Parse the old configuration as data; never execute its contents.
python3 - "$config" "$work/compose-all.conf" "$work/compose-all" <<'PYCODE'
import json
import pathlib
import re
import runpy
import shlex
import shutil
import subprocess
import sys


def fail(message):
    """Stop before changing the installation on unsupported input."""
    raise SystemExit("Error: " + message)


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



def single(value, name):
    """Reject values that INI cannot preserve as a single line."""
    if not isinstance(value, str) or not value or value != value.strip():
        fail(name + " must be a non-empty string without surrounding whitespace")
    if len(value.splitlines()) != 1 or any(char in value for char in "\n\r\x00"):
        fail(name + " cannot contain line breaks or NUL")
    return value


def array(lines, name, values):
    """Append a multiline INI list without changing its entries."""
    if not isinstance(values, list):
        fail(name + " must be an array")
    lines.append(name + " =")
    for value in values:
        value = single(value, name)
        if value.startswith(("#", ";")):
            fail(name + " contains an entry that INI would treat as a comment")
        lines.append("    " + value)


def convert(data):
    """Convert known TOML values to INI without silently discarding data."""
    if not isinstance(data, dict) or set(data) - {"compose_base_dir", "services", "lists", "update"}:
        fail("unsupported top-level TOML settings")
    lines = ["[compose-all]", "compose_base_dir = " + single(data.get("compose_base_dir"), "compose_base_dir")]
    array(lines, "services", data.get("services"))
    lists = data.get("lists", {})
    if not isinstance(lists, dict):
        fail("lists must be a table")
    if lists:
        lines.extend(["", "[lists]"])
        names = set()
        for name, value in lists.items():
            if not re.fullmatch(r"[A-Za-z0-9_-]+", name) or name.lower() in names:
                fail("unsupported or ambiguous list name")
            names.add(name.lower())
            array(lines, name, value)
    options = data.get("update", {})
    allowed = {"parallel", "watch_seconds", "min_free_gib", "min_free_percent", "containerd_root", "extra_space_paths", "state_dir"}
    if not isinstance(options, dict) or set(options) - allowed:
        fail("unsupported update settings")
    if options:
        lines.extend(["", "[update]"])
        for name, value in options.items():
            if name == "extra_space_paths":
                array(lines, name, value)
            elif name == "parallel":
                if not isinstance(value, bool):
                    fail("update.parallel must be a boolean")
                lines.append(name + " = " + str(value).lower())
            elif name in ("watch_seconds", "min_free_gib", "min_free_percent"):
                if type(value) is not int or value < 0:
                    fail("update." + name + " must be a non-negative integer")
                lines.append(name + " = " + str(value))
            else:
                lines.append(name + " = " + single(value, "update." + name))
    return "\n".join(lines) + "\n"


def load_toml(path):
    """Use a separate Python 3.11+ only when TOML conversion requires it."""
    candidates = ["python3"] + ["python3." + str(n) for n in range(20, 10, -1)]
    for name in candidates:
        executable = shutil.which(name)
        if not executable:
            continue
        check = subprocess.run([executable, "-c", "import sys; sys.exit(sys.version_info < (3, 11))"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if check.returncode == 0:
            command = "import json,sys,tomllib; print(json.dumps(tomllib.loads(open(sys.argv[1], encoding='utf-8').read())))"
            result = subprocess.run([executable, "-c", command, str(path)], text=True, capture_output=True)
            if result.returncode:
                fail("cannot parse or represent TOML; review the configuration manually")
            return json.loads(result.stdout)
    fail("TOML conversion requires Python 3.11 or later; install it or convert the configuration manually")


source_path = pathlib.Path(sys.argv[1])
source = source_path.read_text()
meaningful = [line.strip() for line in source.splitlines() if line.strip() and not line.lstrip().startswith(("#", ";"))]
if "[compose-all]" in meaningful:
    result = source
elif re.search(r"(?m)^\s*(?:COMPOSE_BASE_DIR|SERVIZI(?:_[A-Za-z0-9_]+)?)\s*=", source):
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
    lists = [(name[8:].lower(), value) for name, value in values.items() if name.startswith("SERVIZI_")]
    if len({name for name, _ in lists}) != len(lists):
        fail("list names differ only by letter case")
    data = {"compose_base_dir": base, "services": services, "lists": dict(lists), "update": {}}
    updates = {
        "COMPOSE_UPDATE_WATCH_SECONDS": "watch_seconds",
        "COMPOSE_UPDATE_MIN_FREE_GIB": "min_free_gib",
        "COMPOSE_UPDATE_MIN_FREE_PERCENT": "min_free_percent",
        "COMPOSE_UPDATE_CONTAINERD_ROOT": "containerd_root",
        "COMPOSE_UPDATE_EXTRA_SPACE_PATHS": "extra_space_paths",
        "COMPOSE_UPDATE_STATE_DIR": "state_dir",
    }
    for old_name, new_name in updates.items():
        if old_name not in values:
            continue
        value = values[old_name]
        if new_name in ("watch_seconds", "min_free_gib", "min_free_percent"):
            if not isinstance(value, str) or not re.fullmatch(r"[0-9]+", value):
                fail(old_name + " must be a non-negative integer")
            value = int(value)
        data["update"][new_name] = value
    result = convert(data)
else:
    result = convert(load_toml(source_path))

output = pathlib.Path(sys.argv[2])
output.write_text(result)
# The downloaded command is the authority for the INI schema, before backup or install.
downloaded = pathlib.Path(sys.argv[3]).read_text()
if not re.search(r"(?m)^CONFIG_FORMAT_VERSION = 2$", downloaded):
    fail("downloaded command does not support the expected INI configuration")
module = runpy.run_path(sys.argv[3], run_name="compose_all_validation")
if module.get("CONFIG_FORMAT_VERSION") != 2 or "read_config" not in module:
    fail("downloaded command does not support the expected INI configuration")
reader = module["read_config"]
reader.__globals__["CONFIG"] = output
try:
    reader()
except (module["ComposeError"], OSError, ValueError) as error:
    fail("converted configuration is invalid: " + str(error))
PYCODE

backup=$base/compose-all-backup-$(date +%Y%m%d-%H%M%S).tar.gz
[ ! -e "$backup" ] || fail "backup already exists: $backup"
set -- "${command_path#/}" "${config#/}"
if [ "$command_path" = "$base/bin/compose-all" ]; then
    for helper in "$base/bin/compose-all-check-build" "$base/bin/compose-all-check-state"; do
        if [ -e "$helper" ] || [ -L "$helper" ]; then
            [ -f "$helper" ] && [ ! -L "$helper" ] || fail "invalid legacy helper: $helper"
            set -- "$@" "${helper#/}"
        fi
    done
fi
tar -czf "$backup" -C / "$@" || fail "backup failed"
echo "Backup created: $backup"
install -m 0755 "$work/compose-all" "$command_path"
install -m 0600 "$work/compose-all.conf" "$config"
if [ "$command_path" = "$base/bin/compose-all" ]; then
    for helper in "$base/bin/compose-all-check-build" "$base/bin/compose-all-check-state"; do
        [ ! -f "$helper" ] || rm "$helper"
    done
fi
echo "Upgrade complete. Restore with: tar -xzf $backup -C /"
