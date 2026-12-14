"""Offline composite USB cases. All filesystem, root and lending operations are fixtures."""
import subprocess
import threading
from unittest import mock

from jetlink.comma import gadget, root, usbnet
from jetlink.openpilot import owner as entry
from tests import test_comma_owner


def test_forked_owner_refreshes_a_cached_usb_only_adapter(monkeypatch):
  import importlib
  from types import SimpleNamespace
  monkeypatch.delattr(gadget, 'usb_network_profile')
  config = SimpleNamespace(adapter='previous', cwd='.', log_file=None, keys=None, params_dir='.',
                           chestnut_ids=frozenset(), env={'JETLINK_USB_NETWORK': '1'})
  adapter = mock.Mock()
  adapter.owner_config.return_value = config
  with mock.patch.object(entry.comma_owner, 'Owner') as owner, mock.patch.object(entry.signal, 'signal'), \
       mock.patch.object(entry.comma_owner, 'logger'), mock.patch.object(gadget, 'set_logger'), \
       mock.patch.object(entry.settings, 'Settings'), mock.patch.object(importlib, 'import_module', return_value=adapter), \
       mock.patch.object(importlib, 'reload', side_effect=lambda module: module) as reload:
    entry.main(SimpleNamespace(adapter='previous'))
  assert [c.args[0] for c in reload.call_args_list] == [gadget, entry.settings, adapter]
  assert owner.call_args.kwargs['usb_network'] is True
  assert 'JETLINK_USB_NETWORK' not in owner.call_args.kwargs['env']
  owner.return_value.run.assert_called_once()


def test_configfs_profile_does_not_turn_native_into_ios(tmp_path, monkeypatch):
  monkeypatch.setattr(gadget, 'GADGET_PATH', tmp_path)
  config = tmp_path / 'configs/c.1'
  config.mkdir(parents=True)
  (config / 'ffs.jetlink').symlink_to(tmp_path / 'functions/ffs.jetlink')
  rev = tmp_path / 'bcdDevice'
  rev.write_text('0x0100')
  assert gadget.usb_network_profile() is False
  rev.write_text('0x0102')
  assert gadget.usb_network_profile() is None
  (config / 'ncm.usb0').symlink_to(tmp_path / 'functions/ncm.usb0')
  assert gadget.usb_network_profile() and not gadget.built_for_ios()
  rev.write_text('0x0101')
  assert not gadget.usb_network_profile() and gadget.built_for_ios()
  rev.write_text('unexpected')
  assert gadget.usb_network_profile() is None


class TestNative(test_comma_owner.OwnerTest):
  def test_native_network_lends_endpoints_and_does_not_start_phone_listener(self):
    o = self.owner(lendable=True)
    o.usb_network = True
    with mock.patch.object(gadget, 'usb_network_profile', return_value=True), mock.patch.object(o.cable, 'open') as phone, \
         mock.patch.object(o.network, 'poll', return_value=True) as poll:
      assert not o.switch_mode(True, False)
      o.attached = True
      o.lender.lent = True
      o.watch_the_port()
      poll.assert_called_once_with(True)
      phone.assert_not_called()
      assert o.lendable() and not o.cable_mode() and gadget.link_kind() == 'usb'
      assert o.status_record()['link'] == 'usb'
      assert not o.switch_mode(True, False)
      o.close_link.assert_not_called()

  def test_never_rebuild_during_a_loan_or_when_parked_is_uncertain(self):
    o = self.owner()
    o.usb_network = True
    o.built_ios = False
    with mock.patch.object(gadget, 'setup_gadget', return_value=True) as setup:
      o.lender.lent = True
      assert not o.switch_mode(True, False)
      o.lender.lent = False
      assert not o.switch_mode(False, False)
      (self.params / 'IsOffroad').unlink()
      assert not o.switch_mode(True, False)
      setup.assert_not_called()
      self.write('IsOffroad', b'1')
      assert o.switch_mode(True, False)
      setup.assert_called_once_with(False, usb_network=True)
      assert o.built_network and not o.built_ios
      assert not o.switch_mode(True, False)
      o.usb_network = False
      assert o.switch_mode(True, False)
      assert setup.call_args == mock.call(False)
      assert not o.built_network

  def test_unknown_profile_does_not_force_reconfiguration(self):
    o = self.owner(presented=False)
    with mock.patch.object(gadget, 'usb_network_profile', return_value=None), mock.patch.object(gadget, 'setup_gadget') as setup:
      assert o.switch_mode(True, False)
      assert o.profile_unknown
      setup.assert_not_called()

  def test_unavailable_ncm_at_build_falls_back_once(self):
    o = self.owner(presented=False)
    o.usb_network = True
    with mock.patch.object(gadget, 'setup_gadget', side_effect=[False, True]) as setup, \
         mock.patch.object(gadget, 'other_gadget', return_value=None), mock.patch.object(gadget, 'bound_udc', return_value=None):
      assert o.build(False)
      assert o.network_fallback and not o.built_network
      assert not o.switch_mode(True, False)
      assert setup.call_args_list == [mock.call(False, usb_network=True), mock.call(False)]


def test_slow_setup_is_nonblocking_and_rebind_rejects_late_results(monkeypatch):
  gate, started = threading.Event(), threading.Event()
  device = ['usb1', 12]
  monkeypatch.setattr(usbnet, 'identity', lambda: tuple(device))
  monkeypatch.setattr(gadget, 'net_status', lambda: 'ok 192.168.60.1 usb1')

  def wait(*args, **kwargs):
    started.set()
    return gate.wait(2)

  monkeypatch.setattr(usbnet.root, 'run', wait)
  net = usbnet.Network()
  assert not net.poll(True)
  assert started.wait(1) and net.busy
  assert not net.poll(True) and net.attempts == 1
  net.reset()
  gate.set()
  net.thread.join(1)
  assert not net.poll(True)
  net.thread.join(1)
  assert net.poll(True)
  device[:] = ['usb3', 17]
  assert not net.poll(True)
  net.thread.join(1)
  assert not net.poll(True)
  assert not net.poll(False) and net.attempts == 0


def test_dhcp_failure_is_bounded_and_never_calls_gadget(monkeypatch):
  monkeypatch.setattr(usbnet, 'identity', lambda: ('usb4', 18))
  calls = mock.Mock(return_value=False)
  monkeypatch.setattr(usbnet.root, 'run', calls)
  net = usbnet.Network()
  for _ in range(6):
    net.retry = 0
    assert not net.poll(True)
    if net.thread:
      net.thread.join(1)
      assert not net.poll(True)
  assert calls.call_args_list == [mock.call('net', '--usb-network', '18', timeout=8.0)] * 3


def test_local_dhcp_never_sets_a_gateway_or_changes_another_interface(tmp_path):
  # Run only the network functions with a fake configfs and shell functions
  # standing in for all networking utilities. No device operations or sudo.
  text = root.SCRIPT.read_text()
  assert 'net) cmd_net "$@" ;;' in text
  rootdir = tmp_path / 'gadget'
  (rootdir / 'functions/ncm.usb0').mkdir(parents=True)
  (rootdir / 'configs/c.1').mkdir(parents=True)
  (rootdir / 'configs/c.1/ncm.usb0').symlink_to(rootdir / 'functions/ncm.usb0')
  (rootdir / 'bcdDevice').write_text('0x0102')
  (rootdir / 'UDC').write_text('fixture')
  (rootdir / 'functions/ncm.usb0/ifname').write_text('usb3')
  (tmp_path / 'usb3').mkdir()
  (tmp_path / 'usb3/ifindex').write_text('15')
  script = text.split('\ncmd=${1:-}')[0] + """
GADGET=$PWD/gadget
SYS_NET=$PWD
NET_STATUS_FILE=$PWD/status
DNSMASQ_IF=$PWD/interface
DNSMASQ_PID=$PWD/pid
DNSMASQ_LEASES=$PWD/leases
nmcli() { echo "nmcli $*"; }
ip() { if [[ $1 == -4 ]]; then echo "$ROUTE"; else echo "ip $*"; fi; }
dnsmasq() { echo "dnsmasq $*"; }
untrack() { exit 51; }
steer() { exit 52; }
ROUTE=$2
net_up "$1"
"""

  def invoke(index='15', route='default via 10.0.0.1 dev wlan0'):
    return subprocess.run(['bash', '-c', script, 'offline', index, route], cwd=tmp_path, text=True, capture_output=True)

  result = invoke()
  assert result.returncode == 0, result.stderr
  assert '--dhcp-option=3 --dhcp-option=6' in result.stdout
  assert '--interface=usb3' in result.stdout and 'ip addr replace 192.168.60.1/24 dev usb3' in result.stdout
  assert (tmp_path / 'status').read_text().strip() == 'ok 192.168.60.1 usb3'
  for r in (invoke(index='14'), invoke(route='192.168.60.0/24 dev wlan0')):
    assert r.returncode != 0 and 'nmcli' not in r.stdout and 'dnsmasq' not in r.stdout
  (rootdir / 'bcdDevice').write_text('0x0101')
  assert invoke().returncode != 0


def test_unlink_ncm_without_freeing_its_configfs_instance(tmp_path):
  config = tmp_path / 'configs/c.1'
  functions = tmp_path / 'functions'
  config.mkdir(parents=True)
  for name in ('ffs.jetlink', 'ncm.usb0'):
    (functions / name).mkdir(parents=True)
    (config / name).symlink_to(functions / name)
  script = root.SCRIPT.read_text().split('\ncmd=${1:-}')[0] + """
GADGET=$PWD
net_down() { :; }
net_ifname() { echo usb3; }
ip() { echo "$*"; }
rmdir() { exit 55; }
net_remove
net_present
"""
  result = subprocess.run(['bash', '-c', script], cwd=tmp_path, text=True, capture_output=True)
  assert result.returncode == 0, result.stderr
  assert result.stdout.strip() == 'addr del 192.168.60.1/24 dev usb3'
  assert (config / 'ffs.jetlink').is_symlink()
  assert not (config / 'ncm.usb0').is_symlink()
  assert (functions / 'ncm.usb0').is_dir()
