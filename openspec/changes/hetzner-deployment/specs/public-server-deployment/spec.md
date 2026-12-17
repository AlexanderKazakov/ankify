# Spec Delta

## Purpose

Describes where the public server runs, under which address the app users reach it, how a new version reaches the machine, and where the secrets are.

## ADDED Requirements

### Requirement: The public server has an HTTPS address
The public server SHALL be reachable at `https://mcp.<domain>` on port 443 with a certificate that browsers trust. A request over HTTP SHALL be sent to the HTTPS address. The certificate SHALL be renewed without manual work.

#### Scenario: Request over HTTP
- **WHEN** a browser opens `http://mcp.<domain>`
- **THEN** the machine sends it to `https://mcp.<domain>`

### Requirement: Only the web server and SSH are open to the internet
The machine SHALL accept connections from the internet only on the ports 22, 80 and 443. The database and the port of the public server itself SHALL NOT be reachable from the internet. SSH SHALL accept only keys and no passwords.

#### Scenario: Connection to the database
- **WHEN** another computer tries to connect to the Postgres port of the machine
- **THEN** the connection fails

### Requirement: The machine is created from files in the repository
A script and a configuration file in the repository SHALL create the machine, its firewall and its fixed IP address. The script SHALL show what it creates and ask before it orders something that costs money.

#### Scenario: The person does not confirm
- **WHEN** the person who runs the script does not confirm
- **THEN** the script creates nothing

### Requirement: Every image and package has a fixed version
All container images SHALL be fixed by version and digest. The Docker packages on the machine SHALL be fixed by version.

#### Scenario: A new version of an image is published
- **WHEN** a new version of the Postgres image is published under the same tag
- **THEN** the next deployment still runs the old image

### Requirement: A deployment is started by hand for one commit
A deployment SHALL start only when a person starts it. It SHALL run the image that was built from the chosen commit. An older commit SHALL bring back the older version of the program.

#### Scenario: Push to main
- **WHEN** a commit is pushed to `main`
- **THEN** a new image is built, and the machine continues to run the old version

#### Scenario: A commit without an image
- **WHEN** a deployment is started for a commit that has no image
- **THEN** the deployment stops with an error, and the machine continues to run the old version

### Requirement: A deployment reports a server that does not work
A deployment SHALL finish with success only when the new version answers and can use its database.

#### Scenario: The new version does not start
- **WHEN** the new version stops at start
- **THEN** the deployment finishes with an error

### Requirement: Data survives a deployment
The database, the deck files and the HTTPS certificate SHALL survive a deployment and a restart of the machine.

#### Scenario: A deployment
- **WHEN** a new version is deployed
- **THEN** the app users stay signed in and the deck links of the last 24 hours still work

### Requirement: Secrets stay out of the repository and of the image
All secrets SHALL be in one file on the machine that only the deployment account and the administrator can read. The repository, the image and the logs of GitHub Actions SHALL contain no secret.

#### Scenario: A person reads the public image
- **WHEN** a person downloads the public image
- **THEN** the image contains no key, no password and no email address
