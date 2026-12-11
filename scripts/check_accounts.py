"""Hosted auth and CRUD smoke test for two user-provided disposable accounts."""
import os
from getpass import getpass
from uuid import uuid4

from auth import authenticate, logout
from database import PrivateData, ServiceError, request


def test_credentials(suffix):
    email = os.getenv(f"TEST_EMAIL_{suffix}") or input(f"Disposable account {suffix} email: ").strip()
    password = os.getenv(f"TEST_PASSWORD_{suffix}") or getpass(f"Disposable account {suffix} password: ")
    session = authenticate(email, password)
    if not session:
        raise RuntimeError(f"Account {suffix} needs email confirmation.")
    return session


def main():
    a_session = test_credentials("A")
    b_session = None
    a = PrivateData(a_session)
    created = []
    created_profile = False
    marker = f"WealthPath smoke test {uuid4().hex[:12]}"
    try:
        b_session = test_credentials("B")
        b = PrivateData(b_session)
        assert a.user_id != b.user_id, "Use two different test accounts."
        if not a.profile():
            a.save_profile({"name": marker})
            created_profile = True

        for table, values in {
            "finance_records": {"kind": "income", "category": marker, "amount": 1},
            "plans": {"title": marker, "category": "Personal finance", "report": {"test": True}},
        }.items():
            row = a.write(table, values)
            created.append((table, row["id"]))
        ledger_id = created[0][1]
        a.write("finance_records", {"amount": 2}, ledger_id)

        assert a.profile(), "Account A cannot read its profile."
        assert any(row["id"] == ledger_id and float(row["amount"]) == 2 for row in a.finances())
        assert any(row["id"] == created[1][1] for row in a.plans())
        targets = [("profiles", "user_id", a.user_id)]
        targets.extend((table, "id", row_id) for table, row_id in created)
        for table, column, value in targets:
            params = {column: f"eq.{value}"}
            # Query with the exact other-user row identifier, bypassing app filters.
            methods = ("GET", "PATCH", "DELETE") if table != "profiles" or created_profile else ("GET", "PATCH")
            for method in methods:
                body = {column: value} if method == "PATCH" else None
                result = request(f"/rest/v1/{table}", method=method, token=b.token,
                                 body=body, params=params, prefer="return=representation")
                assert result == [], f"Account B was able to {method} another user's row in {table}."
        try:
            request("/rest/v1/finance_records", method="POST", token=b.token,
                    body={"user_id": a.user_id, "kind": "expense", "category": marker, "amount": 1})
        except ServiceError as exc:
            if "row-level security" not in str(exc).lower():
                raise
        else:
            raise AssertionError("Account B inserted a finance record for account A.")
        print("PASS: hosted login, profile, finance create/read/update, saved plan, and two-user isolation.")
    finally:
        try:
            for table, row_id in reversed(created):
                request(f"/rest/v1/{table}", method="DELETE", token=a.token,
                        params={"id": f"eq.{row_id}", "user_id": f"eq.{a.user_id}"})
            if created_profile:
                request("/rest/v1/profiles", method="DELETE", token=a.token,
                        params={"user_id": f"eq.{a.user_id}"})
        finally:
            logout(a_session)
            if b_session:
                logout(b_session)


if __name__ == "__main__":
    main()

