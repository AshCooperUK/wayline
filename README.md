# Wayline

A dark, self-hosted dashboard for routing Docker applications through independent WireGuard tunnels. Built for CasaOS and regular Linux Docker Engine. Version 0.3.2 is a beta.

**Try the interface first.** Open `web/index.html` directly in a desktop browser. The file version uses simulated data in memory. The HTTPS dashboard talks to Docker. Never paste real keys into the demo.

## Community store

For CasaOS, open **App Store**, add this community source, then search for **Wayline** and choose **Install**.

```text
https://github.com/AshCooperUK/wayline/archive/refs/heads/main.zip
```

For ZimaOS v2 clients the [store metadata](https://raw.githubusercontent.com/AshCooperUK/wayline/main/dist/store.json) and [app index](https://raw.githubusercontent.com/AshCooperUK/wayline/main/dist/index.json) share this public base URL.

```text
https://raw.githubusercontent.com/AshCooperUK/wayline/main/dist
```

After installation, open Wayline from your dashboard and use the token printed by the following command.

```sh
docker exec wayline cat /data/admin-token
```

Only install one Wayline instance. The community listing in [Apps/Wayline](Apps/Wayline/docker-compose.yml) targets `ghcr.io/ashcooperuk/wayline:0.3.2`. The store publishes HTTPS port 8787 on all interfaces. Restrict it to a trusted LAN. It stores data at `/DATA/AppData/wayline`. The source installation uses a separate named volume. Avoid switching installations without migrating data. Check required capabilities and mounts on your host.

## Install on a CasaOS server

Use a Linux server with rootful Docker Engine, Docker Compose v2 or newer, kernel WireGuard, nftables, and Docker network namespaces in `/var/run/docker/netns`. The default Docker runtime on x86-64 Linux was tested. The image should also build natively on arm64, which has not been tested. Docker Desktop, rootless Docker, Swarm, and restricted LXC guests are outside the tested setup.

1. Unzip the package and copy the `wayline` directory to the server. Open a shell in that directory as a user who can run Docker.
2. Run the installer. Choose your server's private LAN address at the prompt, or use `127.0.0.1` for access from the server only. Docker downloads dependencies and builds locally.

```sh
sh install.sh
```

3. Open the HTTPS address printed by the installer. Compare the self-signed certificate's SHA-256 fingerprint with the one printed on the server before trusting it. Use the admin token to sign in. A session lasts up to 12 hours. Keep the token private.
4. In CasaOS you can add the HTTPS URL as a custom link with `web/wayline.svg` as your icon. The Compose install works independently of the CasaOS app store.

If the LAN IP changes or port 8787 is occupied, edit `WAYLINE_BIND` or `WAYLINE_PORT` in `.env` and rerun the installer. The server needs a stable IP. The Compose default without the installer is loopback.

### Optional CasaOS Custom Install

Choose this instead of the standard installation if you want CasaOS to manage the container. In the extracted directory, run `sh install.sh casaos`. It builds the image and writes `casaos-import.yaml` without starting the service. In CasaOS, choose Custom Install and import the generated Compose YAML. Keep the local image `wayline:local`, two capabilities, network sysctls, read-only mounts, `rslave` propagation, HTTPS port and data volume. Some CasaOS versions may try to pull the image or omit advanced settings. Use the standard installation in that case. Never run two controllers on one host. The generated YAML was validated with Docker Compose. The graphical CasaOS import flow has not been tested.

To retrieve the fingerprint and admin token from the server at any time, run

```sh
docker exec wayline openssl x509 -in /data/cert.pem -noout -fingerprint -sha256
docker exec wayline cat /data/admin-token
```

## Sign in with a password or recover access

On a new installation, the Docker admin token is the only sign-in credential. Sign in with that token and open **Settings → Set password**. Enter a password of 12 to 256 characters twice. This step is optional. The same sign-in field accepts either the password or the admin token.

If you forget the password, run this on the Docker server.

```sh
docker exec wayline cat /data/admin-token
```

Paste the token into the Wayline sign-in field. Open **Settings → Change password**. For ten minutes after signing in with the token, you can set a replacement without the old password. Otherwise, confirm with your current password or the token. **Remove password** switches back to token-only access. Changing or removing the password ends all other sessions. The current browser stays signed in.

The command reads the existing token. It does not reset the password, rotate the token or change routes. Anyone with the token can regain access, so keep it private. Only a salted scrypt password hash is saved in `/data/password.hash`. Passwords and tokens are never returned through the dashboard API. The password and token survive container upgrades with the same data volume.

## Your first tunnel

- Export a standard WireGuard client configuration from your provider. Use a dedicated key for this server. Drag the `.conf` onto the dashboard, click **Import config**, or paste the text. Name it and choose **Save & connect**. This adds a new profile. Use **WireGuard → Replace** to update an existing profile and keep its assignments.
- Use one interface and one default peer, an IPv4 address, an IPv4 or hostname endpoint with port, and `AllowedIPs = 0.0.0.0/0`. Additional peers with distinct IPv4 routes and public keys are supported. The full-tunnel peer determines connection status. IPv6 fields alongside IPv4 are ignored. Outbound IPv6 is blocked on routed apps. The first IPv4 DNS server is used, defaulting to `1.1.1.1` inside the tunnel. Use IP addresses for DNS. MTU defaults to 1380 and keepalive to 25 seconds. ListenPort is ignored. Recognized PostUp and PostDown policy rules for provider default routes are discarded. Wayline sets its own routes. Other scripts, custom route tables, split tunnels and proprietary extensions are unsupported.
- Wait for **Connected**, then enable **Use VPN** beside an app. To route several, tick their boxes and choose **Route via VPN**. Review the impact, then confirm. VPN Guard starts on for new selections. Wait for the row to show **Via VPN**. A profile alone changes no existing app.
- Multi-container Compose projects start collapsed. Click the stack name or chevron to see the individual service switches. The stack checkbox selects all eligible matching containers for a bulk action, including collapsed services. A partial check means only some are selected. Search and filters expand matching stacks. Summary rates, usage and connections count matching services with available statistics. Standalone containers keep their own rows.
- Click the app name for its latest transfer totals, rates, TCP and UDP counts, packets, errors and drops. Click a numeric column to sort. The graph shows the sum of interface rates for currently VPN-routed apps in this browser session. Counters include local traffic, exclude loopback and reset when interfaces are recreated. Connections count established TCP sessions plus open UDP sockets. Activity keeps the last 150 changes in memory.
- Toggle the shield to explicitly allow ordinary internet fallback. Pause with the power button. Guarded apps should become **Blocked**, while apps with Guard off become **Fallback**. Disable **Use VPN** to remove the route and its guard. An **Unverified** row needs attention. Check Activity and stop that app if privacy is critical.

## Profiles and selectable failover

Add up to 16 profiles. The first is the default for new routes and upgrades. Open a container’s details and choose **Choose VPN** or select multiple apps and use **Route via VPN**. All enabled tunnels stay connected, including unassigned backups. Use independent provider credentials that permit simultaneous connections.

Automatic failover is off until a different backup is chosen for an app. With failover enabled Guard is required. A setup error, a missing first handshake after 30 seconds or a handshake older than 190 seconds selects a connected backup. A fresh primary handshake restores the primary route. Both paths can interrupt existing connections. Manually pausing a primary blocks guarded traffic. A provider that still handshakes during an internet outage may not trigger failover.

## Strict startup with local access

1. Select a running app, choose its VPN and enable Guard. Wait for **Via VPN** or **Blocked**.
2. Open the app details, switch on **Strict startup** and confirm. The app keeps its Docker ID, data and published LAN ports. Connections can briefly drop during the move.
3. Open the original LAN address and use **Verify IP & DNS** to check outbound access. Strict startup and two-way VPN access are independent settings.
4. Turn the switch off to restore the saved Docker networks. Guard stays enabled. Turn strict startup off before replacing or updating the app or removing Wayline.

On Docker Engine 28+ Wayline saves the original bridge endpoints, attaches a private [internal Docker network](https://docs.docker.com/reference/cli/docker/network/create/#network-internal-mode---internal) in isolated gateway mode and disconnects the ordinary bridges. The app starts without a Docker internet route even while Wayline is offline. When the VPN connects, Wayline supplies the tunnel route. Existing containers created with network mode none stay isolated and have no original published ports to restore.

For apps with fixed published TCP or UDP ports, an unprivileged relay uses the same Wayline image without the Docker socket, host mounts or Linux capabilities. It publishes the original IPv4 LAN ports, accepts private, loopback, link-local and shared-address clients, and connects only to the app on its isolated network. The app sees the relay address. Check app authentication and trusted-proxy settings. Upstream proxies and NAT can make a remote client appear local. Keep WAN forwards to administration pages disabled.

This mode does not preserve Docker service discovery, direct network dependencies, dynamic host ports, explicit IPv6 bindings, public host addresses or legacy Docker links. It supports up to 256 TCP/UDP port mappings. Restoring dynamic bridge addresses can assign a different IP. Strict startup covers restarts of the enrolled container. An external tool that recreates it or adds another network can bypass its isolation. A replacement needs fresh enrolment. Keep the Wayline data volume until the original networks are restored.

## Two-way VPN

Open **App details → Choose VPN**, pick a primary profile and enable **Two-way VPN**. Read the warning and choose **Allow all VPN ports**. The setting defaults to off. Only one app per profile can own all inbound ports. Other apps may continue using the same profile for outbound traffic.

This forwards incoming IPv4 TCP and UDP traffic addressed to that WireGuard interface to the same port on the selected container. The provider or remote WireGuard gateway must actually route inbound traffic to the tunnel. A public-looking exit IP alone does not establish reachability. A provider that forwards only selected ports will still limit inbound access. A service must listen on the container’s VPN interface or all addresses.

**This exposes every listening service to anyone who can reach the VPN address**, even when Docker does not publish its port. Restrict remote access at the peer or provider and secure each service. No router or provider settings are changed. To turn access off, disable the switch and save. Pausing the primary or switching to a failover tunnel suspends inbound routing. Replacing the profile, changing the assigned primary, disabling Guard or deleting the enrolled container removes the grant. An external reachability test from an authorised peer is recommended.


## Verification and usage

**App details → Verify IP & DNS** sends a fresh HTTPS request to api.ipify.org and an A query for whoami.akamai.net from the container’s network namespace, using its first IPv4 nameserver. The gateway checks for DNS traffic from that app on the assigned WireGuard interface to the configured upstream during the sample. Resolver pool exit IPs may differ. Inconclusive results need review. A sample cannot rule out application-specific DNS over HTTPS, proxies or other leaks.

**History** shows 24 hourly, 7 daily or 30 daily UTC buckets for one app or all apps. Counters are sampled about every 30 seconds and retained for 400 days in `/data/traffic.sqlite`. Tracking starts at the first baseline. History follows exact container names and includes direct, VPN and LAN traffic. Counter resets between samples and controller downtime can affect totals and timing.

The dashboard loads HTTPS icons from CasaOS Docker labels in your browser. Missing or unreachable icons use local artwork. Icon hosts can see the browser’s IP.

## Reading the dashboard

Overview shows each saved tunnel, including paused profiles. Use the power button on its tile to pause or connect that tunnel. The VPN traffic chart groups app transfer rates by the active tunnel. Match each line to the colour on its tile. Downloads use solid lines and uploads use dashed lines. Select a VPN in the legend to isolate it or choose **All VPNs** to compare them. Header totals always include all VPNs.

**WireGuard IP** is the IPv4 address assigned by the profile. **Public VPN IP** is the IPv4 address a website sees when the Wayline gateway connects through the tunnel. The city and country are approximate and can differ between databases. Hover over the location to see the last check time.

After a handshake, Wayline checks [ipwho.is](https://ipwho.is/) over HTTPS. If that fails, it tries [ipify](https://www.ipify.org/) for the address alone. These services see the VPN exit IP. DNS and HTTPS sockets for these checks are bound to WireGuard, using the profile's DNS resolver. No profile, key or application list is sent. Wayline clears the result on a profile change, peer endpoint change, pause or loss of connected status. It checks again every five minutes while connected and retries missing or incomplete results after 90 seconds. Lookup failures do not change routing or VPN Guard.

## What protection covers

Wayline polls Docker every three seconds plus scan time. It remembers selections by exact container name so a replacement with the same name inherits the rule. New names appear automatically and keep their Docker networking until selected. Every routed app needs its own unprivileged Docker bridge or isolated network namespace. Host, shared, privileged, network-admin and unsupported network modes are shown as unavailable. Containers sharing a selected namespace can be affected together. Treat all containers and administrators as trusted.

While attached, nftables in the application namespace permits local loopback, replies to incoming traffic and new IPv4 egress only via the Wayline link. A dedicated virtual Ethernet pair carries the traffic to the gateway's own network namespace. The gateway forwards that traffic only over WireGuard. TCP handshakes on the app's VPN link advertise at most 1280 bytes of payload or the configured MTU minus 40, whichever is smaller. This prevents large HTTPS replies from stalling on the tunnel. Losing the tunnel or the gateway leaves the app-side guard in place. No host-wide routing rules are installed. DNS requests on port 53 are redirected through the selected resolver. Expect Docker service names and outbound LAN connections to stop working. Published web interfaces can still accept inbound connections. Direct IP connections already open before selection may break.

**Standard bridge applications have a startup window.** Docker can start the app before Wayline installs its rules. This applies at boot, on restart, on update and during initial enrollment. A new namespace can have direct internet until the next successful scan. An offline controller cannot protect a newly started app. Use strict mode for isolated startup. This software is unsuitable for hostile containers, raw packet traffic, local proxies or an absolute privacy guarantee. Test with a disposable app first. The public IP check measures the gateway. Test individual apps separately to verify their routing.

Guard off allows direct fallback after pause, setup failure or missing/stale handshakes (190 seconds). A dead controller cannot restore fallback. A keepalive probe goes to the configured resolver through WireGuard approximately every 25 seconds. Endpoint hostname resolution uses the gateway's ordinary network. The gateway reserves `198.18.0.0/15` for point-to-point links, routing tables 51876–51891, priority 11876, mark `0x574c`, app device `wltun0`, nft table `inet wl_guard` and loopback DNS port 53647. Avoid overlapping networks or conflicting VPN tools.

## Security and recovery

This service has powerful privileges. Docker socket access can confer control of the host even through a read-only bind mount. Wayline reads Docker inventory and container details. It reads the selected app’s /etc/resolv.conf when verifying DNS. Strict startup uses the Docker API to change network attachments, create and retire private networks and operate LAN relay containers. A compromised service could do more. `SYS_ADMIN` is needed to enter network namespaces and `NET_ADMIN` for links, routes and filtering. Keep the UI on a trusted management network. Do not expose it to the public internet. See [Docker daemon access](https://docs.docker.com/engine/security/protect-access/) and [Docker networking](https://docs.docker.com/engine/network/).

The named Docker volume contains the WireGuard configuration, admin token and TLS key as restricted plaintext files. Protect that volume and backups. Private keys are never returned by the dashboard API. The image does not run uploaded scripts. Logs omit configuration text. Replace `cert.pem` and `key.pem` under `/data` with your own matching certificate and key if desired, then restart. To rotate a token, replace `/data/admin-token` with a long random token and restart the container. Restarting the controller invalidates existing sessions.

- **No handshake** — check the peer, UDP access, endpoint, provider key registration and system clock. **Unverified** — check `docker logs --tail 60 wayline`, the network namespace bind and host WireGuard/nftables support. If new apps alone fail, check bind propagation. See [Docker bind propagation](https://docs.docker.com/engine/storage/bind-mounts/#configure-bind-propagation).
- **Upgrade** — keep `.env` and the named volume, replace the source files, then run `sh install.sh`. Check all selected routes after the upgrade.
- **Remove** — first turn off Strict startup for each enrolled app to restore its Docker networks and release its LAN ports. Then switch every selected bridge app to direct and wait for each row to confirm. Then run `docker compose down` in this folder. This keeps the data volume. Removing the gateway while apps are guarded can intentionally leave those apps offline.
- **Emergency recovery** — strict apps stay isolated across restarts. Restore Wayline with its original data volume, sign in with the admin token and switch off strict startup before changing their networks. For standard bridge apps, stopping Wayline and restarting an affected container recreates its network namespace and restores unguarded internet. This interrupts the app and can expose traffic. Do not flush the host firewall.

## Verify the build

Run these commands in the source folder. The smoke test needs Python 3 and Docker on Linux, uses temporary peer keys and a private test service, and removes its disposable containers and network on exit. It reads Docker inventory but only selects test containers.

```sh
docker build -t wayline:local .
docker run --rm -v "$PWD/tests:/app/tests:ro" wayline:local python -m unittest discover -s tests
python3 tests/smoke.py wayline:local
python3 tests/strict_bridge.py wayline:local
```

The smoke test covers simultaneous VPNs, strict startup with LAN access, incoming TCP and UDP, backup selection and recovery, DNS, a direct control, inbound service access, late discovery, counters, pause and fallback, resume, deselection, restart reconciliation, interface loss and gateway shutdown. It does not validate a commercial provider or an IPv6-enabled upstream.

Icons are bundled locally. See `LICENSE-lucide.txt`.
