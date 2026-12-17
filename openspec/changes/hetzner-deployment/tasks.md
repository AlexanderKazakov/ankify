# Tasks

## 1. Image

- [x] 1.1 Add the address `/health`. Verify with tests for a working and a broken database.
- [x] 1.2 Write the Dockerfile. Verify that the image starts the public server, that it does not run as the administrator, and that it contains no `.env` file.
- [x] 1.3 Write the workflow that builds and pushes the image. Verify the build step on the developer's computer.

## 2. Containers on the machine

- [x] 2.1 Write the Docker Compose file, the configuration of Caddy and the start script. Verify on the developer's computer with the domain `localhost`: HTTPS works, HTTP is redirected, the sign-in metadata names the right address, and Postgres has no open port.
- [x] 2.2 Verify on the developer's computer that the data survives a new version, and that a version that does not start gives an error.
- [x] 2.3 Write the deployment workflow. Verify the shell parts with simulated programs.

## 3. Machine

- [x] 3.1 Write the script that creates the machine. Verify with a simulated `hcloud` that it asks first and that it creates the right firewall rules.
- [x] 3.2 Write the cloud-init file. Verify with `cloud-init schema`, and verify in an Ubuntu 24.04 container that the pinned Docker packages can be installed.
- [x] 3.3 Describe the deployment in `deployment/README.md`, `AGENTS.md` and `README.md`.

## 4. The real machine

These tasks need the Hetzner account and the domain of the project owner.

- [ ] 4.1 Choose the domain and create the Hetzner account.
- [ ] 4.2 Create the machine with the script. Verify that only the ports 22, 80 and 443 are open.
- [ ] 4.3 Make the image on `ghcr.io` public and run the first deployment. Verify `https://mcp.<domain>/health`.
- [ ] 4.4 Verify the sign-in and a deck with the Claude apps as a custom connector.
- [ ] 4.5 Verify the sign-in and a deck with ChatGPT.
