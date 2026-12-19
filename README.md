# compose-all

A Python command-line tool for running Docker Compose commands across multiple stacks. Optional Bash aliases help with a single Compose project.

## Requirements

- Python 3.8 or later (standard library only), Docker Buildx with registry access for selective builds, and a local Docker daemon (Unix socket) for the disk-space check.
- Docker Engine and the Docker Compose plugin (`docker compose`), with access to the daemon and stacks. `update` requires a Compose version that supports `up --wait`.
- `tmux` and an interactive terminal for `-p`. Update uses tmux for parallel pull/build when available and falls back to sequential execution when it is missing.
- Write permission to install the script in `/usr/local/bin`.

## Installation

### Upgrade a legacy root installation

For an existing root installation in `/root/bin` or `/usr/local/bin`, review and run:

```sh
curl -fsSL https://raw.githubusercontent.com/daelmaselli/compose-all/main/upgrade-legacy.sh | sh
```

The script requires Python 3.8 or later, curl, tar and gzip. It downloads the current command from `main`, checks that it supports the expected INI format, and migrates `/root/.docker-tools/compose-all.conf`. Bash legacy configuration must contain only supported literal assignments and arrays; it is never executed. TOML conversion additionally needs an available Python 3.11 or later; the script searches versioned Python commands as well as `python3`. An existing INI configuration is validated and preserved. Unsupported or ambiguous input stops the migration before installation.

The download follows `main`, which can change; review the downloaded script and command and use a trusted source before running an upgrade. If both installation paths exist, resolve the ambiguity manually. Before changing the installation, the script backs up the executable, configuration and any legacy helpers in `/root/compose-all-backup-YYYYMMDD-HHMMSS.tar.gz`; it removes legacy helpers after installing the new command. Aliases, the sample configuration and state files are untouched. Restore from the printed backup path with:

```sh
tar -xzf /root/compose-all-backup-YYYYMMDD-HHMMSS.tar.gz -C /
```

### New installation

From a checkout of the desired version:

```bash
sudo install -m 0755 compose-all /usr/local/bin/
mkdir -p "$HOME/.docker-tools"
install -m 0644 compose-all.conf.sample "$HOME/.docker-tools/compose-all.conf.sample"
install -m 0644 aliases.bash "$HOME/.docker-tools/aliases.bash"
```

Place `.docker-tools` in the **home directory of the user running the script**. For example, when running with `sudo` and `HOME=/root`, the files must be in `/root/.docker-tools`. The `sudo` configuration can change `HOME`: check its value in the actual environment. The configuration path is also passed to parallel processes.

Create the configuration from the sample, then customize it:

```bash
cp -i "$HOME/.docker-tools/compose-all.conf.sample" "$HOME/.docker-tools/compose-all.conf"
```

Access to the Docker daemon may grant elevated privileges; protect the configuration file and its parent directory from unauthorized changes.

To enable the optional aliases in interactive Bash sessions, add this to `~/.bashrc` manually:

```bash
source "$HOME/.docker-tools/aliases.bash"
```

Then reopen the shell or reload the file. Installation does not modify `.bashrc`. The aliases operate on the Compose project in the current directory; `dk-shell` lets you choose a container when there is more than one. `dk-upgrade` pulls, builds and restarts the project and suggests a global cleanup without executing it.

## Configuration

Edit `~/.docker-tools/compose-all.conf`. It is INI: list entries occupy separate indented lines, in execution order. Comments start with `#` or `;` on their own line; interpolation is disabled, so `%` in paths is literal.

```ini
[compose-all]
compose_base_dir = ~/docker
services =
    database
    application

[lists]
reduced =
    database

[update]
parallel = true
watch_seconds = 10
min_free_gib = 5
min_free_percent = 10
```

`compose_base_dir` must resolve to an absolute path, and each stack directory must contain a Docker Compose configuration. The command no longer reads TOML or Bash configuration directly; use the upgrade script or convert it manually. TOML features or values that cannot be represented without loss are rejected during migration.

## Usage

```bash
compose-all ps
compose-all -r down
compose-all -p pull
compose-all -l REDUCED ps
compose-all -l REDUCED update -q
compose-all update --pull-only
compose-all update --force-build
compose-all update --sequential
compose-all update
```

Options `-r`, `-p` and `-l NAME` come before the Compose command. Commands other than `update`, together with their arguments, are passed to `docker compose` for each stack. Execution is sequential and stops at the first error; `-r` reverses the order. `-p` runs stacks in parallel in tmux panes: it does not guarantee order and is unsuitable for commands requiring interactive input. Retained logs are stored under `~/.docker-tools/compose-all-logs/` and can be removed manually. Run `compose-all --help` or `compose-all update --help` for command help.

At the end, an indicative list shows Compose projects with active containers whose directories do not match configured stacks. Stopped stacks do not appear; errors in this check do not change the result of the main command.

### Update

`update` checks configurations, available disk space and initial stack health, pulls images, verifies build provenance, selectively builds services whose base images changed, then starts only stacks requiring changes, in order. It observes started containers for at least `update.watch_seconds` seconds. Normal output marks the start and completion of each phase and groups pull, provenance and build details by stack. Every run ends with the same change report, grouped into stacks with container changes, other image changes and unchanged services. Service details are ordered as Pull, Build, Container image and Container. Compose checks use the stack directory as both their working directory and `PWD`, preserving symbolic paths.

Startup selection compares the container's platform-specific manifest with the current image for the selected platform. If the manifest, platform or platform-specific inspection cannot be verified, the stack is selected conservatively. On Docker installations that do not expose container manifest descriptors, this may cause repeated startup checks.

`update --pull-only` skips provenance checks and builds, but still selects and starts stacks if their images or configuration require it. `update --force-build` rebuilds all buildable services without checking base images; use it for Dockerfile or remote package changes when the base image is unchanged. Normal selective builds require Buildx and registry access. Missing or unverifiable provenance triggers a build and reports the reason; other verification failures interrupt the update. A multi-platform index digest can change even when the local platform image does not.

`-l NAME` selects the array at `[lists].name`. `update -q` suppresses phase output and prints only the final change report; it also runs pull/build sequentially and requires no interactive terminal. `update.parallel` controls the default for parallel pull/build and defaults to `true`. `update --sequential` forces one run to execute those phases in sequence. If parallel mode is requested but tmux or an interactive terminal is unavailable, update falls back to sequential execution with a notice. `-q` is update-specific and follows `update`.

The final report is printed after every run, including runs with no changes. It lists changed services in decision order: Pull, Build, Container image, Container. Detailed logs, including provenance decisions and command output, are retained under `~/.docker-tools/compose-all-logs/` when changes or errors occur. A successful run with no changes removes its temporary run directory. `-p` command logs also use the shared log directory and remain there until removed manually.

For selective builds, `build-<stack>.provenance-details` contains JSON lines with the local image ID, provenance material digests and qualifiers, registry reference, and the digests used in each comparison. Entries are written as checks progress, so a failed check can leave partial diagnostics. These logs can identify private image references; review them before sharing.

Free-space thresholds default to 5 GiB and 10% and can be changed with `update.min_free_gib` and `update.min_free_percent`; 0 disables the respective threshold. On OrbStack, the check runs `df` in a temporary, network-isolated container using an existing local image (busybox, alpine, bash, debian, ubuntu, nginx, httpd, redis, or python, in that order); it never pulls an image. If no image can run `df`, update stops. This measures container-visible space and does not verify separate host, VM or builder limits. Set `update.containerd_root` for a non-default containerd directory and `update.extra_space_paths` for additional filesystems. The update stores resolved configuration fingerprints in `$HOME/.docker-tools/compose-all-state`; override with `update.state_dir`.

**Warning:** after successful checks, update prunes stopped non-Compose containers, unused networks and images, and build cache across the entire node. This can affect resources outside the configured stacks and remove images useful for rollback. Stopped Compose containers are preserved. Observation detects only immediate problems. Leaving tmux before completion interrupts the sequence, but commands already started may continue. Update logs are retained for changes or errors, including in quiet mode; successful runs with no changes remove their run logs automatically.

## Versions and releases

The project uses [Semantic Versioning](https://semver.org/) and Conventional Commits as described in [CONTRIBUTING.md](CONTRIBUTING.md). Each stable release has a full tag, for example `v1.0.0`; `v1` is a moving tag pointing to the latest published release of the same major version. Full tags must not be moved. The initial version remains to be decided by the maintainers.

The project is distributed under the [MIT License](LICENSE).

To install a major version, select the `v1` tag in a checkout or retrieve `compose-all`, `compose-all.conf.sample`, and optional `aliases.bash` from that ref. A later installation may obtain a newer compatible release; use a full tag or commit for reproducibility. Verify file provenance and integrity before execution. The actual configuration file is not part of the distribution and must not be overwritten.

Release procedure for a maintainer, after review and verification:

1. Assess the included changes and choose the next SemVer version; prepare release notes.
2. On the approved commit, create the full tag, for example `git tag -a v1.0.0 -m 'v1.0.0'`, and publish it with `git push origin v1.0.0`.
3. Publish the release on the Git hosting service with the notes and the full tag. Only after success, update `v1` to the same commit (`git tag -f v1 v1.0.0`) and publish the moving tag with `git push --force origin refs/tags/v1`. Force is limited to the moving tag; coordinate maintainers to avoid concurrent updates.
4. Verify that the full tag, release, and moving tag point to the intended commit. Do not move an already published full tag; correct mistakes with a new release.
