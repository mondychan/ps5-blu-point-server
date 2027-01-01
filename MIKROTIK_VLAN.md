# MikroTik VLAN review for bridge1

This is a design review for an RB5009UPr+S+ running RouterOS 7.26rc2 and an RB760iGS running 7.26beta1. It contains **no configuration script**. Both are prerelease builds. Verify behavior on the installed versions. See the [site diagram and unresolved inputs](NETWORK_ARCHITECTURE.md).

## Why this is a bridge-wide migration

Both bridge1 instances currently have `vlan-filtering=no` and no static bridge VLAN entries. Tagged frames may already cross the transparent bridges. The RB5009 terminates VLAN 8 on `vlan8-hospoda` over bridge1. The absence of static rows does not identify VLAN 8 consumers or prove a link is untagged only.

Enabling filtering changes forwarding across the entire bridge, including existing physical ports, virtual members, the CPU path and any VLANs already in transit. A switch-chip reset or brief link interruption is possible. Zero interruption cannot be guaranteed. If even a brief interruption is unacceptable, defer the change.

- **Ingress** — a PVID classifies untagged and priority-tagged traffic. It does not rewrite an ordinary tagged frame. With ingress filtering, a port must belong to the received VLAN. Plan 802.1Q (0x8100) consistently and verify any existing tag stacking or provider tags first.
- **Egress** — the bridge VLAN table selects permitted outputs and whether tags are retained. Use separate rows per VID for access membership. Do not group several VIDs into a row with untagged ports.
- **CPU** — the bridge interface itself represents local RouterOS access. Preserve native frames to bridge1 on both devices and tagged VLAN 8 to the RB5009 CPU. No VLAN 50 CPU membership or VLAN 50 L3 interface is proposed. Traffic switched in software can still use CPU resources.
- **Dynamic membership** — PVIDs can add dynamic untagged entries, including the bridge itself. RouterOS can also add tagged bridge membership for a VLAN interface. Check effective `current-tagged` and `current-untagged` after activation, including dynamic rows. Do not add duplicate rows merely to mirror a dynamic entry.

## Read-only inventory

Use each router's local terminal to inspect these menus individually. Keep the results and backups private. Record the physical peers, current DHCP leases, addresses, routes, RA sources, switch-chip rules, CPU utilisation and H flags. Check the existing IPv4 and IPv6 firewall policies separately. A bridge host table alone cannot establish the allowed VLAN list.

```text
/interface bridge print detail
/interface bridge port print detail
/interface bridge vlan print detail
/interface bridge host print detail
/interface ethernet switch print detail
/interface ethernet switch port print detail
/interface vlan print detail
/interface list member print detail
/ip address print detail
/ip dhcp-client print detail
/ip route print detail
/ipv6 settings print
/ipv6 nd print detail
/ipv6 nd prefix print detail
/ipv6 address print detail
/ipv6 route print detail
```

## Proposed membership

**M** means the existing untagged management network 192.168.82.0/24. Determine its internal VID from the verified native design and PVIDs. The subnet does not imply a VID. Default PVID 1 is only a possibility. M must be distinct from 8 and 50. Keep the existing IP on the bridge and native management frames untagged across the links.

**U** = untagged egress, **T** = tagged egress, **–** = excluded, **?** = unresolved, preserve actual use until verified. U* is the intended native membership subject to confirmation. These are target **effective** memberships. Other discovered VLANs need their own rows before enabling filtering.

### RB5009UPr+S+ — bridge1

| Port or interface | M | VID 8 | VID 50 | Proposed PVID and role |
| --- | --- | --- | --- | --- |
| bridge1 CPU | U | T | – | M, preserve 192.168.82.1 and vlan8-hospoda |
| ether2-hex-tv | U | ? | T | M, hybrid to TV switch |
| ether5-raspberry-pi5 | U | ? | T | M, hybrid to end0 |
| veth-docker | ? | ? | – | Preserve existing membership and classification, confirm peer |
| ether1, ether3, ether4, ether6, ether7, ether8 (hardware labels) | ? | ? | – | Confirm each actual name, bridge participation and PVID individually |
| sfp-sfpplus1 (hardware label) | ? | ? | – | Confirm current role and peer |
| All other renamed, virtual, bonded or dynamic members | ? | ? | – | Inventory each, preserve current services |

The last three rows are inventory placeholders. Do not add ports to the bridge based on hardware labels. Retain all existing members, including veth-docker. VLAN 8 requires its tagged CPU path plus all confirmed external members, tagged or untagged as actually provisioned. Preserve 192.168.8.0/24, its RA service and existing routing policy. Do not extend it to the TV or Pi by guesswork.

### RB760iGS — bridge1

| Port or interface | M | VID 8 | VID 50 | Proposed PVID and role |
| --- | --- | --- | --- | --- |
| bridge1 CPU | U | ? | – | M, management DHCP client and RA receiver |
| ether1_uplink_POE_in | U | ? | T | M, hybrid to ether2-hex-tv |
| ether2_PS5 | – | – | U | 50, console access only |
| ether3_appletv | U | – | – | M, Apple TV access |
| ether4_4kandroidbox | U | – | – | M, Android TV access |
| ether5_denon_AVR | U | – | – | M, AVR access |
| sfp1 | U* | ? | – | M proposed, verify all existing tagged services and peer |

The TV bridge CPU and uplink must share the native management classification. Keep the DHCP client on bridge1 and verify lease renewal through the untagged uplink. Preserve its RA acceptance and keep its ND advertisement server disabled. No new VLAN 8 consumer is proposed here. If discovery shows a conflict with a proposed access port, stop and revise the table.

Both hybrid links need untagged **and** tagged ingress (`admit-all` with ingress filtering and explicit membership). A tagged-only policy would cut off management. Where verified as access-only, admit only untagged and priority-tagged traffic, use the intended PVID and enforce ingress filtering. Ensure ether2_PS5 has no remaining management membership. Do not configure the RB5009 CPU as untagged-only because it must also receive VID 8.

## Hardware and performance

The RB5009 family uses the Marvell 88E6393X across ether1–ether8 and SFP+. The RB760iGS uses MT7621 for ether1–ether5. Its sfp1 is outside that listed switch group. RouterOS v7 supports bridge VLAN filtering with hardware offload on both chip families, subject to configuration. Expect different results for SFP traffic, virtual ports and CPU-bound paths. VLAN filtering support does not imply hardware routing or filtering by IP firewall.

Compare active H flags on eligible ports before and after each stage, not just configured hw values. Check CPU load and normal throughput while existing users and sfp1 are active. Check PoE continuity on the TV uplink. Do not combine a firmware update, power change or switch-chip reconfiguration with this migration.

## IPv6 and isolation

Keep RB5009 Router Advertisements on the existing management bridge and VLAN 8 only. Review wildcard ND entries and dynamically advertised prefixes. The RB760 accepts management RAs and does not originate them. VLAN 50 must not receive those multicasts. Do not bridge the Pi child back into end0 or relay advertisements, discovery or DHCP between segments.

IPv6-enabled endpoints normally form interface-scoped link-local addresses and use ICMPv6 Neighbor Discovery on the same link. Link-local communication requires the correct interface scope and working neighbor solicitation/advertisement and duplicate-address detection. It needs neither a routed prefix nor a default router. Disabling IPv6 also removes that capability. No IPv6 address allocation is proposed.

An RA with nonzero router lifetime can install a default route independently of DHCPv6. A zero lifetime still permits other RA information. DHCPv6 may supply addresses or other settings and does not normally provide a default router. No RA source, DHCPv6 server, relay or default route is planned for VLAN 50. Check *all* sources, including the Pi and other services. Do not indiscriminately block ICMPv6 to suppress RAs.

VLAN admission separates Ethernet broadcast and multicast domains. Routed traffic needs separate IPv4 and IPv6 forward controls and local services need input controls. Traffic between same-VLAN peers can bypass the router firewall entirely. Check for alternate paths through dual-connected systems and restrict management services, including MAC-based access, to trusted paths.

## Change and recovery checkpoints

1. Record exports and encrypted binary backups for each router separately and store them off-device. Confirm a tested independent local recovery path that survives a bridge failure. A second window over the same uplink is insufficient. Record the Pi network profiles and baseline service checks. Resolve every question mark before changing filtering.
2. Use a maintenance window with one operator. Enter Safe Mode with Ctrl+X and verify the SAFE prompt. Use small, reversible batches well below the 100-change history limit. Other sessions' changes can also be rolled back. Keep the console disconnected and the Pi VLAN inactive.
3. Rehearse the complete native and existing tagged memberships first. Convert the RB5009 alone, keeping the TV path native and VLAN 50 inactive. Confirm management from a second client, VLAN 8 connectivity and RA behavior, veth-docker, the Pi, TV devices, hardware flags and load. Release Safe Mode with Ctrl+X only after checks pass.
4. Repeat independently on the RB760, initially preserving existing management. Verify DHCP renewal, the uplink, RA reception, sfp1 and every household device. Do not enable VLAN 50 transport before both bridges enforce their membership tables.
5. In new Safe Mode batches, stage the two hybrid paths and move only ether2_PS5 to its final access role. Keep both endpoints inactive until memberships on both routers agree. Verify the effective VLAN rows and that VLAN 50 has no bridge CPU or unrelated members. Use test endpoints during a controlled maintenance window to verify permitted local connectivity, absence of management DHCP/RA and default routes, and isolation in both directions. Do not unplug the live Pi as a shortcut.
6. Only proceed to [the Pi review](DEPLOYMENT.md#home-assistant-os-on-the-pi) if previous checks pass. Recheck management access, IPv4 and IPv6 routes, service exposure, VLAN 8 and all household workloads before connecting the console.

**Rollback** — on failure while still in Safe Mode use Ctrl+D to abandon the batch. Unexpected session loss can take until timeout to undo changes. Verify recovery from the independent console. Ctrl+X again commits. After a committed stage, disconnect the console, deactivate only the new Pi child and withdraw VLAN 50 from both paths before reversing any filtering. Restore the recorded configuration in reverse order, including native PVIDs and original bridge membership. Never turn a bridge transparent while tagged console traffic is live. Use the matching device backup through local recovery if necessary, then repeat baseline checks.

## RouterOS references

- [Bridge VLAN table and CPU port](https://manual.mikrotik.com/docs/bridging-and-switching/user-guides/bridge-vlan-table/)
- [Bridging and hardware offload](https://manual.mikrotik.com/docs/bridging-and-switching/) and [switch chip mapping](https://manual.mikrotik.com/docs/bridging-and-switching/switch-chip-features/)
- [IPv6 Neighbor Discovery](https://manual.mikrotik.com/docs/getting-started/networking-fundamentals/ipv6-neighbor-discovery/)
- [Configuration management and Safe Mode](https://manual.mikrotik.com/docs/getting-started/configuration-management/)
