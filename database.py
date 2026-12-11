"""Supabase Auth and PostgREST through the documented HTTP APIs."""
import requests

from config import setting


class ServiceError(RuntimeError):
    pass


def request(path, *, method="GET", token=None, body=None, params=None, prefer=None):
    url = setting("SUPABASE_URL").rstrip("/")
    key = setting("SUPABASE_KEY")
    if not url or not key:
        raise ServiceError("Set SUPABASE_URL and SUPABASE_KEY first.")
    headers = {"apikey": key}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if prefer:
        headers["Prefer"] = prefer
    try:
        response = requests.request(method, url + path, headers=headers, json=body,
                                    params=params, timeout=12)
    except requests.RequestException as exc:
        raise ServiceError("Supabase is unreachable. Check your connection and project URL.") from exc
    try:
        result = response.json() if response.content else None
    except ValueError as exc:
        raise ServiceError("Supabase returned an unreadable response.") from exc
    if not response.ok:
        message = result or {}
        if message.get("code") in {"PGRST205", "42P01"}:
            raise ServiceError("Run supabase_schema.sql in the Supabase SQL Editor first.")
        raise ServiceError(message.get("msg") or message.get("message") or
                           message.get("error_description") or f"Supabase error ({response.status_code}).")
    return result


class PrivateData:
    def __init__(self, session):
        self.token = session["access_token"]
        self.user_id = session["user"]["id"]

    def rows(self, table, order=None):
        results = []
        while True:
            params = {"user_id": f"eq.{self.user_id}", "limit": 500, "offset": len(results),
                      "order": order or "user_id"}
            batch = request(f"/rest/v1/{table}", token=self.token, params=params)
            results.extend(batch)
            if len(batch) < 500:
                return results

    def write(self, table, body=None, row_id=None, *, delete=False, match=None):
        params = {"user_id": f"eq.{self.user_id}"}
        if row_id:
            params["id"] = f"eq.{row_id}"
        if match:
            params.update({column: f"eq.{value}" for column, value in match.items()})
        method = "DELETE" if delete else "PATCH" if row_id else "POST"
        result = request(f"/rest/v1/{table}", method=method, token=self.token,
                         params=params if method != "POST" else None, body=body,
                         prefer="return=representation")
        if not result:
            raise ServiceError("The record is no longer available.")
        return result[0]

    def profile(self):
        rows = self.rows("profiles")
        return rows[0] if rows else {}

    def save_profile(self, values):
        request("/rest/v1/profiles", method="POST", token=self.token,
                body={**values, "user_id": self.user_id},
                params={"on_conflict": "user_id"}, prefer="resolution=merge-duplicates")

    def finances(self):
        return self.rows("finance_records", "entry_date.desc,id.desc")

    def schedule(self):
        return self.rows("finance_schedule", "due_date,id")

    def record_scheduled(self, identity, due, actual):
        return request("/rest/v1/rpc/record_scheduled_flow", method="POST", token=self.token,
                       body={"schedule_id": identity, "expected_due": due, "actual_date": actual})

    def plans(self):
        return self.rows("plans", "created_at.desc,id.desc")

