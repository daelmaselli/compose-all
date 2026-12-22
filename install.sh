#!/bin/sh
# Install or upgrade compose-all after an interactive confirmation.
set -eu

api_url=https://api.github.com/repos/daelmaselli/compose-all/commits/main
home=${HOME:-}

fail() {
    echo "Error: $*" >&2
    exit 1
}

[ "$#" -eq 0 ] || fail "this installer takes no arguments"
case "$home" in
    /*) ;;
    *) fail "HOME must be an absolute path" ;;
esac
[ -d "$home" ] || fail "HOME is not an existing directory: $home"
for tool in python3 curl mktemp tar gzip install mkdir mv rm date uname id; do
    command -v "$tool" >/dev/null 2>&1 || fail "$tool is required"
done
python3 -c 'import sys; sys.exit(sys.version_info < (3, 8))' || fail "Python 3.8 or later is required"
case $(uname -s) in
    Linux|Darwin) ;;
    *) fail "only Linux and macOS are supported" ;;
esac

config_dir=$home/.docker-tools
config=$config_dir/compose-all.conf
[ ! -L "$config_dir" ] || fail "configuration directory is a symbolic link: $config_dir"
[ ! -L "$config" ] || fail "configuration is a symbolic link: $config"
if [ -e "$config" ] && [ ! -f "$config" ]; then
    fail "configuration is not a regular file: $config"
fi
if [ -f "$config" ]; then
    config_exists=yes
else
    config_exists=no
fi

# Recognize existing legacy and current installation locations before choosing a new one.
command_path=
for candidate in "$home/bin/compose-all" /usr/local/bin/compose-all "$home/.local/bin/compose-all"; do
    if [ -e "$candidate" ] || [ -L "$candidate" ]; then
        [ ! -L "$candidate" ] && [ -f "$candidate" ] || fail "invalid executable: $candidate"
        [ -z "$command_path" ] || fail "multiple installations found; resolve them manually"
        command_path=$candidate
    fi
done
if [ -z "$command_path" ]; then
    if [ "$(id -u)" -eq 0 ]; then
        command_path=/usr/local/bin/compose-all
    else
        command_path=$home/.local/bin/compose-all
    fi
    operation=install
else
    operation=upgrade
fi

# Refuse to create an untracked duplicate earlier in PATH.
existing_command=$(command -v compose-all || true)
if [ -n "$existing_command" ] && [ "$existing_command" != "$command_path" ]; then
    fail "another compose-all is present in PATH: $existing_command"
fi

command_dir=${command_path%/*}
for target in "$command_dir" "$config_dir"; do
    parent=$target
    while [ ! -d "$parent" ]; do
        [ ! -e "$parent" ] && [ ! -L "$parent" ] || fail "invalid directory: $parent"
        parent=${parent%/*}
        [ -n "$parent" ] || parent=/
    done
    [ -w "$parent" ] || fail "directory is not writable: $parent"
done

umask 077
work=$(mktemp -d "${TMPDIR:-/tmp}/compose-all-install.XXXXXXXX") || fail "cannot create temporary directory"
command_temp=
trap '[ -z "$command_temp" ] || rm -f "$command_temp"; rm -rf "$work"' 0
trap 'exit 1' HUP INT TERM
curl -fsSL "$api_url" -o "$work/commit.json" || fail "cannot retrieve the current main revision"
python3 - "$work/commit.json" "$work/metadata" <<'PY'
import datetime
import json
import pathlib
import re
import sys

try:
    data = json.loads(pathlib.Path(sys.argv[1]).read_text())
    revision = data["sha"]
    date = data["commit"]["committer"]["date"]
    if not isinstance(revision, str) or not re.fullmatch(r"[0-9a-f]{40}", revision):
        raise ValueError("invalid revision")
    timestamp = datetime.datetime.strptime(date, "%Y-%m-%dT%H:%M:%SZ")
    pathlib.Path(sys.argv[2]).write_text(revision + "\n" + timestamp.strftime("%Y-%m-%d_%H%M") + "\n")
except (OSError, ValueError, TypeError, KeyError) as error:
    raise SystemExit("Error: invalid revision metadata: " + str(error))
PY
revision=$(python3 -c 'import pathlib,sys; print(pathlib.Path(sys.argv[1]).read_text().splitlines()[0])' "$work/metadata")
version=$(python3 -c 'import pathlib,sys; print(pathlib.Path(sys.argv[1]).read_text().splitlines()[1])' "$work/metadata")
source_url=https://raw.githubusercontent.com/daelmaselli/compose-all/$revision
curl -fsSL "$source_url/compose-all" -o "$work/compose-all" || fail "command download failed"
python3 - "$work/compose-all" "$version" "$revision" <<'PY'
import pathlib
import re
import sys

path = pathlib.Path(sys.argv[1])
source = path.read_text()
for name, value in (("VERSION", sys.argv[2]), ("REVISION", sys.argv[3])):
    source, count = re.subn(r'^' + name + r' = "(?:development|unknown)"$', name + ' = "' + value + '"', source, flags=re.MULTILINE)
    if count != 1:
        raise SystemExit("Error: downloaded command is missing version metadata")
path.write_text(source)
PY
python3 -m py_compile "$work/compose-all" || fail "downloaded command is invalid"

if [ "$operation" = upgrade ] && [ "$config_exists" = yes ]; then
    if python3 - "$command_path" "$work/compose-all" <<'PY'
import pathlib
import re
import sys

def normalized(path):
    source = pathlib.Path(path).read_text()
    if not re.search(r'^REVISION = "[0-9a-f]{40}"$', source, re.MULTILINE):
        return None
    return re.sub(r'^(VERSION|REVISION) = "[^"]*"$', r'\1 = "metadata"', source, flags=re.MULTILINE)

old = normalized(sys.argv[1])
new = normalized(sys.argv[2])
sys.exit(0 if old is not None and old == new else 1)
PY
    then
        python3 - "$command_path" <<'PY'
import pathlib
import re
import sys

source = pathlib.Path(sys.argv[1]).read_text()
match = re.search(r'^VERSION = "([0-9]{4}-[0-9]{2}-[0-9]{2}_[0-9]{4})"$', source, re.MULTILINE)
print("compose-all is already up to date (installed version: " + (match.group(1) if match else "unknown") + ", UTC).")
PY
        exit 0
    fi
fi

printf 'compose-all %s\n' "$operation"
printf '  Command: %s\n' "$command_path"
if [ "$operation" = upgrade ]; then
    installed_version=$(python3 - "$command_path" <<'PY'
import pathlib
import re
import sys

try:
    match = re.search(r'^VERSION = "([0-9]{4}-[0-9]{2}-[0-9]{2}_[0-9]{4})"$', pathlib.Path(sys.argv[1]).read_text(), re.MULTILINE)
except (OSError, UnicodeError):
    match = None
print(match.group(1) if match else "unknown")
PY
    )
    printf '  Installed version: %s\n' "$installed_version"
fi
printf '  Available version (UTC): %s\n' "$version"
if [ "$config_exists" = yes ]; then
    printf '  Existing configuration: %s\n' "$config"
    printf '  The existing configuration will be checked before installation.\n'
else
    printf '  New configuration: %s (created from the sample)\n' "$config"
fi
if [ "$operation" = upgrade ]; then
    printf '  A backup will be created in %s.\n' "$home"
fi
printf '  Download source: %s\n' "$source_url"

if command -v docker >/dev/null 2>&1; then
    if docker compose version >/dev/null 2>&1; then
        compose_help=$(docker compose up --help 2>/dev/null || true)
        case "$compose_help" in
            *--wait*) ;;
            *) echo 'Notice: Docker Compose does not advertise up --wait; update requires it.' ;;
        esac
    else
        echo 'Notice: Docker Compose is unavailable; install it before using compose-all.'
    fi
    docker buildx version >/dev/null 2>&1 || echo 'Notice: Docker Buildx is unavailable; selective builds require it.'
    docker info >/dev/null 2>&1 || echo 'Notice: the Docker daemon is unavailable to this user.'
else
    echo 'Notice: Docker is unavailable; install it before using compose-all.'
fi
command -v tmux >/dev/null 2>&1 || echo 'Notice: tmux is unavailable; update will run sequentially and -p is unavailable.'

# A piped shell consumes standard input for the script; the answer must come from the terminal.
if ! ( : </dev/tty ) 2>/dev/null; then
    fail "an interactive terminal is required for confirmation"
fi
printf 'Proceed? [y/N] ' > /dev/tty
IFS= read -r answer < /dev/tty || fail "confirmation was not received"
case "$answer" in
    y|Y|yes|YES|Yes) ;;
    *) echo 'Cancelled; no changes made.'; exit 0 ;;
esac

# Validate the downloaded command before touching an existing installation.
python3 - "$work/compose-all" "$config" "$config_exists" <<'PY'
import pathlib
import re
import runpy
import sys

command = pathlib.Path(sys.argv[1])
source = command.read_text()
if not re.search(r"(?m)^CONFIG_FORMAT_VERSION = 2$", source):
    raise SystemExit("Error: downloaded command does not support INI configuration")
module = runpy.run_path(str(command), run_name="compose_all_validation")
if module.get("CONFIG_FORMAT_VERSION") != 2 or "read_config" not in module:
    raise SystemExit("Error: downloaded command has an unsupported interface")
config = pathlib.Path(sys.argv[2])
if sys.argv[3] == "yes":
    reader = module["read_config"]
    reader.__globals__["CONFIG"] = config
    try:
        reader()
    except (module["ComposeError"], OSError, ValueError) as error:
        raise SystemExit("Error: existing configuration was not changed and cannot be used: " + str(error))
PY

if [ "$config_exists" = no ]; then
    curl -fsSL "$source_url/compose-all.conf.sample" -o "$work/compose-all.conf" || fail "sample download failed"
    python3 - "$work/compose-all.conf" <<'PY'
import configparser
import pathlib
import sys

parser = configparser.ConfigParser(interpolation=None, strict=True)
try:
    parser.read_string(pathlib.Path(sys.argv[1]).read_text())
except (OSError, configparser.Error) as error:
    raise SystemExit("Error: invalid downloaded sample: " + str(error))
if not parser.has_section("compose-all") or not parser.has_option("compose-all", "services"):
    raise SystemExit("Error: downloaded sample is missing required settings")
PY
fi

if [ "$operation" = upgrade ]; then
    backup=$home/compose-all-backup-$(date +%Y%m%d-%H%M%S).tar.gz
    [ ! -e "$backup" ] && [ ! -L "$backup" ] || fail "backup already exists: $backup"
    set -- "${command_path#/}"
    if [ "$config_exists" = yes ]; then
        set -- "$@" "${config#/}"
    fi
    tar -czf "$backup" -C / "$@" || fail "backup failed"
    printf 'Backup created: %s\n' "$backup"
fi

mkdir -p "$command_dir" "$config_dir" || fail "cannot create installation directories"
command_temp=$(mktemp "$command_dir/.compose-all-install.XXXXXXXX") || fail "cannot stage command"
install -m 0755 "$work/compose-all" "$command_temp" || fail "cannot stage command"

if [ "$config_exists" = no ]; then
    # Exclusive creation avoids replacing a configuration created during the download.
    python3 - "$work/compose-all.conf" "$config" <<'PY'
import os
import pathlib
import sys

source = pathlib.Path(sys.argv[1]).read_bytes()
try:
    descriptor = os.open(sys.argv[2], os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
except FileExistsError:
    raise SystemExit("Error: configuration appeared during installation; it was not overwritten")
try:
    with os.fdopen(descriptor, "wb") as output:
        output.write(source)
except OSError:
    os.unlink(sys.argv[2])
    raise
PY
    echo "Created $config; edit it before using compose-all."
fi

if [ "$operation" = install ]; then
    # A new command must not replace a file created while downloads were running.
    python3 - "$command_temp" "$command_path" <<'PY'
import os
import sys

try:
    os.link(sys.argv[1], sys.argv[2])
except FileExistsError:
    raise SystemExit("Error: command appeared during installation; it was not overwritten")
PY
    rm "$command_temp"
else
    mv -f "$command_temp" "$command_path" || fail "cannot install command"
fi
command_temp=
printf 'Installation complete: %s\n' "$command_path"
case :${PATH:-}: in
    *:"$command_dir":*) ;;
    *) printf 'Notice: add %s to PATH to run compose-all by name.\n' "$command_dir" ;;
esac
if [ "$operation" = upgrade ]; then
    printf 'Restore backup with: tar -xzf "%s" -C /\n' "$backup"
fi
