# Manual MikroTik RouterOS v7 VLAN isolation

The manager needs no connection to the console network. Keep the Docker host and SSH access on the management side. The example creates an isolated console subnet with optional upstream switching. It assumes a router with an existing VLAN-aware bridge named br-lan and an unused port ether5. Replace example names and addresses after checking the actual configuration.

| Purpose | Example | Membership |
| --- | --- | --- |
| Management | VLAN 10, 192.168.10.0/24 | Existing admin clients and Docker host |
| Console | VLAN 50, 192.168.50.0/24 | Untagged ether5 |
| Router | 192.168.50.1 | Tagged CPU port br-lan |
| Optional trunk | ether2 | Tagged VLAN 50 to a managed switch only |

## Before changing anything

Use a local serial console or an independent management path. Save an export and a binary backup securely off the router. Enter Safe Mode with Ctrl-X in the terminal. Work in small batches and verify management access from a second session before committing. If access fails, disconnect the Safe Mode session to revert its changes.

```routeros
/export file=before-console
/system backup save name=before-console
/interface bridge print detail
/interface bridge port print detail
/interface bridge vlan print detail
/interface vlan print detail
/ip address print
/ip firewall filter print detail
/ipv6 firewall filter print detail
/interface list member print
```

Check that VLAN filtering is already enabled, VLAN 50 and the subnet are unused, ether5 has no existing bridge membership or service, and the management path has correct CPU and trunk membership. If VLAN filtering is disabled, stop here. Plan and test the complete bridge VLAN table for all existing ports and CPU access separately. Enabling filtering on an incomplete table can lock you out.

## Stage an isolated segment

Start with the physical console disconnected. Create the VLAN interface disabled. Add the access port disabled. For an existing bridge port, edit its existing row instead of adding a duplicate and reconcile old memberships first.

```routeros
/interface vlan add interface=br-lan name=console50 vlan-id=50 disabled=yes
/interface bridge port add bridge=br-lan interface=ether5 pvid=50 ingress-filtering=yes frame-types=admit-only-untagged-and-priority-tagged disabled=yes
/interface bridge vlan add bridge=br-lan vlan-ids=50 tagged=br-lan untagged=ether5
/ip address add address=192.168.50.1/24 interface=console50
/ip pool add name=console-pool ranges=192.168.50.100-192.168.50.150
/ip dhcp-server add name=console-dhcp interface=console50 address-pool=console-pool lease-time=8h disabled=yes
/ip dhcp-server network add address=192.168.50.0/24 gateway=192.168.50.1
```

For an optional managed switch, include ether2 alongside br-lan in the tagged list of the VLAN 50 row. Confirm ether2 already belongs to the bridge, accepts tagged frames, and the switch trunk and access VLAN match. Preserve all existing management VLAN entries. Never include a management access port in VLAN 50.

## Enforce isolation before connecting a client

The baseline permits DHCP to the router and blocks all routed traffic to and from the console segment, including the Internet. It provides no DNS service. Keep console50 out of trusted LAN and management interface lists. Restrict MAC WinBox, MAC Telnet, neighbor discovery and RoMON to trusted management interfaces. IP firewall rules alone do not control these layer-2 services.

The following commands assume populated IPv4 and IPv6 filter tables with rule 0 present. They insert at the top in reverse order. If a table is empty, omit place-before=0 on the first addition and verify subsequent order. Review raw rules, bridge offload, policy routing and existing FastTrack connections. Ensure hardware layer-3 forwarding cannot bypass these filters.

```routeros
/ip firewall filter add chain=forward out-interface=console50 action=drop place-before=0 comment="Block routed traffic to console"
/ip firewall filter add chain=forward in-interface=console50 action=drop place-before=0 comment="Block routed traffic from console"
/ip firewall filter add chain=input in-interface=console50 action=drop place-before=0 comment="Block console router access"
/ip firewall filter add chain=input in-interface=console50 protocol=udp src-port=68 dst-port=67 action=accept place-before=0 comment="Console DHCP only"
/ipv6 firewall filter add chain=forward out-interface=console50 action=drop place-before=0 comment="Block IPv6 to console"
/ipv6 firewall filter add chain=forward in-interface=console50 action=drop place-before=0 comment="Block IPv6 from console"
/ipv6 firewall filter add chain=input in-interface=console50 action=drop place-before=0 comment="Block console IPv6 router access"
```

If IPv6 is disabled system-wide, keep it disabled or install equivalent policy before enabling it. Check IPv6 neighbor discovery advertisements and DHCPv6 configuration. Do not advertise a default route on this isolated interface. Hosts on the same VLAN can communicate at layer 2, so keep unrelated clients off it.

## Activate and verify

```routeros
/interface vlan enable [find where name=console50]
/ip dhcp-server enable [find where name=console-dhcp]
/interface bridge port enable [find where interface=ether5]
/interface bridge vlan print detail
/ip dhcp-server lease print
/ip firewall filter print stats
/ipv6 firewall filter print stats
```

Connect a test client to ether5. Confirm it receives a lease in the expected range. Confirm that router administration, management hosts, the manager port and the Internet are unreachable from that client. Check drop counters. From the independent management connection, verify SSH to the Docker host and the local dashboard still work. Commit Safe Mode with Ctrl-X only after these checks.

For rollback disconnect the client and disable ether5's bridge port, console-dhcp and console50. Reverse only the entries created above using your saved export as a reference. Remove isolation rules last. The application never writes router or host network configuration.

## Dashboard interpretation

Compose publishes 127.0.0.1:8787 only and uses its project bridge. The dashboard samples interfaces inside that namespace. It cannot verify router VLAN filtering, inspect the physical switch port or change MTU. Leave the selection unassigned if no relevant interface exists. Confirm isolation directly on RouterOS and with the test client described above.
