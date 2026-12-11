# <img src="app/static/uptime-mesh.svg" alt="" width="28" height="28"> Uptime Mesh

![Version](https://img.shields.io/github/v/tag/pieterjvt/uptime-mesh?sort=semver)

Self-hosted uptime monitoring across multiple nodes with automatic status page failover.

Currently in development as part of a PWS (school research project).

## Features

- HTTP/HTTPS (status code and optional keyword), TCP port, ICMP ping and push monitors.
- Distributed measurements, stored in SQLite on each node.
- Shared configuration, grouped status page, incident history and password-protected dashboard.
- Email and webhook notifications for outages, partial outages and recovery.
- Automatic majority-based leader election and optional Cloudflare DNS failover.

## Getting started

Docker is recommended. Copy the example configuration, choose a dashboard password and start the container.

```sh
cp .env.example .env
# Edit .env before starting.
docker compose up -d
```

Open `http://localhost:8000` for the status page and `/dashboard` to manage monitors and notifications. The default monitor checks `https://example.com`. The data volume retains measurements and configuration when the container is recreated.

To run without Compose:

```sh
docker run -d --name uptime-mesh --restart unless-stopped \
  --env-file .env -p 8000:8000 -v uptime-mesh-data:/app/data \
  ghcr.io/pieterjvt/uptime-mesh:latest
```

## Configuration

> [!IMPORTANT]
> Environment variables take priority and lock the corresponding dashboard section.

Configure node-specific values through environment variables. Monitor and notification settings can also be edited in the dashboard. See [compose.yaml](./compose.yaml) for a list of all environment variables.

## Multiple nodes

Run one instance on each device. Give each a unique `NODE_ID`, configure `PEERS` to include all other nodes and use the same `CLUSTER_TOKEN` on every node. The peer URLs must reach individual nodes, not the shared status page hostname. Use private networking or HTTPS and keep the clocks synchronized.

Configure the same Cloudflare record on all nodes with a different `DNS_TARGET` for each one. The active node updates the record only while it holds a majority lease.

## Development

### Requirements

* Python 3.11+
* Linux `ping` command (use Docker on other platforms)

### Running locally

```sh
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -m app.main
```

> [!NOTE]
> Environment variables aren't loaded from the `.env` file and should be set for the shell.

### Building local image

```sh
docker build -t uptime-mesh:dev .
UPTIME_MESH_IMAGE=uptime-mesh:dev docker compose up -d
```

## License

[MIT](./LICENSE)