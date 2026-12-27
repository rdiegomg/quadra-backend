"""La demo da a cada visita su propia copia: lo que hace una no lo ve otra."""

import os
import time
from collections.abc import Generator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.main import app
from app.services import demo
from tests.test_obligations import auth


@pytest.fixture
def folder(tmp_path: Path, monkeypatch) -> Path:
    settings = get_settings()
    monkeypatch.setattr(settings, "demo_dir", str(tmp_path / "demo"))
    monkeypatch.setattr(settings, "upload_dir", str(tmp_path / "uploads"))
    # La demo responde por las demas empresas aunque el servidor no lo haga.
    monkeypatch.setattr(settings, "demo_auto_accept", False)
    monkeypatch.setattr(demo, "_seeded_on", None)
    return tmp_path / "demo"


@pytest.fixture
def visitor(folder: Path) -> Generator[TestClient, None, None]:
    with TestClient(app) as c:
        yield c


def _start(client: TestClient) -> str:
    r = client.post("/api/demo/start")
    assert r.status_code == 200
    return r.json()["access_token"]


def _statuses(client: TestClient, token: str) -> list[str]:
    r = client.get("/api/companies/me/chains", headers=auth(token))
    return sorted(c["proposal_status"] for c in r.json())


def _pending(client: TestClient, token: str) -> dict:
    chains = client.get("/api/companies/me/chains", headers=auth(token)).json()
    return next(c for c in chains if c["proposal_status"] == "PENDING")


def _debt(client: TestClient, token: str) -> str:
    r = client.get("/api/companies/me/summary", headers=auth(token))
    return r.json()["total_payable"]


def test_visit_starts_with_one_done_and_one_to_accept(visitor) -> None:
    token = _start(visitor)
    me = visitor.get("/api/auth/me", headers=auth(token)).json()
    assert me["role"] == "COMPANY"
    assert _statuses(visitor, token) == ["EXECUTED", "PENDING"]
    offer = _pending(visitor, token)
    assert offer["acceptances_done"] == offer["acceptances_total"] - 1


def test_accepting_does_not_change_other_visits(visitor) -> None:
    ana, beto = _start(visitor), _start(visitor)
    debt = _debt(visitor, ana)
    assert _debt(visitor, beto) == debt

    pid = _pending(visitor, ana)["proposal_id"]
    r = visitor.post(
        f"/api/proposals/{pid}/respond",
        json={"action": "accept"},
        headers=auth(ana),
    )
    assert r.json()["status"] == "EXECUTED"
    acta = visitor.get(f"/api/proposals/{pid}/acta", headers=auth(ana))
    assert acta.status_code == 200

    assert _statuses(visitor, ana) == ["EXECUTED", "EXECUTED"]
    assert float(_debt(visitor, ana)) < float(debt)
    # Beto ya estaba adentro y Caro llega despues: los dos la ven entera.
    for token in (beto, _start(visitor)):
        assert _statuses(visitor, token) == ["EXECUTED", "PENDING"]
        assert _debt(visitor, token) == debt


def test_expired_visits_are_deleted_and_rejected(visitor, folder) -> None:
    old = _start(visitor)
    path = next(folder.glob("visita-*.db"))
    long_ago = time.time() - 86_400
    os.utime(path, (long_ago, long_ago))

    _start(visitor)
    assert not path.exists()
    assert visitor.get("/api/auth/me", headers=auth(old)).status_code == 401


def test_oldest_visit_leaves_when_full(visitor, folder, monkeypatch) -> None:
    monkeypatch.setattr(demo, "MAX_VISITS", 2)
    first = _start(visitor)
    os.utime(next(folder.glob("visita-*.db")), (time.time() - 60,) * 2)
    second, third = _start(visitor), _start(visitor)
    codes = [
        visitor.get("/api/auth/me", headers=auth(t)).status_code
        for t in (first, second, third)
    ]
    assert codes == [401, 200, 200]


def test_demo_does_not_exist_in_production(visitor, monkeypatch) -> None:
    monkeypatch.setattr(get_settings(), "environment", "production")
    assert visitor.post("/api/demo/start").status_code == 404
