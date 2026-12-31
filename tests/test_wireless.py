"""Offline Wi-Fi registration, authenticated discovery and reconnection."""

import asyncio
import contextlib
import unittest
from types import SimpleNamespace
from unittest.mock import ANY, AsyncMock, patch

from iphonedesk.device import wireless
from iphonedesk.device.link import NotReady, device_hash, find_phone
from iphonedesk.diagnostics import Code, Scan
from iphonedesk.engine import Engine


class WirelessTests(unittest.IsolatedAsyncioTestCase):
    async def test_multi_usb_rechecks_exact_identity(self):
        first = SimpleNamespace(serial="one", connection_type="USB")
        second = SimpleNamespace(serial="two", connection_type="USB")
        network = SimpleNamespace(serial="three", connection_type="Network")
        with (
            patch("iphonedesk.device.link.list_devices", return_value=[first, second, network]) as ls,
            patch("iphonedesk.device.link.allowed_phones", return_value=None) as pins,
        ):
            self.assertEqual(await find_phone(device_hash("two")), "two")
            with self.assertRaises(NotReady):
                await find_phone(device_hash("three"))
            pins.return_value = {device_hash("one")}
            with self.assertRaises(NotReady):
                await find_phone(device_hash("two"))
            ls.return_value = [second]
            with self.assertRaises(NotReady):
                await find_phone(device_hash("one"))

    def test_pin_files_round_trip_and_reject_malformed_records(self):
        from unittest.mock import MagicMock

        from iphonedesk.device.link import read_hashes, remember

        path = MagicMock()
        path.is_file.return_value = True
        path.read_text.return_value = device_hash("one") + "\n"
        remember(path, device_hash("two"))
        pending = path.with_suffix.return_value
        pending.replace.assert_called_once_with(path)
        path.read_text.return_value = pending.write_text.call_args.args[0]
        self.assertEqual(read_hashes(path), {device_hash("one"), device_hash("two")})
        remember(path, device_hash("two"))
        self.assertEqual(pending.replace.call_count, 1)
        for invalid in ["", device_hash("one") + "\ngarbage\n", "?" * 64]:
            path.read_text.return_value = invalid
            with self.assertRaises(NotReady):
                read_hashes(path)

    async def test_usb_listing_uses_only_trusted_iphone_names(self):
        with (
            patch("iphonedesk.device.wireless.usb_devices", return_value={"a": "alpha"}),
            patch("iphonedesk.device.wireless.create_using_usbmux") as client,
        ):
            ld = client.return_value.__aenter__.return_value
            ld.all_values = {"DeviceName": " \u202eMy\n iPhone  "}
            ld.udid, ld.product_type, ld.paired = "alpha", "iPhone17,1", True
            self.assertEqual(await wireless.usb_listing(), ({"a": "My iPhone"}, None))
            client.assert_awaited_once_with(serial="alpha", connection_type="USB", autopair=False)
            ld.paired = False
            ld.pair_record = None
            self.assertEqual(await wireless.usb_listing(), ({}, Code.TRUST))
            ld.paired = True
            ld.udid = "different"
            self.assertEqual(await wireless.usb_listing(), ({}, Code.IDENTITY))
            ld.udid, ld.product_type = "alpha", "iPad17,1"
            self.assertEqual(await wireless.usb_listing(), ({}, Code.DEVICE_TYPE))

    async def test_rejected_usb_record_does_not_repeat_the_trust_prompt(self):
        with (
            patch.object(wireless, "usb_devices", return_value={"a": "alpha"}),
            patch.object(wireless, "create_using_usbmux") as client,
            patch.object(wireless, "remember") as save,
        ):
            ld = client.return_value.__aenter__.return_value
            ld.paired, ld.pair_record = False, {"HostID": "test-host"}
            self.assertEqual(await wireless.usb_listing(), ({}, Code.PAIRING))
            client.assert_awaited_once_with(serial="alpha", connection_type="USB", autopair=False)
            # A later refresh must validate again and recover without changing a saved selection.
            ld.paired, ld.udid, ld.product_type = True, "alpha", "iPhone17,1"
            ld.all_values = {"DeviceName": "Example phone"}
            self.assertEqual(await wireless.usb_listing(), ({"a": "Example phone"}, None))
            save.assert_not_called()

    async def test_add_trusted_usb_requires_live_check_and_keeps_old_pins(self):
        first = device_hash("one")
        second = device_hash("two")
        with (
            patch("iphonedesk.device.wireless.allowed_phones", return_value={first}),
            patch("iphonedesk.device.wireless.usb_devices", return_value={second: "two"}),
            patch("iphonedesk.device.wireless.usb_name", side_effect=NotReady("missing trust")) as check,
            patch("iphonedesk.device.wireless.remember") as save,
        ):
            with self.assertRaises(NotReady):
                await wireless.add_usb(first)
            with self.assertRaises(NotReady):
                await wireless.add_usb(second)
            save.assert_not_called()
            check.side_effect = None
            await wireless.add_usb(second)
            check.assert_awaited_with("two")
            save.assert_called_once_with(wireless.TARGET, second)

    async def test_picker_matches_names_and_multiple_authorized_wifi_phones(self):
        a, b, c = map(device_hash, ["one", "two", "three"])
        pins = {a, b}

        def answer(tag, ip):
            return SimpleNamespace(
                properties={"identifier": "peer", "authTag": tag},
                port=54123,
                addresses=[SimpleNamespace(ip=ip)],
            )

        replies = [
            answer("A", "192.168.0.9"),
            answer("X", "192.168.0.10"),
            answer("B", "192.168.0.11"),
            answer("A", "192.168.0.9"),
        ]
        with (
            patch("iphonedesk.device.wireless.allowed_phones", return_value=pins),
            patch("iphonedesk.device.wireless.registered_phones", return_value=pins),
            patch(
                "iphonedesk.device.wireless.wifi_trust.load",
                side_effect=lambda _, digest: {"peer_udid": {a: "one", b: "two", c: "three"}[digest]},
            ),
            patch("iphonedesk.device.wireless.usb_listing", return_value=({a: "Test", c: "Test"}, None)),
            patch("iphonedesk.device.wireless.record_key", side_effect=lambda s: {"one": "A", "two": "B"}[s]),
            patch("iphonedesk.device.wireless.lan_interfaces", return_value={"local": True}),
            patch("iphonedesk.device.wireless.browse_remotepairing", return_value=replies) as browse,
            patch("iphonedesk.device.wireless.validate_auth_tag", side_effect=lambda key, i, tag: key == tag),
            patch("iphonedesk.device.wireless.local_route", return_value=True) as route,
            patch("pymobiledevice3.remote.userspace_tunnel.UserspaceRsdTunnel") as tunnel,
        ):
            phones, hint, scan = await wireless.discover()
            self.assertEqual(scan, Scan(Code.OK, Code.OK))
            self.assertFalse(hint)
            self.assertEqual(len(phones), 3)
            indexed = {p.digest: p for p in phones}
            self.assertEqual(indexed[a], wireless.Phone(a, "Test", True, True, "192.168.0.9"))
            self.assertEqual(indexed[b], wireless.Phone(b, "", False, True, "192.168.0.11"))
            self.assertFalse(indexed[c].available)
            self.assertFalse(indexed[c].allowed)
            self.assertEqual(wireless.selected_phone(b), "two")
            with self.assertRaises(NotReady):
                wireless.selected_phone()
            with self.assertRaises(NotReady):
                wireless.selected_phone(c)
            browse.assert_awaited_once()
            tunnel.assert_not_called()
            self.assertNotIn("192.168.0.10", [call.args[0] for call in route.call_args_list])

    async def test_wifi_listing_works_without_apple_usb_service(self):
        with (
            patch("iphonedesk.device.wireless.usb_listing", side_effect=ConnectionRefusedError),
            patch("iphonedesk.device.wireless.allowed_phones", return_value=None),
            patch("iphonedesk.device.wireless.wifi_listing", return_value=({"a"}, {"a": "192.168.0.10"}, {})),
        ):
            phones, hint, scan = await wireless.discover()
            self.assertEqual(scan, Scan(Code.USB_SERVICE, Code.OK))
            self.assertFalse(hint)
            self.assertTrue(phones[0].available)
            self.assertFalse(phones[0].usb)

    async def test_picker_never_probes_network_before_registration(self):
        with (
            patch("iphonedesk.device.wireless.registered_phones", return_value=set()),
            patch("iphonedesk.device.wireless.browse_remotepairing") as browse,
            patch("iphonedesk.device.wireless.wifi_trust.load") as records,
        ):
            self.assertEqual(await wireless.wifi_listing(), (set(), {}, {}))
            browse.assert_not_awaited()
            records.assert_not_called()

    async def test_inspect_only_selected_phone_without_stream(self):
        with (
            patch("iphonedesk.connection.probe", return_value={"sessions": 0, "running": False}) as check,
            patch("iphonedesk.device.link.Mirror") as media,
        ):
            e = Engine()
            e.change(True, "check_wifi", "selection")
            await e.session(e.generation)
            check.assert_awaited_once_with(True, "selection", check=ANY)
            media.assert_not_called()
            self.assertIn("없습니다", e.reason)

    async def test_wifi_session_targets_selected_phone_and_remembers_name(self):
        digest = device_hash("chosen")
        e = Engine()
        names = []
        e.verified_name.connect(lambda key, name: names.append((key, name)))
        e.change(True, "wifi", digest)
        with (
            patch("iphonedesk.device.wireless.connect") as wifi,
            patch.object(e, "stream", new_callable=AsyncMock) as stream,
        ):
            rsd = wifi.return_value.__aenter__.return_value
            rsd.product_version = "27"
            rsd.get_value.return_value = "Test\nPhone"
            await e.session(e.generation)
            wifi.assert_called_once_with(digest, check=ANY, prepare=ANY)
            stream.assert_awaited_once_with(rsd, e.generation, "27")
            self.assertEqual(names, [(digest, "Test Phone")])

    @patch("iphonedesk.device.link.PIN_REQUIRED", False)
    def test_wifi_requires_explicit_selection_and_respects_usb_pin(self):
        with (
            patch("iphonedesk.device.wireless.WIFI_TARGET") as wifi,
            patch("iphonedesk.device.link.TARGET") as usb,
            patch(
                "iphonedesk.device.wireless.wifi_trust.load", return_value={"peer_udid": "target"}
            ) as records,
        ):
            wifi.is_file.return_value = False
            with self.assertRaises(NotReady):
                wireless.selected_phone()
            records.assert_not_called()
            wifi.is_file.return_value = True
            wifi.read_text.return_value = device_hash("target")
            usb.exists.return_value = False
            self.assertEqual(wireless.selected_phone(), "target")
            usb.exists.return_value = True
            usb.read_text.return_value = device_hash("other")
            with self.assertRaises(NotReady):
                wireless.selected_phone()
            usb.read_text.return_value = device_hash("target")
            records.side_effect = NotReady("missing")
            with self.assertRaises(NotReady):
                wireless.selected_phone()

    async def test_wifi_register_only_over_trusted_usb(self):
        with (
            patch("iphonedesk.device.wireless.find_phone", return_value="phone"),
            patch("iphonedesk.device.wireless.check_phone", return_value="27.2"),
            patch("iphonedesk.device.wireless.create_using_usbmux") as usb,
            patch("iphonedesk.device.wireless.wifi_trust.USBPairing.create") as channel,
            patch("iphonedesk.device.pairing.publish_usb") as publish,
        ):
            ld = usb.return_value.__aenter__.return_value
            ld.all_values = {"DeviceName": "Label"}
            ld.udid, ld.product_type, ld.paired = "different", "iPhone", True
            with self.assertRaises(NotReady):
                await wireless.register()
            channel.assert_not_awaited()
            ld.udid, ld.paired = "phone", False
            with self.assertRaises(NotReady):
                await wireless.register()
            publish.assert_not_called()
            ld.paired = True
            service = channel.return_value
            service.connect.side_effect = wireless.RemotePairingCompletedError
            await wireless.register()
            usb.assert_awaited_with(serial="phone", connection_type="USB", autopair=False)
            channel.assert_awaited_once_with(ld)
            service.connect.assert_awaited_once_with(autopair=True)
            service.close.assert_awaited_once()
            publish.assert_called_once_with("phone", service.sealed_record, wireless.standalone)

    async def test_failed_pairing_preserves_the_selection(self):
        with (
            patch("iphonedesk.device.wireless.find_phone", return_value="new"),
            patch("iphonedesk.device.wireless.check_phone", side_effect=NotReady("not trusted")),
            patch("iphonedesk.device.wireless.create_using_usbmux") as usb,
            patch("iphonedesk.device.wireless.WIFI_TARGET") as pin,
        ):
            with self.assertRaises(NotReady):
                await wireless.register()
            usb.assert_not_awaited()
            pin.write_text.assert_not_called()

    def test_routes_reject_usb_tether_and_cross_network_destinations(self):
        def adapter(name, address):
            ip = SimpleNamespace(ip=address, is_IPv4=True, network_prefix=24)
            return SimpleNamespace(nice_name=name, ips=[ip])

        adapters = [
            adapter("Apple Mobile Device Ethernet", "172.20.10.3"),
            adapter("Intel Ethernet", "192.168.10.12"),
            adapter("Bluetooth PAN", "192.168.11.10"),
        ]
        with patch("iphonedesk.device.wireless.ifaddr.get_adapters", return_value=adapters):
            routes = wireless.lan_interfaces()
        self.assertEqual(len(routes), 1)
        with patch("iphonedesk.device.wireless.socket.socket") as s:
            for ip in (
                "127.0.0.1",
                "192.168.10.12",
                "172.20.10.1",
                "192.168.11.1",
                "169.254.1.1",
                "224.0.0.251",
                "fe80::1",
            ):
                self.assertFalse(wireless.local_route(ip, routes))
            s.assert_not_called()
            probe = s.return_value.__enter__.return_value
            probe.getsockname.return_value = ("172.20.10.3", 4000)
            self.assertFalse(wireless.local_route("192.168.10.14", routes))
            probe.getsockname.return_value = ("192.168.10.12", 4000)
            self.assertTrue(wireless.local_route("192.168.10.14", routes))
            probe.send.assert_not_called()

    def test_bonjour_rejects_invalid_proofs_before_checking_routes(self):
        addresses = ["fd00::3", "192.168.0.4", "192.168.0.4", "192.168.0.7"]
        reply = SimpleNamespace(
            properties={"identifier": "peer", "authTag": "tag"},
            port=49153,
            addresses=[SimpleNamespace(ip=ip) for ip in addresses],
        )
        keys = {"bad": b"bad", "other": b"other", "phone": b"key"}
        seen = {("phone", "192.168.0.7", 49153)}
        with (
            patch("iphonedesk.device.wireless.validate_auth_tag", side_effect=[ValueError, False, True]),
            patch("iphonedesk.device.wireless.local_route", return_value=True) as route,
        ):
            result = wireless.bonjour_matches([reply], keys, {}, seen)
        self.assertEqual(result, [("phone", "192.168.0.4", 49153), ("phone", "fd00::3", 49153)])
        self.assertEqual(route.call_count, 2)

    async def test_bonjour_accepts_only_verified_phone_and_late_lan_response(self):
        def answer(tag, ip):
            return SimpleNamespace(
                properties={"identifier": "peer", "authTag": tag},
                port=49153,
                addresses=[SimpleNamespace(ip=ip)],
            )

        cable = answer("correct", "172.20.10.1")
        wrong = answer("other", "192.168.0.199")
        phone = answer("correct", "192.168.0.8")
        with (
            patch("iphonedesk.device.wireless.record_key", return_value=b"test"),
            patch("iphonedesk.device.wireless.lan_interfaces", return_value={"lan": True}),
            patch(
                "iphonedesk.device.wireless.browse_remotepairing",
                side_effect=[[wrong, cable], [cable, phone, phone]],
            ) as browse,
            patch("iphonedesk.device.wireless.validate_auth_tag", side_effect=lambda k, i, t: t == "correct"),
            patch(
                "iphonedesk.device.wireless.local_route", side_effect=lambda ip, r: ip.startswith("192.168.")
            ) as route,
        ):
            async with contextlib.aclosing(wireless.addresses("phone")) as stream:
                self.assertEqual(await anext(stream), ("192.168.0.8", 49153))
            self.assertEqual(browse.await_count, 2)
            self.assertNotIn("192.168.0.199", [c.args[0] for c in route.call_args_list])

    async def test_rapid_refresh_waits_for_fresh_authenticated_answers(self):
        phone = SimpleNamespace(
            properties={"identifier": "id", "authTag": "verified"},
            port=49153,
            addresses=[SimpleNamespace(ip="192.168.0.1")],
        )
        with (
            patch("iphonedesk.device.wireless.lan_interfaces", return_value={"lan": True}),
            patch(
                "iphonedesk.device.wireless.browse_remotepairing", side_effect=[[], [], [phone], [], [], []]
            ) as browse,
            patch("iphonedesk.device.wireless.validate_auth_tag", return_value=True),
            patch("iphonedesk.device.wireless.local_route", return_value=True),
        ):
            found = [peer async for peer in wireless.endpoints({"device": b"key"}, listing=True)]
            self.assertEqual(found, [("device", "192.168.0.1", 49153)])
            self.assertEqual(
                [peer async for peer in wireless.endpoints({"device": b"key"}, listing=True)], []
            )
            waits = [c.kwargs["timeout"] for c in browse.await_args_list]
            self.assertGreater(waits[0], 1)
            self.assertGreaterEqual(waits[1], 2 * waits[0])
            self.assertTrue(all(t > 1 for t in waits))
            self.assertLess(sum(waits[:3]), 6)

    async def test_wireless_rechecks_identity_and_does_not_fall_back(self):
        endpoint = ("192.168.0.8", 49153)

        async def candidates(serial, *_args, **_options):
            yield endpoint

        with (
            patch("iphonedesk.device.wireless.selected_phone", return_value="phone"),
            patch("iphonedesk.device.wireless.addresses", candidates),
            patch("pymobiledevice3.remote.userspace_tunnel.UserspaceRsdTunnel") as make,
            patch("iphonedesk.device.wireless.create_using_usbmux") as usb,
        ):
            conn = AsyncMock()
            make.return_value = conn
            rsd = conn.aopen.return_value
            rsd.udid = "wrong"
            rsd.product_version = "27.2"
            rsd.product_type = "iPhone17,1"
            rsd.peer_info = {"Services": {wireless.DisplayService.SERVICE_NAME: {}}}
            rsd.get_developer_mode_status.return_value = True
            for state in ("mismatch", "developer off", "missing service", "unreachable", "ready"):
                rsd.udid = "other" if state == "mismatch" else "phone"
                rsd.get_developer_mode_status.return_value = state != "developer off"
                rsd.peer_info = {
                    "Services": {}
                    if state == "missing service"
                    else {wireless.DisplayService.SERVICE_NAME: {}}
                }
                conn.aopen.side_effect = ConnectionRefusedError() if state == "unreachable" else None
                if state == "ready":
                    async with wireless.connect() as peer:
                        self.assertIs(peer, rsd)
                else:
                    with self.subTest(state=state), self.assertRaises(NotReady):
                        async with wireless.connect():
                            self.fail("Unverified phone selected")
            self.assertEqual(conn.aclose.await_count, 5)
            options = make.call_args.kwargs
            self.assertEqual(options["serial"], "phone")
            self.assertFalse(options["autopair"])
            self.assertFalse(options["remotepairing_fallback"])
            self.assertIs(options["provider_factory"].func, wireless.wifi_trust.provider)
            self.assertEqual(options["provider_factory"].args[1:], ("phone", endpoint))
            usb.assert_not_awaited()

    async def test_no_wifi_discovery_on_usb_request(self):
        e = Engine()
        e.change(True, "usb")
        with (
            patch("iphonedesk.connection.find_phone", side_effect=NotReady("USB absent")),
            patch("iphonedesk.device.wireless.connect") as wifi,
        ):
            with self.assertRaises(NotReady):
                await e.session(e.generation)
            wifi.assert_not_called()

    async def test_stream_cancel_does_not_restart_or_use_usb(self):
        e = Engine()
        e.change(True, "wifi")
        with (
            patch("iphonedesk.connection.find_phone") as usb,
            patch("iphonedesk.device.wireless.connect") as wifi,
            patch.object(e, "stream", side_effect=asyncio.CancelledError) as stream,
        ):
            rsd = wifi.return_value.__aenter__.return_value
            rsd.product_version = "27"
            with self.assertRaises(asyncio.CancelledError):
                await e.session(e.generation)
            stream.assert_awaited_once_with(rsd, e.generation, "27")
            wifi.return_value.__aexit__.assert_awaited_once()
            usb.assert_not_called()


if __name__ == "__main__":
    unittest.main(verbosity=2)
