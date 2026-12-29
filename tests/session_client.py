from fastapi.testclient import TestClient


def signed_in(app, password="secret"):
    client = TestClient(app, base_url="https://testserver", headers={"X-Song2Me-Request": "1"})
    client.post("/api/auth/login", json={"password": password}).raise_for_status()
    return client


def guest(client):
    return TestClient(client.app, base_url="https://testserver")
