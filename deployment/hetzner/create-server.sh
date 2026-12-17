#!/usr/bin/env bash
# Creates the Hetzner machine of the public server: a fixed IPv4 address, a firewall
# and the machine itself. It costs money from the moment when it is created.
#
#   deployment/hetzner/create-server.sh <server type> <SSH key name> <deploy key file>
#
#   <server type>      for example cx23. `hcloud server-type list` shows all of them.
#   <SSH key name>     the administrator key, from `hcloud ssh-key list`
#   <deploy key file>  the public SSH key of GitHub Actions, for example deploy.pub
#
# It needs the program hcloud with a context, see `hcloud context create`.

set -euo pipefail

if [ $# -ne 3 ]; then
    sed -n '2,12p' "$0" >&2
    exit 1
fi
server_type="$1"
administrator_key="$2"
deploy_public_key="$(cat "$3")"

name=ankify
location=hel1 # Helsinki
image=ubuntu-24.04
everywhere=(--source-ips 0.0.0.0/0 --source-ips ::/0)

if [[ ! "$deploy_public_key" =~ ^ssh-ed25519\ [A-Za-z0-9+/=]+(\ [A-Za-z0-9@._-]+)?$ ]]; then
    echo "$3 is not a public SSH key of the type ed25519" >&2
    exit 1
fi

echo "This creates in the Hetzner project '$(hcloud context active)':"
echo "- the IPv4 address '$name' in $location"
echo "- the firewall '$name' with the open ports 22, 80 and 443"
echo "- the machine '$name' of the type $server_type in $location with $image"
echo
hcloud server-type describe "$server_type"
echo
read -r -p "It costs money every month. Type yes to create it: " answer
if [ "$answer" != yes ]; then
    echo "Nothing was created"
    exit 1
fi

# The address is separate from the machine. A new machine can get the same address.
hcloud primary-ip create --type ipv4 --name "$name" --location "$location" \
    --enable-protection delete

hcloud firewall create --name "$name"
for port in 22 80 443; do
    hcloud firewall add-rule "$name" --direction in --protocol tcp --port "$port" "${everywhere[@]}"
done
# HTTP/3 uses UDP.
hcloud firewall add-rule "$name" --direction in --protocol udp --port 443 "${everywhere[@]}"
hcloud firewall add-rule "$name" --direction in --protocol icmp "${everywhere[@]}"

cloud_init="$(dirname "$0")/cloud-init.yaml"
sed "s|DEPLOY_PUBLIC_KEY|$deploy_public_key|" "$cloud_init" |
    hcloud server create \
        --name "$name" \
        --type "$server_type" \
        --image "$image" \
        --location "$location" \
        --ssh-key "$administrator_key" \
        --firewall "$name" \
        --primary-ipv4 "$name" \
        --user-data-from-file - \
        --enable-protection delete,rebuild

echo
echo "The machine has the address $(hcloud primary-ip describe "$name" --output format='{{.IP}}')."
echo "The next steps are in deployment/README.md."
