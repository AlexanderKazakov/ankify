# Design

## Context

See `proposal.md` for the decisions of 2026-12-07 and `specs/` for the behavior.

Terms:

- **Image**: a file with a program and everything that it needs to run. A **container** is a running image.
- **Digest**: the checksum of an image. A tag such as `18.7` can point to another image later. A digest cannot.
- **GitHub container registry** (`ghcr.io`): the place where GitHub stores images.
- **Docker Compose**: a program that starts several containers from one file.
- **Caddy**: a web server. It gets the HTTPS certificate by itself and passes the requests to the public server.
- **cloud-init**: a program on new machines. It reads one file at the first start and sets up the machine.
- **hcloud**: the command line tool of Hetzner.

## Goals / Non-Goals

**Goals:**

- All of it can be read and started from the command line.
- The same Docker Compose file runs on the developer's computer, so it can be tested without the machine.

**Non-Goals:**

- A deployment without interruption. The public server is away during a deployment. Decks that are being built get up to 60 seconds to finish. Connected MCP clients continue to work afterwards.
- Backup and monitoring.

## Decisions

### Files

- `deployment/Dockerfile`: the image of the public server.
- `deployment/production/`: the files that are copied to the machine: the Docker Compose file, the configuration of Caddy, the script that starts a version, and an example of the secrets file.
- `deployment/hetzner/`: the script that creates the machine, and the cloud-init file.
- `.github/workflows/build-image.yml` and `.github/workflows/deploy.yml`.

### Networks of the containers

Caddy and the public server share one network. The public server and Postgres share another one, which has no connection to the internet. Only Caddy opens ports on the machine.

### How the deployment reaches the machine

GitHub Actions connects over SSH with its own key. The account is `deploy` and not the administrator. The workflow copies `deployment/production/` to the machine and runs the script `start-version.sh` with the digest of the image.

The account `deploy` may use Docker. A person who can use Docker can take over the machine. So the SSH key of the workflow is as important as the administrator key. The workflow uses the GitHub environment `production`, so the key is not available to other workflows.

Alternative: the machine looks for new images by itself. Rejected, because a deployment must be started by hand.

### Versions

The workflow `build-image.yml` gives each image one tag, the id of the commit. There is no tag `latest`. The workflow `deploy.yml` looks up the digest of this tag and deploys the digest.

The workflows use only the program `docker` that GitHub installs on its machines, and the action `actions/checkout`, fixed by its commit id. The usual Docker actions download more programs under floating tags, so they are not used.

### Processor type

The image is built only for x86 processors. Two of the three plans in `proposal.md` use them. The plan CAX11 has an ARM processor. If it is chosen, `runs-on` in `build-image.yml` changes to `ubuntu-24.04-arm`.

### Secrets

The file `/opt/ankify/secrets.env` on the machine holds all secrets. cloud-init creates it with a random database password. The project owner adds the other values over SSH. Docker Compose reads the file and gives each container only the values that it needs.

### Fixed IP address

The IPv4 address is created separately from the machine. So a new machine can get the old address, and the DNS entry stays the same.

### Health check

The address `/health` answers with status 200 when the public server can use its database. Docker Compose asks it during a deployment. A later monitoring service can ask the same address.

## Risks / Trade-offs

- [No backup] → Decided on 2026-12-07. When the disk is lost, all app users sign in again and the usage counts start from zero.
- [Port 22 is open to the whole internet] → The machines of GitHub Actions have changing addresses. SSH accepts only keys.
- [A table change of a new version can make the older version fail] → Going back to an older commit works only when the table changes between the two commits are compatible.
- [The files are tested only on the developer's computer] → The cloud-init file and the script for `hcloud` are checked with simulated programs. The first real run can still show a problem.
