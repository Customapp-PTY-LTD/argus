"""OANDA v20 REST client — the broker layer (decision log 2026-08-06).

Stdlib only, same pattern as storage/supabase_client.py. Talks to the
PRACTICE host by default; refuses the live host outright — argus never
touches real money (ground rule, enforced here rather than by configuration
discipline).

Instrument naming is OANDA style: EUR_USD, XAU_USD. Sizes are in units,
not lots (1000 units of EUR_USD ≈ 0.01 lots).
"""

import json
import urllib.error
import urllib.parse
import urllib.request

PRACTICE_HOST = "https://api-fxpractice.oanda.com"
LIVE_HOST_MARKER = "fxtrade"


class OandaError(RuntimeError):
    pass


class OandaClient:
    def __init__(self, token: str, account_id: str = "", host: str = PRACTICE_HOST,
                 timeout: float = 15.0):
        if LIVE_HOST_MARKER in host:
            raise OandaError(
                "REFUSING: live OANDA host configured. argus never touches real money."
            )
        self._host = host.rstrip("/")
        self._account_id = account_id
        self._timeout = timeout
        self._headers = {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        }

    def _request(self, method: str, path: str, body=None, params: dict | None = None):
        query = ("?" + urllib.parse.urlencode(params)) if params else ""
        req = urllib.request.Request(
            f"{self._host}{path}{query}",
            data=json.dumps(body).encode() if body is not None else None,
            headers=self._headers,
            method=method,
        )
        try:
            with urllib.request.urlopen(req, timeout=self._timeout) as resp:
                return json.loads(resp.read().decode())
        except urllib.error.HTTPError as e:
            raise OandaError(f"{method} {path}: HTTP {e.code} {e.read().decode()[:300]}") from e
        except urllib.error.URLError as e:
            raise OandaError(f"{method} {path}: {e.reason}") from e

    # ── Accounts ─────────────────────────────────────────────────────────
    def list_accounts(self) -> list:
        return self._request("GET", "/v3/accounts").get("accounts", [])

    @property
    def account_id(self) -> str:
        if not self._account_id:
            accounts = self.list_accounts()
            if not accounts:
                raise OandaError("token has no accounts")
            self._account_id = accounts[0]["id"]
        return self._account_id

    def account_summary(self) -> dict:
        data = self._request("GET", f"/v3/accounts/{self.account_id}/summary")
        return data.get("account", {})

    # ── Pricing ──────────────────────────────────────────────────────────
    def price(self, instrument: str) -> dict:
        data = self._request(
            "GET",
            f"/v3/accounts/{self.account_id}/pricing",
            params={"instruments": instrument},
        )
        prices = data.get("prices", [])
        if not prices:
            raise OandaError(f"no price for {instrument}")
        p = prices[0]
        return {
            "instrument": p.get("instrument"),
            "bid": float(p["bids"][0]["price"]) if p.get("bids") else None,
            "ask": float(p["asks"][0]["price"]) if p.get("asks") else None,
            "time": p.get("time"),
            "tradeable": p.get("tradeable"),
        }

    # ── Orders / positions ───────────────────────────────────────────────
    def market_order(self, instrument: str, units: int) -> dict:
        """Positive units = buy, negative = sell."""
        body = {
            "order": {
                "type": "MARKET",
                "instrument": instrument,
                "units": str(units),
                "timeInForce": "FOK",
                "positionFill": "DEFAULT",
            }
        }
        data = self._request("POST", f"/v3/accounts/{self.account_id}/orders", body)
        if "orderFillTransaction" not in data:
            raise OandaError(f"order not filled: {json.dumps(data)[:300]}")
        return data["orderFillTransaction"]

    def close_position(self, instrument: str, long_side: bool = True) -> dict:
        body = {"longUnits": "ALL"} if long_side else {"shortUnits": "ALL"}
        return self._request(
            "PUT", f"/v3/accounts/{self.account_id}/positions/{instrument}/close", body
        )

    def open_positions(self) -> list:
        data = self._request("GET", f"/v3/accounts/{self.account_id}/openPositions")
        return data.get("positions", [])
