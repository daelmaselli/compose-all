# compose-all

A Python command-line tool for managing multiple Docker Compose stacks.

## ✨ Key feature: smart update for selected stacks

Run `compose-all update` to pull images, selectively build services, and start only stacks that need changes. Use `-l NAME` to update a custom list of stacks. It checks stack health, observes restarted containers, and reports what changed. The final cleanup affects unused Docker resources across the node; see the [update details](#update).

![Animated example of compose-all update and its change report](docs/update-demo.gif)

## 🐳 Standard Compose commands

Use `compose-all <command>` like `docker compose <command>` to run Compose commands across the configured stacks. For example, use `ps`, `up -d`, or `down` for all selected stacks.

Stack headings use color on supported terminals. Redirected output remains plain, and `NO_COLOR` disables colors.

![Animated examples of Compose commands across stacks](docs/compose-commands-demo.gif)

Both animations use simulated, abbreviated output and example stack names. Optional Bash aliases help with a single Compose project.

## Requirements

- Python 3.8 or later (standard library only), Docker Buildx with registry access for selective builds, and a local Docker daemon (Unix socket) for the disk-space check.
- Docker Engine and the Docker Compose plugin (`docker compose`), with access to the daemon and stacks. `update` requires a Compose version that supports `up --wait`.
- `tmux` and an interactive terminal for `-p`. Update uses tmux for parallel pull/build when available and falls back to sequential execution when it is missing.
- Write permission to the chosen installation directory: `/usr/local/bin` for a new root installation or `~/.local/bin` for a new non-root installation.

## Installation

Use the same installer for a new installation or an upgrade. It displays the selected paths, checks the available tools and asks for confirmation before modifying files:

```sh
curl -fsSL https://raw.githubusercontent.com/daelmaselli/compose-all/main/install.sh | sh
```

The installer checks the available command before requesting confirmation. If the installed command is unchanged and the configuration exists, it reports that it is already up to date without creating a backup or asking for confirmation. Otherwise, confirmation is read from the controlling terminal, including when the script is piped to `sh`. Without an interactive terminal, an installation or upgrade stops. To review it before execution and detect download errors separately:

```sh
curl -fsSL https://raw.githubusercontent.com/daelmaselli/compose-all/main/install.sh -o install.sh &&
sh install.sh
```

The installer supports Linux and macOS and requires Python 3.8 or later, curl, tar, gzip and standard shell utilities. It reports whether Docker, Compose with `up --wait`, Buildx, access to the Docker daemon and tmux are available; missing Docker tools are reported but do not prevent installation. The installed command still requires the tools described above for the operations that use them. The installer resolves `main` through the GitHub API and downloads files from that exact commit; review the source and verify its provenance before execution. GitHub API availability and rate limits apply.

The installer displays the installed and available versions as the commit's UTC date and time, for example `2026-12-19_1432`. Run `compose-all --version` to display the installed version offline. A manually installed checkout reports `development`; older installations without version metadata are shown as `unknown`. The installer compares command content, so different changes within the same minute are still detected, and unrelated changes on `main` do not require reinstalling the command.

For a new installation run as root, the command is installed in `/usr/local/bin`; a non-root installation uses `~/.local/bin`, which may need to be added to `PATH`. The configuration is created from the sample at `~/.docker-tools/compose-all.conf` only if it does not exist. Edit it to select at least one stack before using the command. The installer uses the `HOME` of the user running it; `sudo` may change that value.

For an existing installation, run the same installer again. It recognizes `~/bin/compose-all`, `/usr/local/bin/compose-all` and `~/.local/bin/compose-all`. If multiple installations are found it stops and asks for manual resolution. It validates an existing INI configuration but never rewrites it. Invalid or unsupported configurations stop the installation and remain untouched. Before replacing an existing command, it backs up that command and any existing configuration in `~/compose-all-backup-YYYYMMDD-HHMMSS.tar.gz`; the output gives the exact restore command. Existing aliases, sample files, state and logs are untouched. Installation and upgrade do not start containers or run `compose-all update`.

The historical `upgrade-legacy.sh` URL remains available for migrating supported literal Bash or TOML configurations from the former root installation. That legacy script has its original backup and conversion behavior; TOML conversion requires Python 3.11 or later. The new installer does not convert legacy configurations.

For a manual installation from a checkout, install `compose-all` in a directory on `PATH` and copy `compose-all.conf.sample` to `~/.docker-tools/compose-all.conf` only when no configuration exists. The optional `aliases.bash` can also be copied into `~/.docker-tools/`. To enable the aliases in interactive Bash sessions, add this line to `~/.bashrc`:

```bash
source "$HOME/.docker-tools/aliases.bash"
```

Then reopen the shell or reload the file. The installer does not modify `.bashrc`. The aliases operate on the Compose project in the current directory; `dk-shell` lets you choose a container when there is more than one. `dk-upgrade` pulls, builds and restarts the project and suggests a global cleanup without executing it. Protect the configuration and its parent directory from unauthorized changes: access to the Docker daemon can grant elevated privileges.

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

`compose_base_dir` must resolve to an absolute path, and each stack directory must contain a Docker Compose configuration. The command no longer reads TOML or Bash configuration directly; use the historical `upgrade-legacy.sh` or convert it manually. TOML features or values that cannot be represented without loss are rejected during migration.

Without a selector, commands use the default `services` list in order. Define additional lists under `[lists]` and select one with `-l NAME`: in the example, `-l REDUCED` runs only the `database` stack. List names are case-insensitive.

## Usage

```bash
compose-all ps
compose-all -r down
compose-all -p pull
compose-all -l REDUCED ps
compose-all -a ps
compose-all -l REDUCED update -q
compose-all update --pull-only
compose-all update --force-build
compose-all update --sequential
compose-all update
compose-all prune
```

Options `-r`, `-p` and `-l NAME` come before the Compose command. Commands other than `update` and `prune`, together with their arguments, are passed to `docker compose` for each stack. Execution is sequential and stops at the first error; `-r` reverses the order. `-p` runs stacks in parallel in tmux panes: it does not guarantee order and is unsuitable for commands requiring interactive input. Retained logs are stored under `~/.docker-tools/compose-all-logs/` and can be removed manually. Run `compose-all --help` or `compose-all update --help` for command help.

`-a` selects all Compose projects with existing containers, including stopped containers and projects outside `compose_base_dir`. It uses the project name and Compose files recorded on the containers, stops if project labels or files are unavailable or inconsistent or if different projects share a working directory, and processes projects alphabetically rather than in dependency order. `-a` and `-l` cannot be combined. After `down` removes a project's containers, that project can no longer be discovered by `-a`. `-a update` retains the usual initial health checks, so stopped services can still interrupt an update.

To update only the `REDUCED` list daily at 03:00, add this example to the crontab of the user who owns the configuration and has Docker access:

```cron
0 3 * * * /usr/local/bin/compose-all -l REDUCED update -q
```

Adjust the command path for the installation and ensure cron's `PATH` includes Docker and other required tools. `-q` prints the final report and runs without an interactive terminal. **The final cleanup is global even when a list selects only some stacks:** it can remove unused Docker resources belonging to other projects.

`compose-all prune` performs the same global Docker cleanup as `update`, without requiring stack configuration. It removes stopped non-Compose containers, unused networks and images, and build cache across the node, including resources outside configured stacks. Images useful for rollback may be removed.

At the end, an indicative list shows Compose projects with active containers whose directories do not match configured stacks. Stopped stacks do not appear; errors in this check do not change the result of the main command.

### Update

`update` checks configurations, available disk space and initial stack health, pulls images, verifies build provenance, selectively builds services whose base images changed, then starts only stacks requiring changes, in order. It observes started containers for at least `update.watch_seconds` seconds. Normal output marks the start and completion of each phase and groups pull, provenance and build details by stack. Phase markers and status messages use color on supported terminals; redirected output and logs remain plain text. Set `NO_COLOR` to disable these colors. Every run ends with the same change report, grouped into stacks with container changes, other image changes and unchanged services. Service details are ordered as Pull, Build, Container image and Container. Compose checks use the stack directory as both their working directory and `PWD`, preserving symbolic paths.

Startup selection compares the container's platform-specific manifest with the current image for the selected platform. If the manifest, platform or platform-specific inspection cannot be verified, the stack is selected conservatively. On Docker installations that do not expose container manifest descriptors, this may cause repeated startup checks.

`update --pull-only` skips provenance checks and builds, but still selects and starts stacks if their images or configuration require it. `update --force-build` rebuilds all buildable services without checking base images; use it for Dockerfile or remote package changes when the base image is unchanged. Normal selective builds require Buildx and registry access. Missing or unverifiable provenance triggers a build and reports the reason; other verification failures interrupt the update. A multi-platform index digest can change even when the local platform image does not.

`-l NAME` selects the array at `[lists].name`. `update -q` suppresses phase output and prints only the final change report; it also runs pull/build sequentially and requires no interactive terminal. `update.parallel` controls the default for parallel pull/build and defaults to `true`. `update --sequential` forces one run to execute those phases in sequence. If parallel mode is requested but tmux or an interactive terminal is unavailable, update falls back to sequential execution with a notice. `-q` is update-specific and follows `update`.

The final report is printed after every run, including runs with no changes. It lists changed services in decision order: Pull, Build, Container image, Container. Detailed logs, including provenance decisions and command output, are retained under `~/.docker-tools/compose-all-logs/` when changes or errors occur. A successful run with no changes removes its temporary run directory. `-p` command logs also use the shared log directory and remain there until removed manually.

For selective builds, `build-<stack>.provenance-details` contains JSON lines with the local image ID, provenance material digests and qualifiers, registry reference, and the digests used in each comparison. Entries are written as checks progress, so a failed check can leave partial diagnostics. These logs can identify private image references; review them before sharing.

`startup-<stack>.jsonl` records the image IDs captured before and after the pull, the checks actually performed to select or skip startup, and the reason for the decision. When a platform comparison is reached, it includes the selected platform, the container's manifest digest, and the ID returned by platform-specific image inspection. A null image ID means inspection did not return an ID. Checks can stop at the first reason for selection; later comparisons are not performed. These files follow the same retention rules and may contain private image references and error details.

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
