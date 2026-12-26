# Wayline

A dark, self-hosted dashboard for routing Docker applications through independent WireGuard tunnels. Built for CasaOS and regular Linux Docker Engine. Version 0.7.3 fixes dropped DNS and web replies in apps with strict IPv4 reverse-path filtering. When Wayline creates or rebuilds an app’s VPN link, it switches effective strict filtering to loose filtering on `wltun0` alone. VPN Guard, host settings and other interfaces stay unchanged.

Docker image `ghcr.io/ashcooperuk/wayline:0.7.3` is also available as `ghcr.io/ashcooperuk/wayline:latest`. To upgrade, back up your data, pull the image and recreate your existing container with the same settings and data mount. Run only one instance per Docker host.

**Try the interface first.** Open `web/index.html` directly in a desktop browser. The file version uses simulated data in memory. The HTTPS dashboard talks to Docker. Never paste real keys into the demo.

## Allow local app communication

Choose **Network access** on a stack, or open an app’s details and select **Network access**. Turn on **Allow local app communication** to keep the suggested connections local. Expand **Choose local apps** to review each source and destination, adjust the checkboxes and save. Turn the switch off to suspend the exceptions while remembering your choices.

- Wayline suggests services in the same Compose project on a shared Docker bridge, plus matching local connections seen during sampling. It lists other reachable Docker services for manual selection. A dashboard group alone does not grant access. New destinations require approval.
- A bridge entry permits TCP and UDP to that one container at its private IPv4 address. Wayline resolves unambiguous Docker service names and simple aliases locally. A published port entry permits only that protocol and port on a detected private server address. Keep access limited to trusted apps.
- Rules are directional. For an app that calls another app, enable the link on the caller. No new listening ports are published. Ordinary internet traffic retains the selected VPN and Guard policy.
- With **Strict startup**, Wayline uses a private relay for selected services. It keeps Docker isolation and never adds a LAN or internet route. A port selection connects only to the mapped app port. For a shared network, use the service name after isolation changes its address. The relay follows the first 48 detected listening ports per protocol, excluding DNS port 53. The destination sees a local connection. Choose trusted services only, especially proxy apps or services that trust local clients. Links can pause while the VPN or Wayline is offline.
- Docker apps created with networking disabled can call selected published ports. They have no original bridge for service discovery. Host networking, shared network namespaces and unsupported services stay excluded. A direct app continues to follow Docker’s normal networking.
- Settings are stored in `/data/app-links.json`. Wayline refreshes addresses from Docker. Compose replacements must match the name, project, service, replica and image repository. Standalone apps without stable Compose metadata require reselection after replacement. Unavailable targets remain inactive.

## Network map and live connections

Open **Network** to see which apps have active connections. Select a VPN, app or location to narrow the list. Search for a city, address or port. Select a connection to locate its public peer, zoom and pan the map, or pause updates to inspect a busy list. Dragging an eligible app onto a VPN opens the route dialog for review. The route only changes when you confirm.

- Hover over a map line or a Traffic paths row to inspect the Docker apps, remote IPs, ports, protocols, connection counts and measured TCP speeds. Select an app in the popup to filter the map. Tap a line on a phone, or focus it with the keyboard and press Enter. Escape closes the popup.
- Lines show the assigned route and can include inbound peers. Arrows show measured traffic direction. Private and unmapped addresses remain in the list. Hover over a pin or route card for app totals.
- An optional server marker adds server-to-VPN and direct lines. To enable it, place the server's public IP alone in `/data/map-ip` inside the container. Update this private file when the address changes. Wayline checks it every five minutes and uses the local city database. An ISP location can be far from the server. Without this file, VPN exits and public peers still appear.
- The monitor samples established TCP and connected UDP sockets in eligible running containers while the page is open. Short connections may be missed. TCP counters and latency depend on what the kernel reports. The Last 5 min view holds up to 5,000 observations in the browser and clears when you leave Network.
- Peer addresses are located inside Wayline with [DB-IP City Lite](https://db-ip.com/db/download/ip-to-city-lite) by [DB-IP](https://db-ip.com/) ([CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)). The map uses simplified [Natural Earth](https://www.naturalearthdata.com/about/terms-of-use/) boundaries. To refresh the bundled database, update the pinned [dbip-city-lite mirror](https://www.npmjs.com/package/dbip-city-lite) version GEO_PACKAGE, the archive digest GEO_PACKAGE_SHA256 and the original uncompressed DB-IP digest GEO_SHA256 together.

### Hostnames on connection lines

Inspecting a line or path asks the authenticated controller for reverse DNS (PTR) names of recent public peers. The controller sends DNS queries through the active tunnel to its configured resolver for VPN apps, and uses the container resolver for direct apps. VPN queries never retry via direct DNS. The resolver sees the requested addresses. Wayline caches results briefly in memory. Missing records leave the IP and port visible.

For servers without PTR records, you can list expected destinations in the private data volume at `/data/peer-domains.json`. Restart Wayline after editing the list. For example, a container named `reader` could use the following entry.

```json
[{"app":"reader","port":443,"host":"files.example.org"}]
```

Wayline checks up to 64 configured entries. A **DNS match** means a configured hostname for that container and remote port resolved to the observed IP through the same route. Multiple names can share an address. Neither a DNS match nor a PTR record proves the exact domain requested. Wayline does not inspect traffic payloads.

## Notifications

Open the bell to see current application issues and mark them read. Stopped containers (exit 0 or 143) appear here as information. Docker cannot always distinguish an intentional stop from another SIGTERM. Unexpected exits and missing assignments also show on the dashboard. System and connectivity warnings remain visible.

Dismiss hides an issue without changing its route or Guard. Expand Dismissed to restore it. The single administrator's read and dismissal choices persist in /data/notifications.json across browsers and restarts. Wayline clears resolved incidents on the next successful scan. A recurrence after an observed recovery gets a new notification.

**Automatic restore** runs on every Docker scan. Wayline stores the enrolled container ID, image repository and Compose labels in /data/recovery.json. Keep the data volume. A replacement must use the same repository (tags and digest pins can change), compatible network mode and matching Compose project, service and replica labels. Standalone containers must keep their name. A unique Compose replica can also change its generated name. An app group or matching display name alone never authorises access. Treat control of Docker and its labels as trusted.

During an update Wayline pauses inbound access and keeps known settings for 24 hours. Once the old ID is gone and the replacement matches, it rebinds the primary VPN, backup, Guard, inbound rules and local ports with their original addresses, source limits and on/off choices. Strict startup is re-enrolled using the replacement’s networks. See Activity for recovery events. With a different repository or conflicting identity, automatic transfer pauses. Confirm the app before reconfiguring it.

Stopped containers stay listed. Missing VPN assignments expire after at least three successful scans and a fresh Docker lookup. Legacy missing assignments without a recorded identity retain the five-minute grace period. Forget application removes missing assignments sooner. Bandwidth history, profiles and Docker data stay intact.

## Live inbound diagnostics

Open **WireGuard → Ports → Live diagnostics**. Use **Port settings** to edit mappings. The live tab always shows the saved rules. Each row counts allowed IPv4 packets and bytes including IP headers in both directions after the gateway filter. The listener check looks for a matching socket at the Wayline address or a wildcard bind. A detected listener does not guarantee application health or provider forwarding.

Last connection records the sample when Wayline first sees an established TCP flow acknowledged by the client. A bare SYN does not count. UDP shows the most recent incoming datagram. Replies must belong to the same translated flow. A multihomed UDP application replying from another address can create a separate outbound flow. Check its bind address if no matching replies appear.

Times have scan-level precision, typically a few seconds. Receiving traffic covers the last 15 seconds. Counters start afresh when the active forwarding rules change or the controller restarts. All-ports discovery tracks up to 4096 entries per protocol and direction, expires inactive entries after 24 hours and displays up to 256 rows with recent traffic first. No packet contents or remote client addresses are logged. Metering uses nftables dynamic sets in the private gateway namespace. If unavailable, Wayline reports the failure and retries independently of traffic forwarding.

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

Only install one Wayline instance. The community listing in [Apps/Wayline](Apps/Wayline/docker-compose.yml) targets `ghcr.io/ashcooperuk/wayline:0.7.2`. The store publishes HTTPS port 8787 on all interfaces. Restrict it to a trusted LAN. It stores data at `/DATA/AppData/wayline`. The source installation uses a separate named volume. Avoid switching installations without migrating data. Check required capabilities and mounts on your host.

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

- Export a standard WireGuard client configuration from your provider. Use a dedicated key for this server. Drag the `.conf` onto the dashboard, click **Import config**, or paste the text. Name it and choose **Save & connect**. This adds a new profile. Use **WireGuard → Manage → Replace** to update an existing profile and keep its assignments.
- Use one interface and one default peer, an IPv4 address, an IPv4 or hostname endpoint with port, and `AllowedIPs = 0.0.0.0/0`. Additional peers with distinct IPv4 routes and public keys are supported. The full-tunnel peer determines connection status. IPv6 fields alongside IPv4 are ignored. Outbound IPv6 is blocked on routed apps. The first IPv4 DNS server is used, defaulting to `1.1.1.1` inside the tunnel. Use IP addresses for DNS. MTU defaults to 1380 and keepalive to 25 seconds. ListenPort is ignored. Recognized PostUp and PostDown policy rules for provider default routes are discarded. Wayline sets its own routes. Other scripts, custom route tables, split tunnels and proprietary extensions are unsupported.
- Wait for **Connected**, then enable **Use VPN** beside an app. To route several, tick their boxes and choose **Route via VPN**. Review the impact, then confirm. VPN Guard starts on for new selections. Wait for the row to show **Via VPN**. A profile alone changes no existing app.
- Multi-container Compose projects start collapsed. Click the stack name or chevron to see the individual service switches. The stack checkbox selects all eligible matching containers for a bulk action, including collapsed services. A partial check means only some are selected. Search and filters expand matching stacks. Summary rates, usage and connections count matching services with available statistics. Standalone containers keep their own rows.
- Click the app name for its latest transfer totals, rates, TCP and UDP counts, packets, errors and drops. Click a numeric column to sort. The graph shows the sum of interface rates for currently VPN-routed apps in this browser session. Counters include local traffic, exclude loopback and reset when interfaces are recreated. Connections count established TCP sessions plus open UDP sockets. Activity keeps the last 150 changes in memory.
- Toggle the shield to explicitly allow ordinary internet fallback. Pause with the power button. Guarded apps should become **Blocked**, while apps with Guard off become **Fallback**. Disable **Use VPN** to remove the route and its guard. An **Unverified** row needs attention. Check Activity and stop that app if privacy is critical.

## Profiles and selectable failover

Add up to 16 profiles. The first is the default for new routes and upgrades. Open a container’s details and choose **Choose VPN** or select multiple apps and use **Route via VPN**. All enabled tunnels stay connected, including unassigned backups. Use independent provider credentials that permit simultaneous connections.

Automatic failover is off until a different backup is chosen for an app. With failover enabled Guard is required. A setup error, a missing first handshake after 30 seconds or a handshake older than 190 seconds selects a connected backup. A fresh primary handshake restores the primary route. Both paths can interrupt existing connections. Manually pausing a primary blocks guarded traffic. A provider that still handshakes during an internet outage may not trigger failover.

## Application groups and home network access

Open **Overview → Applications → Network access** on a stack, or open an app and choose **Network access**. Check that the detected address belongs to your home network. Switch on a recognised service to share it with that network. Changes apply immediately. Already published Docker ports stay under their existing owner. Their presence does not confirm reachability or access permissions.

**Advanced** lets you choose a service and LAN address, remap a TCP or UDP port, restrict access to one device or several comma-separated private IPv4 networks, and check traffic. Changes there require **Save LAN access**. Public VPN ports use their own editor. If a device uses a public hostname, a local DNS override may be needed. Consider all services on that name before changing DNS. Wayline does not edit your router or DNS records.

Only share services that authenticate local callers. The proxy connects from the app's own bridge address, so services that trust local connections might grant extra permissions. Keep admin tools and internal mail relays private. Source restrictions apply to the IP that reaches the server. Avoid forwarding router ports to these listeners.

LAN rules require a private IPv4 address on a detected host interface, Docker's default network namespace and an independent, running app on an IPv4 bridge. VPN Guard and strict startup are independent. LAN listeners are local to Wayline, stop when it stops and resume after it starts. Counters reset when the listener restarts. Wayline reopens local rules for recognised replacements when the address and port remain available. Up to 16 ports per service and 48 overall are supported.

**Applications → Groups** shows how Wayline recognised each service. It uses Compose, Swarm and app labels, app folders and network relationships. Sharing a common bridge alone does not merge apps. Use this panel to join services, create a group, show a service separately or restore automatic grouping. Manual choices follow container names and only affect presentation and which members are offered in group controls. Grouping never automatically assigns a VPN or opens ports. Back up `groups.json` and `lan.json` alongside the rest of the data volume if present.

## Strict startup with local access

1. Select a running app, choose its VPN and enable Guard. Wait for **Via VPN** or **Blocked**.
2. Open the app details, switch on **Strict startup** and confirm. The app keeps its Docker ID, data and published LAN ports. Connections can briefly drop during the move.
3. Open the original LAN address and use **Verify IP & DNS** to check outbound access. Strict startup and two-way VPN access are independent settings.
4. Turn the switch off to restore the saved Docker networks. Guard stays enabled. Turn strict startup off before replacing or updating the app or removing Wayline.

On Docker Engine 28+ Wayline saves the original bridge endpoints, attaches a private [internal Docker network](https://docs.docker.com/reference/cli/docker/network/create/#network-internal-mode---internal) in isolated gateway mode and disconnects the ordinary bridges. The app starts without a Docker internet route even while Wayline is offline. When the VPN connects, Wayline supplies the tunnel route. Existing containers created with network mode none stay isolated and have no original published ports to restore.

For apps with fixed published TCP or UDP ports, an unprivileged relay uses the same Wayline image without the Docker socket, host mounts or Linux capabilities. It publishes the original IPv4 LAN ports, accepts private, loopback, link-local and shared-address clients, and connects only to the app on its isolated network. The app sees the relay address. Check app authentication and trusted-proxy settings. Upstream proxies and NAT can make a remote client appear local. Keep WAN forwards to administration pages disabled.

Use Allow local app communication to restore selected service names and connections. Automatic Docker discovery inside the isolated app, dynamic host ports, explicit IPv6 bindings, public host addresses and legacy Docker links are unavailable. It supports up to 256 TCP/UDP port mappings. Restoring dynamic bridge addresses can assign a different IP. Strict startup covers restarts of the enrolled container. An external tool that recreates it or adds another network can bypass its isolation. Wayline re-enrols recognised replacements after discovery. A new bridge container can send traffic before that scan. Use Docker network mode `none` from creation when that gap is unacceptable. Keep the Wayline data volume until the original networks are restored.

## Delete a VPN
Open **WireGuard → Manage → Delete VPN** on any tile. When deleting the default, choose another default if one remains. For apps using the deleted primary choose **Block internet until reassigned** (the default), **Reassign to another VPN**, or **Use direct internet** with the additional acknowledgement. This applies to the primary apps together. A deleted backup is cleared without changing the primary. Inbound assignments are never transferred to another VPN.

Blocked apps remain guarded after deleting the last VPN, including after a new import. Open **Overview → App details → Choose VPN** to explicitly assign a new primary. Use strict startup for protection before Wayline attaches. Choosing direct also restores managed Docker bridges. Containers created with no network stay isolated. Profiles are removed from active settings. Existing backup copies are unaffected.

## Share a public VPN address

On **Overview → Applications**, choose **Two-way VPN** on a stack row. The number beside it counts services with inbound rules. If the stack uses multiple primary VPNs, select one before editing. Each service needs a primary VPN and Guard. Use **Other services** to assign one. Containers sharing a network use the network owner's ports.

Turn on a service and choose a detected port or **Custom port**. Set the public VPN port, the listening port inside the container, and an optional source IPv4 address or network. Choose **Save mappings**. Switching a service off and saving removes its inbound rules and keeps its outbound route. Rules belonging to other stacks stay in place. Use **Inbound ports** for live diagnostics or to change exclusive all-ports mode.

Assign each app to the same primary VPN with Guard on. Open **WireGuard → Ports → Selected ports**. Add a mapping for each TCP or UDP service. For example, TCP 80 to app A on 8080 and TCP 443 to app B on 8443. The VPN port is the destination port that arrives over WireGuard after any provider-side translation. The app port is internal to the container, independent of the Docker host port. Listening port hints are a snapshot and can include sockets that are unreachable over the VPN.

Use a source IPv4 address or CIDR to restrict a mapping. Leaving it empty allows every source that reaches the VPN. Either protocol can use the same number once, but a duplicate protocol and port is rejected. Saving replaces that profile’s entire inbound rule set. Outbound only clears it, and all-ports mode grants one app exclusive use. Shared mappings require a provider or peer that delivers inbound IPv4 traffic. Wayline does not configure your provider or publish additional LAN ports. Rules require the selected primary and follow the container ID only after a verified replacement.

## Two-way VPN

Open **App details → Choose VPN**, pick a primary profile and enable **Two-way VPN**. Read the warning and choose **Allow all VPN ports**. The setting defaults to off. Only one app per profile can own all inbound ports. Other apps may continue using the same profile for outbound traffic.

This forwards incoming IPv4 TCP and UDP traffic addressed to that WireGuard interface to the same port on the selected container. The provider or remote WireGuard gateway must actually route inbound traffic to the tunnel. A public-looking exit IP alone does not establish reachability. A provider that forwards only selected ports will still limit inbound access. A service must listen on the container’s VPN interface or all addresses.

**This exposes every listening service to anyone who can reach the VPN address**, even when Docker does not publish its port. Restrict remote access at the peer or provider and secure each service. No router or provider settings are changed. To turn access off, disable the switch and save. Pausing the primary or switching to a failover tunnel suspends inbound routing. Replacing the profile, changing the assigned primary, disabling Guard or deleting the enrolled container removes the grant. An external reachability test from an authorised peer is recommended.


## Verification and usage

**App details → Verify IP & DNS** sends a fresh HTTPS request to api.ipify.org and an A query for whoami.akamai.net from the container’s network namespace, using its first IPv4 nameserver. The gateway checks for DNS traffic from that app on the assigned WireGuard interface to the configured upstream during the sample. Resolver pool exit IPs may differ. Inconclusive results need review. A sample cannot rule out application-specific DNS over HTTPS, proxies or other leaks.

**History** shows 24 hourly, 7 daily or 30 daily UTC buckets for one app or all apps. Counters are sampled about every 30 seconds and retained for 400 days in `/data/traffic.sqlite`. Tracking starts at the first baseline. History follows exact container names and includes direct, VPN and LAN traffic. Counter resets between samples and controller downtime can affect totals and timing.

The dashboard loads HTTPS icons from CasaOS Docker labels in your browser. Missing or unreachable icons use local artwork. Icon hosts can see the browser’s IP.

## VPN health

On WireGuard, each profile has Health, Apps, Ports and Manage controls. Apps shows primary and backup assignments. Choose an app and review the route before saving. Moving a two-way app to another VPN clears its old inbound access.

Click a tile for live health details. The three-dot menu lets you rename or recolour a profile, change its position, reconnect it, replace its configuration or delete a profile. Drag the grip to reorder on desktop. Reordering tiles leaves the default unchanged. Click the app count to filter by primary assignment. Rates follow the VPN currently carrying each app, including failover.

Every enabled tunnel checks TLS via a device-bound IPv4 socket about every 20 seconds. It tries Cloudflare (1.1.1.1, cloudflare-dns.com) then Google (8.8.8.8, dns.google) on port 443 if needed. These services see the VPN exit address. Latency is the TCP connect time for a verified TLS destination. This tests reachability to those services only. It does not test the provider DNS or every website. If both destinations are filtered, disable internet monitoring in that tile’s menu to use handshake checks alone.

A missed check shows Degraded. Three consecutive misses trigger recovery even if WireGuard still has a handshake. Wayline retries with increasing delays capped at five minutes. Two passing checks confirm internet recovery before failback. Pausing disables automatic recovery. A guarded app without a usable backup stays blocked while reconnecting. Apps with Guard disabled can use direct internet during outages. The 24h figure is the percentage of passing checks observed, excluding pauses and periods when Wayline was stopped. Samples persist in /data/health.sqlite. The country flags use flag-icons 7.9.0 (MIT, see web/flags/LICENSE).

## Reading the dashboard

Overview shows each saved tunnel, including paused profiles. Use the power button on its tile to pause or connect that tunnel. The VPN traffic chart groups app transfer rates by the active tunnel. Match each line to the colour on its tile. Downloads use solid lines and uploads use dashed lines. Select a VPN in the legend to isolate it or choose **All VPNs** to compare them. Header totals always include all VPNs.

**WireGuard IP** is the IPv4 address assigned by the profile. **Public VPN IP** is the IPv4 address a website sees when the Wayline gateway connects through the tunnel. The city and country are approximate and can differ between databases. Hover over the location to see the last check time.

After a handshake, Wayline checks [ipwho.is](https://ipwho.is/) over HTTPS. If that fails, it tries [ipify](https://www.ipify.org/) for the address alone. When a verified exit lacks a country code, Wayline also checks the bundled database for the city and flag. If a check fails entirely on the same connected endpoint, Wayline can show a clearly labelled last known result for up to 15 minutes. These services see the VPN exit IP. DNS and HTTPS sockets for these checks are bound to WireGuard, using the profile's DNS resolver. No profile, key or application list is sent. Wayline clears the result on a profile change, peer endpoint change, pause or loss of connected status. It checks again every five minutes while connected and retries missing or incomplete results after 90 seconds. Lookup failures do not change routing or VPN Guard.

## What protection covers

Wayline polls Docker every three seconds plus scan time. It checks the saved identity before restoring rules to a replacement. New names appear automatically and keep their Docker networking until selected. Every routed app needs its own unprivileged Docker bridge or isolated network namespace. Host, shared, privileged, network-admin and unsupported network modes are shown as unavailable. Containers sharing a selected namespace can be affected together. Treat all containers and administrators as trusted.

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
