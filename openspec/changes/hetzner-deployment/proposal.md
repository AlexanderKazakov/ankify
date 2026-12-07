# Proposal

## Why

Claude and ChatGPT reach an MCP server only at a public HTTPS address. The decision is one rented Linux machine that runs all the time, and not AWS Lambda. The provider is Hetzner. The criteria were the price and full control from the command line.

This is change 3 of 5 on the way to the public server. The order is `async-http-server`, `oauth-sign-in`, `hetzner-deployment`, `usage-limits`, `chrome-extension-server-input`.

## What Changes

All points were decided on 2026-12-07.

- One Hetzner machine in Helsinki with 4 GB RAM and Ubuntu 24.04. Helsinki is cheaper than the locations in Germany. The exact plan is chosen from the live list of the Hetzner account at order time.
- Three containers run under Docker Compose: Caddy, the public server and Postgres. Every image is pinned by version and digest.
- Caddy gets the HTTPS certificate and routes by host name. The public server gets its own host name, `mcp.<domain>`. The host name `<domain>` is kept for a static website.
- A bash script with `hcloud` commands and a cloud-init file create the machine and its firewall. Both files are in the repository. Terraform and Ansible are not used.
- GitHub Actions builds the container image of the public server and pushes it to the GitHub container registry, `ghcr.io`. The image is public, because the repository is public. A public image costs nothing, and the machine pulls it without a login.
- A deployment is a GitHub Actions workflow that is started by hand.
- Secrets are in one file on the machine and never in the repository.
- No backup and no monitoring at the start.
- The result is tested with the Claude apps as a custom connector by URL, and with ChatGPT.

Not in this change: a website, a privacy policy, the submission of a ChatGPT plugin, and a listing in the Claude directory.

Prices on hetzner.com on 2026-12-07, per month and without VAT:

| Plan | RAM | Price | State on the price page |
|---|---|---|---|
| CPX22 | 4 GB | 16.99 EUR in Helsinki, 19.99 EUR in Nuremberg | The order button says that the plan is not available |
| CX23 | 4 GB | 5.99 EUR, the page shows one price for all locations | Marked as not available |
| CAX11 | 4 GB | 6.49 EUR, the page shows one price for all locations | Marked as not available |

## Capabilities

### New Capabilities

- `public-server-deployment`: where the public server runs, its address, how a new version reaches the machine, and where the secrets are.

### Modified Capabilities

None.

## Impact

- A new folder with the deployment files: the script, the cloud-init file, the Docker Compose file, the Caddy configuration and the Dockerfile of the public server.
- New GitHub Actions workflows: one builds and pushes the image, one deploys.
- The Azure Speech resource must be on the paid tier.
- The sign-in settings of the change `oauth-sign-in` need the final address of the public server.
- `AGENTS.md` and `README.md`: they describe the deployment.

Needed from the project owner:

- A Hetzner account. The project owner creates an API token and stores it in the `hcloud` tool. The token never appears in a chat.
- A domain.

## Open Questions

- Which domain name, which ending and which registrar? The research sends the name `ankify` to registrar websites, so it needs the permission of the project owner. The domain must be final before the submission of a ChatGPT plugin, because OpenAI does not allow a change of the server address later.
- Which exact Hetzner plan? The answer comes from the live list of the Hetzner account.
- How is the public server tested with ChatGPT? On 2026-12-04 the OpenAI documentation named a custom MCP server by URL only for the Business, Enterprise and Edu plans, and for the Pro plan with read-only tools.
- How does the deployment workflow reach the machine?
- Backup, when it is needed. The Hetzner backup option copies the whole disk every day and keeps seven copies. Hetzner does not guarantee data consistency for a running machine. So a nightly `pg_dump` file on the disk belongs to it. The backup is needed at the latest with the change `chrome-extension-server-input`.
- Monitoring, when it is needed. An outside service calls one address of the public server every few minutes and sends an email when no answer comes. The Hetzner Console shows only graphs of CPU, disk and network.
