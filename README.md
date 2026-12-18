# compose-all

Bash tools for running Docker Compose commands across multiple stacks and for working with a single Compose project through optional aliases.

## Requirements

- Python 3, Docker Buildx with registry access for selective builds, and a local Docker daemon (Unix socket) for the disk-space check.
- Bash, Docker Engine and the Docker Compose plugin (`docker compose`), with access to the daemon and stacks. `update` requires a Compose version that supports `up --wait`.
- `tmux` and an interactive terminal for `-p` and interactive `update`; `-q update` runs sequentially without them.
- Common Unix utilities, including `awk`, `date`, `mktemp`, `sleep`, `tail`, and `tee`.
- Write permission to install the script in `/usr/local/bin`.

## Installation

From a checkout of the desired version:

```bash
sudo install -m 0755 compose-all compose-all-check-build compose-all-check-state /usr/local/bin/
mkdir -p "$HOME/.docker-tools"
install -m 0644 compose-all.conf.sample "$HOME/.docker-tools/compose-all.conf.sample"
install -m 0644 aliases.bash "$HOME/.docker-tools/aliases.bash"
```

Place `.docker-tools` in the **home directory of the user running the script**. For example, when running with `sudo` and `HOME=/root`, the files must be in `/root/.docker-tools`. The `sudo` configuration can change `HOME`: check its value in the actual environment. The configuration path is also passed to parallel processes.

Create the configuration only if it does not already exist, then customize it:

```bash
cp -i "$HOME/.docker-tools/compose-all.conf.sample" "$HOME/.docker-tools/compose-all.conf"
```

The configuration is Bash code executed with the script's privileges: protect the file and its parent directories from unauthorized changes, particularly when using `sudo`. Access to the Docker daemon may also grant elevated privileges.

To enable the optional aliases in interactive Bash sessions, add this to `~/.bashrc` manually:

```bash
source "$HOME/.docker-tools/aliases.bash"
```

Then reopen the shell or reload the file. Installation does not modify `.bashrc`. The aliases operate on the Compose project in the current directory; `dk-shell` lets you choose a container when there is more than one. `dk-upgrade` pulls, builds and restarts the project and suggests a global cleanup without executing it.

## Configuration

In `~/.docker-tools/compose-all.conf`, set a base directory and the stack subdirectories in order:

```bash
COMPOSE_BASE_DIR=/path/to/stacks
SERVIZI=(database application)
COMPOSE_UPDATE_WATCH_SECONDS=10
COMPOSE_UPDATE_MIN_FREE_GIB=5
COMPOSE_UPDATE_MIN_FREE_PERCENT=10
# SERVIZI_REDUCED=(database)
```

The sample uses `/root/docker` as an example: replace it if needed. Each stack must be accessible as `$COMPOSE_BASE_DIR/$servizio` and contain a configuration recognized by Docker Compose. Parallel processes also read the configuration file.

## Usage

```bash
compose-all ps
compose-all -r down
compose-all -p pull
compose-all -l REDUCED ps
compose-all -q update
compose-all update --pull-only
compose-all update --force-build
compose-all update
```

Commands other than `update`, together with their arguments, are passed to `docker compose` for each stack. Execution is sequential and stops at the first error; `-r` reverses the order. `-p` runs stacks in parallel in tmux panes: it does not guarantee order and is unsuitable for commands requiring interactive input. Logs remain in the indicated temporary directory and must be removed manually.

At the end, an indicative list shows Compose projects with active containers whose directories do not match configured stacks. Stopped stacks do not appear; errors in this check do not change the result of the main command.

### Update

`update` checks configurations, available disk space and initial stack health, pulls images, selectively builds services whose base images changed, then starts only stacks requiring changes, in order. It observes started containers and logs for at least `COMPOSE_UPDATE_WATCH_SECONDS` seconds. It stops on errors or unacceptable states; no automatic rollback is performed. Compose checks use the stack directory as both their working directory and `PWD`, preserving symbolic paths.

`update --pull-only` skips builds. `update --force-build` rebuilds all buildable services without checking base images; use it for Dockerfile or remote package changes when the base image is unchanged. Normal selective builds require Buildx and registry access. Missing or unverifiable provenance triggers a build; other verification failures interrupt the update. A multi-platform index digest can change even when the local platform image does not.

`-l NAME` selects the `SERVIZI_NAME` array; `-q` runs update sequentially without an interactive terminal and prints a summary only for changes or errors. Otherwise update requires tmux and a terminal. `-q` and `-p` cannot be combined. The summary describes relevant pull and build results, image IDs and container changes. An image ID change alone does not establish that the local platform's application code changed.

Initial stack check output is saved in `controllo-iniziale.log` in the update log directory. If this check fails, its error is also included in `riepilogo.txt`.

Free-space thresholds default to 5 GiB and 10% and can be changed with `COMPOSE_UPDATE_MIN_FREE_GIB` and `COMPOSE_UPDATE_MIN_FREE_PERCENT`; 0 disables the respective threshold. On OrbStack, the check runs `df` in a temporary, network-isolated container using an existing local image (busybox, alpine, bash, debian, ubuntu, nginx, httpd, redis, or python, in that order); it never pulls an image. If no image can run `df`, update stops. This measures container-visible space and does not verify separate host, VM or builder limits. Set `COMPOSE_UPDATE_CONTAINERD_ROOT` for a non-default containerd directory and `COMPOSE_UPDATE_EXTRA_SPACE_PATHS` for additional filesystems. The update stores resolved configuration fingerprints in `$HOME/.docker-tools/compose-all-state`; override with `COMPOSE_UPDATE_STATE_DIR`.

**Warning:** after successful checks, update prunes stopped non-Compose containers, unused networks and images, and build cache across the entire node. This can affect resources outside the configured stacks and remove images useful for rollback. Stopped Compose containers are preserved. Observation detects only immediate problems. Leaving tmux before completion interrupts the sequence, but commands already started may continue. Logs are retained for changes or errors in quiet mode; otherwise successful quiet runs remove temporary logs.

## Versions and releases

The project uses [Semantic Versioning](https://semver.org/) and Conventional Commits as described in [CONTRIBUTING.md](CONTRIBUTING.md). Each stable release has a full tag, for example `v1.0.0`; `v1` is a moving tag pointing to the latest published release of the same major version. Full tags must not be moved. The initial version remains to be decided by the maintainers.

The project is distributed under the [MIT License](LICENSE).

To install a major version, select the `v1` tag in a checkout or retrieve `compose-all`, `compose-all-check-build`, `compose-all-check-state`, `compose-all.conf.sample`, and `aliases.bash` from that ref. A later installation may obtain a newer compatible release; use a full tag or commit for reproducibility. Verify file provenance and integrity before execution. The actual configuration file is not part of the distribution and must not be overwritten.

Release procedure for a maintainer, after review and verification:

1. Assess the included changes and choose the next SemVer version; prepare release notes.
2. On the approved commit, create the full tag, for example `git tag -a v1.0.0 -m 'v1.0.0'`, and publish it with `git push origin v1.0.0`.
3. Publish the release on the Git hosting service with the notes and the full tag. Only after success, update `v1` to the same commit (`git tag -f v1 v1.0.0`) and publish the moving tag with `git push --force origin refs/tags/v1`. Force is limited to the moving tag; coordinate maintainers to avoid concurrent updates.
4. Verify that the full tag, release, and moving tag point to the intended commit. Do not move an already published full tag; correct mistakes with a new release.
