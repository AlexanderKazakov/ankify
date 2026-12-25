# Deployment of the public server

The public server runs on one Hetzner machine in Helsinki. Three containers run there:

- **Caddy** receives the HTTPS requests and gets the certificate by itself.
- **ankify** is the public server.
- **Postgres** is the database.

The first real setup has not happened yet. All files were tested only on a developer's computer.

| Folder or file | Purpose |
|---|---|
| `Dockerfile` | The image of the public server |
| `development/` | Postgres for development and for the tests |
| `production/` | The files that run on the machine in `/opt/ankify` |
| `hetzner/` | The script that creates the machine, and the setup of its first start |
| `../.github/workflows/build-image.yml` | Builds the image after a push to `main` |
| `../.github/workflows/deploy.yml` | Starts one version on the machine. Only a person starts it |

## Deploy a new version

1. Push to `main` and wait until the workflow `Build image` is finished. It starts only when a commit changes the program. Start it by hand for other commits:

   ```bash
   gh workflow run build-image.yml
   ```

2. Deploy the newest commit:

   ```bash
   gh workflow run deploy.yml -f commit=$(git rev-parse origin/main)
   ```

To go back to an older version, deploy its commit id. This works only when the files in `src/ankify/database/migrations/` between the two versions fit to the older version.

## First setup

Do these steps one time.

1. Create an API token in the Hetzner Console and store it in `hcloud`. The token is a secret. Do not paste it into a chat:

   ```bash
   hcloud context create ankify
   ```

2. Upload your own public SSH key. With this key you are the administrator of the machine:

   ```bash
   hcloud ssh-key create --name administrator --public-key-from-file ~/.ssh/id_ed25519.pub
   ```

3. Create the SSH key for GitHub Actions. It has no password, because a workflow uses it:

   ```bash
   ssh-keygen -t ed25519 -N "" -C github-actions -f ~/.ssh/ankify_deploy
   ```

4. Look at the server types that Helsinki (`hel1`) offers now. The image is built for x86 processors, so choose a type with 4 GB RAM and x86:

   ```bash
   hcloud server-type list
   ```

5. Create the machine. The script shows the price and asks before it orders:

   ```bash
   deployment/hetzner/create-server.sh cx23 administrator ~/.ssh/ankify_deploy.pub
   ```

6. Create the DNS entry at the registrar of the domain: an `A` entry for `mcp.<domain>` with the IPv4 address from step 5.

7. Create the OAuth client in the Google Cloud console, type "Web application". Its redirect address is `https://mcp.<domain>/auth/callback`.

8. Wait until the first start of the machine is finished:

   ```bash
   ssh root@<address> cloud-init status --wait
   ```

9. Fill in the empty values in the secrets file. `production/secrets.env.example` explains them. The database password is already there:

   ```bash
   ssh -t root@<address> nano /opt/ankify/secrets.env
   ```

10. Give GitHub Actions the access to the machine:

    ```bash
    gh api --method PUT repos/{owner}/{repo}/environments/production
    ```

    ```bash
    gh secret set ANKIFY__DEPLOYMENT__SSH_PRIVATE_KEY --env production < ~/.ssh/ankify_deploy
    ```

    ```bash
    gh variable set ANKIFY__DEPLOYMENT__SSH_HOST --env production --body <address>
    ```

    ```bash
    ssh-keyscan -t ed25519 <address> | gh variable set ANKIFY__DEPLOYMENT__SSH_KNOWN_HOSTS --env production
    ```

11. Start the workflow `Build image` one time. Then make the package `ankify` public on its GitHub page, under "Package settings". The machine downloads it without a login.

12. Deploy as described above and open `https://mcp.<domain>/health`. The answer is `ok`.

13. Add `https://mcp.<domain>/mcp` as a custom connector in the Claude settings.

## Commands on the machine

The logs of the public server:

```bash
ssh root@<address> docker logs --tail 100 ankify-ankify-1
```

A change in `secrets.env` needs a new start of the containers. The file `version.env` holds the image that runs now:

```bash
ssh root@<address> "cd /opt/ankify && docker compose --env-file secrets.env --env-file version.env up --detach --wait"
```

## Test the production containers on your computer

The live tests do this by themselves. They build the image, start the containers with a stand-in for Google and run the journeys of an app user against `https://mcp.localhost:<port>`. `AGENTS.md` describes them:

```bash
uv run pytest live_tests --production-containers
```

To start the containers by hand, with the real Google sign-in:

1. Build the image with the command from `Dockerfile`.
2. Copy `production/` to the folder `tmp/local-deployment`, which Git ignores.
3. Copy `secrets.env.example` to `secrets.env` in that folder. Use the domain `localhost` and invented values.
4. Start the containers in that folder:

   ```bash
   ANKIFY__DEPLOYMENT__IMAGE=ankify-public-server docker compose --env-file secrets.env up --detach --wait
   ```

The address is `https://mcp.localhost`. Caddy signs the certificate for it itself, so browsers show a warning. Delete the containers and their data afterwards:

```bash
ANKIFY__DEPLOYMENT__IMAGE=ankify-public-server docker compose --env-file secrets.env down --volumes
```
