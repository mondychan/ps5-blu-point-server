# Network architecture for the RB5009, TV switch and Pi 5

**Decision for v0.2.0** — keep the manager on its private Compose bridge. Leave the interface selector empty. Its dashboard works without VLAN 50. The VLAN below is a proposal for isolation and a possible separate service. No physical changes or on-site tests have been performed.

## Evidence and topology

The equipment, cabling, addresses and RouterOS settings below come from the site inventory. The container behavior comes from [Compose](compose.yaml), [the diagnostics code](app/diagnostics.py) and [the mock](app/integration.py). The inventory does not establish that a manager is already running on the Pi.

```text
Management LAN 192.168.82.0/24                  U = existing untagged traffic
  Admin workstation                             T50 = proposed 802.1Q tag
     |                                        U50 = proposed untagged access
     +-- SSH over LAN --> verified Compose host (address TBD)
     |                    127.0.0.1:8787 --> manager on Docker bridge
     |
  RB5009UPr+S+  bridge1  192.168.82.1  RouterOS 7.26rc2
     |-- vlan8-hospoda  192.168.8.0/24  (physical path to confirm)
     |-- veth-docker and other existing members (preserve)
     |
     |-- ether2-hex-tv -------- U + T50 -------- ether1_uplink_POE_in
     |                                      RB760iGS  bridge1  7.26beta1
     |                                      |-- ether2_PS5 -------- U50 --> PS5
     |                                      |                       10.77.0.2/24
     |                                      |-- ether3_appletv ------- U
     |                                      |-- ether4_4kandroidbox -- U
     |                                      |-- ether5_denon_AVR ----- U
     |                                      +-- sfp1 ----------------- U*
     |
     +-- ether5-raspberry-pi5 -- U + T50 ------ Raspberry Pi 5 (single NIC)
                                                end0  192.168.82.120/24
                                                VLAN 50 child (proposed)
                                                10.77.0.1/24
```

The diagram overlays proposed VLAN 50 on the existing cables. Today both bridges have VLAN filtering disabled and no static bridge VLAN rows. The RB760iGS receives management IPv4 by DHCP on bridge1. The Pi runs Home Assistant OS 19.0 and Core 2026.12.4. The asterisk marks an existing SFP connection whose peer and additional tags need confirmation. The management path to a Compose host is a deployment option, not an additional known physical connection.

## Three separate functions

| Function | Required connectivity | Boundary |
| --- | --- | --- |
| Dashboard now | Admin access over the existing management LAN to an authenticated tunnel or restricted proxy on the actual application host | Only host loopback publishes TCP 8787. The web process listens inside the container. No direct LAN or VLAN 50 listener is required. |
| Separate service, if ever needed | An explicitly approved service that requires local Ethernet adjacency would need its own interface in the VLAN 50 broadcast domain, visible in its own network namespace | An IP route or a Pi VLAN profile alone does not provide that access inside Compose. No service, VLAN attachment or extra privilege is part of this release. |
| Household isolation | Enforced VLAN admission and egress at both bridges, plus host and routing policy | Only the PS5 access port and the two hybrid paths carry VLAN 50. Exclude unrelated clients, VLAN 8, router management and veth-docker. |

For the full membership plan see [the two port tables](MIKROTIK_VLAN.md#proposed-membership). Use the existing native management domain on both hybrid links. VLAN 50 is tagged on the RB5009 TV and Pi links and on the RB760 uplink. Only ether2_PS5 assigns untagged client traffic to VLAN 50. The Pi strips the tag on its new child. The proposed 10.77.0.0/24 is local only. Neither router needs a VLAN 50 IP. **10.77.0.1 is an endpoint address**, with no gateway, DHCP, DNS, NAT, forwarding or Internet service implied.

### The Pi is a shared host

Adding an address on a second segment can expose Home Assistant, discovery protocols, wildcard listeners and published container ports there. A host may also accept traffic to another one of its own addresses or forward traffic between interfaces. Docker may enable forwarding. Router firewall rules cannot protect direct Pi-to-console traffic on the same link.

Before attaching the Pi, establish an enforceable policy for both IP families, including host input, forwarding, Docker-published services, discovery and multicast reflection. Permit only explicitly required traffic. Preserve management on end0. If HAOS cannot enforce that separation by supported means, leave the Pi off VLAN 50 and evaluate a dedicated endpoint. See [HAOS inspection and deployment](DEPLOYMENT.md#home-assistant-os-on-the-pi).

## Unresolved parameters and acceptance gates

| ID | Confirm locally before proceeding |
| --- | --- |
| A | Complete RB5009 bridge member list, actual names, peers, PVIDs, admitted frame types, ingress filtering, bridge EtherType, any switch rules, bonds, dynamic members and the role/tagging of veth-docker. Confirm both bridge CPU PVIDs, addresses, MAC stability and the native management classification on each link. |
| B | Every VLAN 8 tagged path and access endpoint, other transit VLANs, whether they traverse the TV uplink or Pi, and the peer and permitted traffic on sfp1. |
| C | RB760 management lease, DHCP server and renewal path, expected IPv6 routers and RA scope, existing DHCPv6, relays, multicast reflectors, forwarding and firewall policies on both routers and the Pi. |
| D | Availability of VID 50, 10.77.0.0/24 and both addresses across LANs, VPNs, containers and host routes. Confirm the console can use local-only addressing without a gateway and whether any separate service requires IPv6 link-local connectivity. |
| E | Effective hardware offload flags, switch rules, CPU headroom, throughput, PoE dependencies and independent recovery access for each device, plus an acceptable maintenance window. |
| F | Installed HA CLI, Supervisor and NetworkManager versions, parent profile UUID, routes, DNS, existing VLAN profiles, generated child name, persistence and ability to restrict host services and forwarding without affecting other workloads. |
| G | Actual supported manager host, IP, CPU architecture and image availability, local SSH forwarding or proxy endpoint, permitted administrators and recovery access. No Pi host SSH or Compose installation is assumed. |

## Safe implementation order

1. Establish a working dashboard path independently of the VLAN project. Record the baseline for management, VLAN 8, Pi workloads and TV devices. Resolve A–G and save recovery copies.
2. Keep VLAN 50 endpoints inactive. Preserve the original native and tagged paths on each device first. Follow the [RouterOS checkpoints](MIKROTIK_VLAN.md#change-and-recovery-checkpoints) one device at a time.
3. Prove isolation with disposable test endpoints before connecting the shared host. Do not send VLAN 50 over an unfiltered intermediate bridge.
4. Only after the shared-host policy is verified, consider a persistent HAOS child. Recheck management and routes, then the console. Roll back on any unexpected reachability or service loss.

If the only goal is to use the current dashboard, stop after establishing management access. No bridge conversion is needed.
