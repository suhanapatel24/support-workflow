"""Calls to the order and refund service, separating "refused" from "we do not know"."""
import httpx


class Uncertain(Exception):
    """The call may or may not have taken effect."""


class Refused(Exception):
    """The service said no; nothing happened."""


class Payments:
    def __init__(self, http: httpx.Client, service_token: str):
        self.http, self.headers = http, {"X-Service-Token": service_token}

    def _call(self, method: str, path: str, **kwargs) -> httpx.Response:
        try:
            return self.http.request(method, path, headers=self.headers, **kwargs)
        except httpx.TransportError as error:  # includes timeouts
            raise Uncertain(type(error).__name__) from error

    def _find(self, path: str) -> dict | None:
        response = self._call("GET", path)
        if response.status_code == 404:
            return None
        if response.status_code != 200:
            raise Uncertain(f"HTTP {response.status_code}")
        return response.json()

    def order(self, order_id: str) -> dict | None:
        return self._find(f"/orders/{order_id}")

    def lookup(self, operation_id: str) -> dict | None:
        return self._find(f"/refunds/{operation_id}")

    def refund(self, operation_id: str, order_id: str, amount_cents: int) -> dict:
        response = self._call("POST", "/refunds", json={
            "operation_id": operation_id, "order_id": order_id, "amount_cents": amount_cents})
        if response.status_code in (404, 409, 422):
            raise Refused(response.json().get("detail", "refused"))
        if response.status_code != 200:
            raise Uncertain(f"HTTP {response.status_code}")
        return response.json()
