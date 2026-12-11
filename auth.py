import time

from database import request, ServiceError


def authenticate(email, password, *, signup=False):
    endpoint = "/signup" if signup else "/token?grant_type=password"
    data = request("/auth/v1" + endpoint, method="POST",
                   body={"email": email.strip(), "password": password})
    return stamp(data) if data.get("access_token") else None


def stamp(session):
    return {**session, "expires_at": time.time() + session.get("expires_in", 3600)}


def refresh(session):
    if session["expires_at"] > time.time() + 60:
        return session
    return stamp(request("/auth/v1/token?grant_type=refresh_token", method="POST",
                         body={"refresh_token": session["refresh_token"]}))


def logout(session):
    try:
        request("/auth/v1/logout?scope=local", method="POST", token=session["access_token"])
    except ServiceError:
        pass

