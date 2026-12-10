import pytest
from fastapi.testclient import TestClient

import main
import argbet_conversion
from main import app

client = TestClient(app)


def test_external_code_conversion_requires_server_token(monkeypatch):
    monkeypatch.delenv("SPORTS_MACHINE_INGEST_TOKEN", raising=False)
    response = client.post("/booking-codes/convert", json={
        "source_code": "MB123", "source_bookmaker": "melbet",
        "target_bookmaker": "sportybet",
    })
    assert response.status_code == 503


def test_external_code_conversion_rejects_bad_auth(monkeypatch):
    monkeypatch.setenv("SPORTS_MACHINE_INGEST_TOKEN", "server-secret")
    response = client.post("/booking-codes/convert", json={
        "source_code": "MB123", "source_bookmaker": "melbet",
        "target_bookmaker": "sportybet",
    }, headers={"Authorization": "Bearer wrong"})
    assert response.status_code == 401


def test_external_code_conversion_routes_melbet_source_to_target(monkeypatch):
    monkeypatch.setenv("SPORTS_MACHINE_INGEST_TOKEN", "server-secret")
    calls = []

    def fake_convert(**kwargs):
        calls.append(kwargs)
        return {
            "provider": "Argb​​et Free API", "source_bookmaker": "melbet",
            "source_code": "MB123", "bookmaker": "sportybet", "code": "SB456",
            "verified": True, "selection_count": 3,
        }

    monkeypatch.setattr(argbet_conversion, "convert_source_code", fake_convert)
    response = client.post("/booking-codes/convert", json={
        "source_code": "MB123", "source_bookmaker": "melbet",
        "target_bookmaker": "sportybet", "expected_legs": 3,
    }, headers={"Authorization": "Bearer server-secret"})
    assert response.status_code == 200
    assert response.json()["status"] == "converted"
    assert response.json()["code"] == "SB456"
    assert response.json()["automated_bet_placement"] is False
    assert calls[0]["source_platform"] == "melbet"
    assert calls[0]["target"] == "sportybet"


def test_external_code_conversion_requires_all_fields(monkeypatch):
    monkeypatch.setenv("SPORTS_MACHINE_INGEST_TOKEN", "server-secret")
    response = client.post("/booking-codes/convert", json={
        "source_code": "MB123", "source_bookmaker": "melbet",
    }, headers={"Authorization": "Bearer server-secret"})
    assert response.status_code == 422
