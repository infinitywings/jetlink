# Optional local network alongside native inference

The `sonata-usb` branch starts from d194cb6 (0.10.4). The native USB mode keeps
FunctionFS as interface 0. An adapter can opt in to a second function by setting
`JETLINK_USB_NETWORK=1` in the owner's `OwnerConfig.env`. The owner consumes
this value once and removes it from the provisioning worker's environment.
Defaults, the model protocol and the iOS inference listener are unchanged.

| Applied descriptor | bcdDevice | Inference | Network |
| --- | --- | --- | --- |
| USB | 0x0100 | Native endpoints | None |
| iOS | 0x0101 | Phone dial | CDC-NCM |
| USB with networking | 0x0102 | Native endpoints | CDC-NCM for separate services |

The new profile uses the existing VID/PID. Activation or rollback requires a
parked, idle device. The owner defers a topology change during a loan, active
worker or inherited bind. Invalid profile evidence stops adoption. If creation
of the optional function fails while unbound and parked, the owner can retry
plain USB once and suppress networking for its remaining lifetime.

After configuration a separate thread asks the existing helper to start DHCP.
The USB interface comes from configfs and its interface index is checked again
in the helper. The local subnet is 192.168.60.0/24, device .1. DHCP advertises
neither a router nor DNS. No forwarding, NAT, phone RPS or NOTRACK settings are
applied by this path. Network failures back off for five seconds, up to three
attempts per binding. Check the `usb_network` fields of the owner's status.
Ready indicates local provisioning only. Verify host enumeration and actual
traffic separately.

Video and command services are separate applications. They never borrow the
model endpoints. Both functions still share the controller, cable, bandwidth
and lifetime. JetLink going dormant, a rebind or an unplug removes the network.
On a parked 3X, vendor endpoint pings, authenticated status and a synthetic
20 Hz H.264 stream worked simultaneously. The large model was idle.
The controller and NCM device still share a cable and a USB power state.

On this device the 4.9.103 kernel reported a BUG in `ncm_free_inst` when
removing the function directory after use. A subsequent configuration waited
on the configfs directory lock. When returning to plain USB, this branch
unlinks the configuration entry and retains the detached function instance
for reuse until reboot. It does not try to recover a previously wedged kernel.
The parked upgrade path also refreshes stale USB-only modules if a new owner
is forked by a manager started before the upgrade.

## Offline checks

Run from the repository root with Python 3.12, NumPy 2, pytest and ShellCheck.

```sh
python -B -m pytest -q tests/test_usb_network.py tests/test_comma*.py tests/openpilot/test_interface.py tests/openpilot/test_imports.py
shellcheck jetlink/comma/jetlink-root.sh
```

The network tests use temporary directories and simulated interfaces, DHCP
and route commands. No real device, controller or network settings are used.
