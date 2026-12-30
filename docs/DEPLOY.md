# Running NETRA on a server

The whole Docker stack runs on one virtual machine, with Caddy in front as the only public web address. The commands use an Azure VM as the example; any Linux server with Docker works the same way.

A machine that is big enough: 4 vCPU and 16 GB of memory, such as Azure's `Standard_D4as_v4` with Ubuntu 24.04. The speeds in [SLA.md](SLA.md) were measured on one.

In the commands below, replace `<server-ip>` with the server's address, `<your-ip>` with your own, and `<group>`, `<vm>` and `<nsg>` with the names of your Azure resource group, machine and network security group.

## What runs where, and what is exposed
```
phone / laptop ──HTTPS 443──► Caddy (web) ─┬─ /api/*  ─► api:8000 (prefix stripped)
                                           ├─ /ws     ─► api:8000 (WebSocket)
                                           └─ else    ─► the dashboard build (static files)
Power BI Desktop ──5432 (one address only)──► Postgres, as the read-only netra_bi user
```
- **Open to the internet:** 80 (redirects to HTTPS) and 443, both Caddy. Caddy gets the certificate from Let's Encrypt by itself. Without a domain of your own, `<server-ip with dashes>.sslip.io` is a free DNS name that leads to that address.
- **Open to one address, and only while Power BI needs it:** 5432, with `POSTGRES_BIND=0.0.0.0` in `.env` and a network rule for that address. 22 (SSH) is open only to the machine you deploy from.
- **Not reachable from outside:** the API, Redpanda and its console, ClickHouse, Postgres and the lab's gateway are bound to `127.0.0.1` (`docker-compose.yaml`). Juice Shop and the attackers sit on an internal Docker network with no outside access.
- Two layers: the network security group (NSG) blocks every port it doesn't list, and the compose file doesn't publish the internal ports in the first place. Docker's published ports skip the server's own firewall (ufw), so the NSG is the one that counts.
- One address for the dashboard and the API, so there are no cross-origin requests; `CORS_ORIGINS` is still set to that address only.

## The first time
On the server, with Docker and the Compose plugin installed and your user in the `docker` group:
```bash
git clone https://github.com/Anchxt11/netra.git && cd netra
cp .env.example .env    # set NETRA_HOST and CORS_ORIGINS, and fill every empty value with `openssl rand -hex 16`
make azure-up           # builds the images, starts the core stack, the lab and Caddy
make azure-ps           # every service "healthy" or "running"; topic-init "exited (0)"
```
The dashboard is then at `https://<your NETRA_HOST>`.

## Update
```bash
git pull && make azure-up
```
`make azure-up` rebuilds only what changed. Data (Postgres, ClickHouse, Redpanda, the certificate) lives in Docker volumes and survives.

## Everyday commands
| what | command |
|---|---|
| status | `make azure-ps` |
| logs | `make azure-logs`, or `docker compose logs -f api` |
| launch an attack on the lab | `make attack SCENARIO=brute_force` |
| background attacks off / on | `make auto-off` / `make auto-on` |
| Redpanda's console from your laptop | `ssh -L 8080:localhost:8080 <user>@<server-ip>`, then http://localhost:8080 |
| stop (keeps data) | `make azure-down` |

## Power BI access
Put `POSTGRES_BIND=0.0.0.0` in the server's `.env` and run `make azure-up`. Then allow the one address that runs Power BI:
```bash
az network nsg rule create -g <group> --nsg-name <nsg> -n postgres-powerbi --priority 1030 \
  --source-address-prefixes <your-ip>/32 --destination-port-ranges 5432 --protocol Tcp --access Allow
```
Then follow [POWER_BI.md](POWER_BI.md) with the server's address and the `BI_PASSWORD` from its `.env`. If your address changes, update the rule: `az network nsg rule update ... --source-address-prefixes <new-ip>/32`.

## Changing a password later
`ADMIN_PASSWORD`, `ANALYST_PASSWORD`, `JWT_SECRET` and `BI_PASSWORD` apply on the next `make azure-up` (a new `JWT_SECRET` also signs everyone out). `POSTGRES_PASSWORD` and `CLICKHOUSE_PASSWORD` are set only when their volume is first created, so change them inside the database too (`ALTER USER soc PASSWORD '...'` in Postgres) before updating `.env`.

## Cost
A cloud machine is billed while it is allocated, so **deallocate it when nobody uses it**. The disk and the public address still cost a little.
```bash
az vm deallocate -g <group> -n <vm>     # stop paying for the machine
az vm start -g <group> -n <vm>          # the stack comes back by itself
```
With a static public address, the name and the certificate survive this.
