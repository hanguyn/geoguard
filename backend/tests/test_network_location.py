import unittest
from unittest.mock import AsyncMock, patch

import httpx
from fastapi import HTTPException, Response

from app.network_location import (
    IPRequest, classify, inspect_ip, public_ip_or_error, reverse_location, search_locations,
)


class NetworkLocationTests(unittest.IsolatedAsyncioTestCase):
    def test_public_ip_validation(self):
        self.assertEqual(public_ip_or_error(" 8.8.8.8 "), "8.8.8.8")
        self.assertEqual(public_ip_or_error("2001:4860:4860::8888"), "2001:4860:4860::8888")
        for invalid in ("127.0.0.1", "192.168.1.1", "::1", "https://example.com", "224.0.0.1"):
            with self.subTest(invalid=invalid), self.assertRaises(HTTPException) as result:
                public_ip_or_error(invalid)
            self.assertEqual(result.exception.status_code, 422)

    def test_classification_only_on_explicit_evidence(self):
        self.assertEqual(classify(None)[0], "Chưa xác định")
        self.assertEqual(classify({"hosting": False, "vpn": False})[0], "Chưa xác định")
        self.assertEqual(classify({"vpn": True})[0], "VPN")
        self.assertEqual(classify({"hosting": True})[0], "Datacenter")
        self.assertEqual(classify({"residential": True})[0], "Residential")

    async def test_manual_ip_uses_fixed_provider_and_no_store(self):
        payload = {
            "success": True, "ip": "8.8.8.8", "latitude": 37.4, "longitude": -122.1,
            "country": "United States", "country_code": "US", "city": "Mountain View",
            "connection": {"asn": 15169, "isp": "Google", "org": "Google LLC"},
        }
        result = httpx.Response(200, json=payload, request=httpx.Request("GET", "https://ipwho.is/8.8.8.8"))
        response = Response()
        with patch("app.network_location.live_profiles.begin_lookup"), patch("app.network_location.httpx.AsyncClient") as provider:
            get = provider.return_value.__aenter__.return_value.get = AsyncMock(return_value=result)
            outcome = await inspect_ip(IPRequest(ip="8.8.8.8"), response)
        self.assertEqual(get.call_args.args[0], "https://ipwho.is/8.8.8.8")
        self.assertEqual(outcome.asn, 15169)
        self.assertEqual(outcome.country_code, "US")
        self.assertEqual(outcome.classification, "Chưa xác định")
        self.assertEqual(response.headers["Cache-Control"], "no-store")

    async def test_world_search_and_reverse(self):
        place = {
            "display_name": "Tokyo, Japan", "lat": "35.68", "lon": "139.76",
            "address": {"country_code": "jp"},
        }
        with patch("app.network_location.nominatim", new_callable=AsyncMock) as provider:
            provider.side_effect = [[place], place]
            search = await search_locations("Tokyo")
            reverse = await reverse_location(35.68, 139.76)
        self.assertEqual(search[0].country_code, "jp")
        self.assertEqual(reverse.display_name, "Tokyo, Japan")
        self.assertNotIn("countrycodes", provider.call_args_list[0].args[1])

    async def test_reverse_not_found(self):
        with patch("app.network_location.nominatim", new_callable=AsyncMock, return_value={"error": "no place"}):
            with self.assertRaises(HTTPException) as result:
                await reverse_location(0, 0)
        self.assertEqual(result.exception.status_code, 404)
