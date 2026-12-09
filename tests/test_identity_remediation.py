import asyncio
import base64
import hashlib
import json
import time
import uuid
from datetime import datetime, timedelta, timezone

import pytest
import rfc8785
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ed25519
from httpx import AsyncClient
from sqlalchemy import select

from app.core.security import create_email_verification_token
from app.domains.applications.models import Application, ApplicationType
from app.domains.subscriptions.models import OwnerType, Plan, Subscription, SubscriptionStatus


def _gen_keypair():
    priv = ed25519.Ed25519PrivateKey.generate()
    pub_raw = priv.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    pub_b64 = base64.b64encode(pub_raw).decode("utf-8")
    pub_hash = hashlib.sha256(pub_raw).hexdigest()
    fp = f"VEXPOS-{pub_hash[:32].upper()}"
    return priv, pub_b64, pub_hash, fp


def _sign_canonical(priv: ed25519.Ed25519PrivateKey, data: dict) -> str:
    return base64.b64encode(priv.sign(rfc8785.dumps(data))).decode("utf-8")


async def _bootstrap_org_with_seats(client: AsyncClient, db_session, email: str, device_seats: int = 1, expires_at=None):
    reg = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "Password123!", "first_name": "Admin", "last_name": "User"},
    )
    assert reg.status_code == 201
    login = await client.post("/api/v1/auth/login", json={"email": email, "password": "Password123!"})
    assert login.status_code == 200
    token = login.json()["access_token"]
    user_id = login.json()["user"]["id"]
    headers = {"Authorization": f"Bearer {token}"}

    verify_token = create_email_verification_token(user_id, email)
    v_res = await client.post("/api/v1/auth/verify-email", json={"token": verify_token})
    assert v_res.status_code == 200

    org_res = await client.post("/api/v1/organizations", json={"name": f"Org-{email}"}, headers=headers)
    assert org_res.status_code == 201
    org_id = org_res.json()["id"]

    app = (await db_session.execute(select(Application).where(Application.code == "VEX-POS"))).scalar_one_or_none()
    if app is None:
        app = Application(code="VEX-POS", name="Vexxero POS", type=ApplicationType.LOCAL_HYBRID)
        db_session.add(app)
        await db_session.flush()

    plan = Plan(
        application_id=app.id,
        code=f"POS-PLAN-{uuid.uuid4().hex[:8]}",
        name=f"{device_seats} Seat Plan",
        user_seats=5,
        device_seats=device_seats,
    )
    db_session.add(plan)
    await db_session.flush()

    sub = Subscription(
        plan_id=plan.id,
        owner_type=OwnerType.ORGANIZATION,
        organization_id=uuid.UUID(org_id),
        status=SubscriptionStatus.ACTIVE,
        expires_at=expires_at,
    )
    db_session.add(sub)
    await db_session.commit()
    return org_id, app.id, str(sub.id), headers


@pytest.mark.asyncio
async def test_unauthenticated_device_and_installation_endpoints_rejected(client: AsyncClient, db_session):
    org_id, app_id, _, headers = await _bootstrap_org_with_seats(client, db_session, "sec1@vexxero.com")
    _, pub_b64, _, fp = _gen_keypair()

    reg_res = await client.post(
        "/api/v1/devices/register",
        json={"organization_id": org_id, "name": "Reg 1", "fingerprint": fp, "public_key": pub_b64},
        headers=headers,
    )
    assert reg_res.status_code == 201
    dev_id = reg_res.json()["id"]

    assert (await client.post(f"/api/v1/devices/{dev_id}/sync-deactivate")).status_code == 401
    assert (await client.post(f"/api/v1/devices/{dev_id}/menu-mode?mode=CLOUD")).status_code == 401
    assert (
        await client.post(
            "/api/v1/applications/installations",
            json={"application_id": str(app_id), "device_id": dev_id, "installation_id": str(uuid.uuid4())},
        )
    ).status_code == 401

    assert (await client.post(f"/api/v1/devices/{dev_id}/sync-deactivate", headers=headers)).status_code == 200
    assert (await client.post(f"/api/v1/devices/{dev_id}/menu-mode?mode=CLOUD", headers=headers)).status_code == 200


@pytest.mark.asyncio
async def test_one_seat_per_installation_reinstall_deactivation_and_replacement(client: AsyncClient, db_session):
    """Covers scenarios 1, 2, 8, 9, 10, 11: initial activation, quota rejection on reinstall without
    deactivation, deactivation releasing seat, replacement activation with all 8 lease claims,
    and revoked installation blocked from reconnecting or resurrecting."""
    org_id, _, sub_id, headers = await _bootstrap_org_with_seats(client, db_session, "seats@vexxero.com", device_seats=1)
    priv1, pub1, pub1_hash, fp1 = _gen_keypair()
    inst1 = str(uuid.uuid4())

    # Scenario 1: Initial activation with available seat
    r1 = await client.post(
        "/api/v1/devices/register",
        json={"organization_id": org_id, "name": "Counter 1", "fingerprint": fp1, "public_key": pub1},
        headers=headers,
    )
    assert r1.status_code == 201
    dev1_id = r1.json()["id"]

    act1 = await client.post(
        "/api/v1/licenses/activate",
        json={"device_id": dev1_id, "application_id": "VEX-POS", "installation_id": inst1},
        headers=headers,
    )
    assert act1.status_code == 201
    lease1 = json.loads(act1.json()["signed_payload"])
    # Verify all 8 required lease bindings (Section 4.3)
    assert lease1["organization_id"] == org_id
    assert lease1["subscription_id"] == sub_id
    assert lease1["terminal_id"] == fp1
    assert lease1["installation_id"] == inst1
    assert lease1["device_public_key_hash"] == pub1_hash
    assert lease1["lease_id"]
    assert lease1["issued_at"] < lease1["expires_at"]
    assert lease1["lease_sequence"] == 1

    # Scenario 2 & 8: Clean reinstall without cloud deactivation -> new keypair & installation_id -> rejected (403)
    priv2, pub2, pub2_hash, fp2 = _gen_keypair()
    inst2 = str(uuid.uuid4())
    r2 = await client.post(
        "/api/v1/devices/register",
        json={"organization_id": org_id, "name": "Counter 1 (Reinstall)", "fingerprint": fp2, "public_key": pub2},
        headers=headers,
    )
    assert r2.status_code == 201
    dev2_id = r2.json()["id"]

    act2_blocked = await client.post(
        "/api/v1/licenses/activate",
        json={"device_id": dev2_id, "application_id": "VEX-POS", "installation_id": inst2},
        headers=headers,
    )
    assert act2_blocked.status_code == 403

    # Scenario 9: Admin deactivates old installation -> revokes registration + credential + releases seat
    rev = await client.post(
        f"/api/v1/devices/{dev1_id}/revoke-terminal",
        json={"reason": "CLEAN_REINSTALL_REPLACEMENT"},
        headers=headers,
    )
    assert rev.status_code == 200
    ent = await client.get(f"/api/v1/licenses/entitlements?organization_id={org_id}", headers=headers)
    assert ent.json()["active_terminals"] == 0
    assert ent.json()["available_terminals"] == 1

    # Scenario 11: Revoked installation cannot resurrect or heartbeat
    resurrect = await client.post(
        "/api/v1/devices/register",
        json={"organization_id": org_id, "name": "Counter 1", "fingerprint": fp1, "public_key": pub1},
        headers=headers,
    )
    assert resurrect.status_code == 403

    hb_revoked = {
        "device_id": dev1_id,
        "fingerprint": fp1,
        "sequence": 1,
        "timestamp": int(time.time()),
        "application_id": "VEX-POS",
    }
    hb_res = await client.post(
        f"/api/v1/devices/{dev1_id}/heartbeat",
        json={"canonical_request": hb_revoked, "signature_b64": _sign_canonical(priv1, hb_revoked)},
    )
    assert hb_res.status_code == 401

    # Scenario 10: Replacement installation now activates on the freed seat with new lease bound to inst2 & pub2
    act2_ok = await client.post(
        "/api/v1/licenses/activate",
        json={"device_id": dev2_id, "application_id": "VEX-POS", "installation_id": inst2},
        headers=headers,
    )
    assert act2_ok.status_code == 201
    lease2 = json.loads(act2_ok.json()["signed_payload"])
    assert lease2["installation_id"] == inst2
    assert lease2["device_public_key_hash"] == pub2_hash
    assert lease2["lease_id"] != lease1["lease_id"]


@pytest.mark.asyncio
async def test_concurrent_activations_competing_for_final_seat(client: AsyncClient, db_session):
    """Scenario 3: Two concurrent activations competing for 1 final seat must never exceed limit."""
    org_id, _, _, headers = await _bootstrap_org_with_seats(client, db_session, "race@vexxero.com", device_seats=1)
    _, pub_a, _, fp_a = _gen_keypair()
    _, pub_b, _, fp_b = _gen_keypair()

    dev_a = (
        await client.post(
            "/api/v1/devices/register",
            json={"organization_id": org_id, "name": "POS A", "fingerprint": fp_a, "public_key": pub_a},
            headers=headers,
        )
    ).json()["id"]
    dev_b = (
        await client.post(
            "/api/v1/devices/register",
            json={"organization_id": org_id, "name": "POS B", "fingerprint": fp_b, "public_key": pub_b},
            headers=headers,
        )
    ).json()["id"]

    res_a, res_b = await asyncio.gather(
        client.post(
            "/api/v1/licenses/activate",
            json={"device_id": dev_a, "application_id": "VEX-POS", "installation_id": str(uuid.uuid4())},
            headers=headers,
        ),
        client.post(
            "/api/v1/licenses/activate",
            json={"device_id": dev_b, "application_id": "VEX-POS", "installation_id": str(uuid.uuid4())},
            headers=headers,
        ),
    )
    codes = sorted([res_a.status_code, res_b.status_code])
    assert codes == [201, 403]

    ent = await client.get(f"/api/v1/licenses/entitlements?organization_id={org_id}", headers=headers)
    assert ent.json()["active_terminals"] == 1
    assert ent.json()["available_terminals"] == 0


@pytest.mark.asyncio
async def test_subscription_expiration_blocks_activation_and_heartbeat_renewal(client: AsyncClient, db_session):
    """Scenario 13: Expired subscription blocks activation and marks license EXPIRED on heartbeat."""
    future_exp = datetime.now(timezone.utc) + timedelta(days=30)
    org_id, _, sub_id, headers = await _bootstrap_org_with_seats(
        client, db_session, "expiry@vexxero.com", device_seats=1, expires_at=future_exp
    )
    priv, pub, pub_hash, fp = _gen_keypair()
    inst_id = str(uuid.uuid4())

    dev_id = (
        await client.post(
            "/api/v1/devices/register",
            json={"organization_id": org_id, "name": "POS Exp", "fingerprint": fp, "public_key": pub},
            headers=headers,
        )
    ).json()["id"]
    act = await client.post(
        "/api/v1/licenses/activate",
        json={"device_id": dev_id, "application_id": "VEX-POS", "installation_id": inst_id},
        headers=headers,
    )
    assert act.status_code == 201

    # Valid heartbeat renews lease with incremented lease_sequence and preserved bindings
    hb1 = {
        "device_id": dev_id,
        "fingerprint": fp,
        "sequence": 1,
        "timestamp": int(time.time()),
        "application_id": "VEX-POS",
        "installation_id": inst_id,
    }
    hb1_res = await client.post(
        f"/api/v1/devices/{dev_id}/heartbeat",
        json={"canonical_request": hb1, "signature_b64": _sign_canonical(priv, hb1)},
    )
    assert hb1_res.status_code == 200
    assert hb1_res.json()["is_valid"] is True
    renewed = json.loads(hb1_res.json()["license"]["signed_payload"])
    assert renewed["lease_sequence"] == 2
    assert renewed["installation_id"] == inst_id
    assert renewed["device_public_key_hash"] == pub_hash
    assert renewed["subscription_id"] == sub_id

    # Expire subscription timestamp while status remains ACTIVE
    sub = (await db_session.execute(select(Subscription).where(Subscription.id == uuid.UUID(sub_id)))).scalar_one()
    sub.expires_at = datetime.now(timezone.utc) - timedelta(hours=1)
    await db_session.commit()

    hb2 = {
        "device_id": dev_id,
        "fingerprint": fp,
        "sequence": 2,
        "timestamp": int(time.time()),
        "application_id": "VEX-POS",
        "installation_id": inst_id,
    }
    hb2_res = await client.post(
        f"/api/v1/devices/{dev_id}/heartbeat",
        json={"canonical_request": hb2, "signature_b64": _sign_canonical(priv, hb2)},
    )
    assert hb2_res.status_code == 200
    assert hb2_res.json()["is_valid"] is False
    assert hb2_res.json()["license_status"] == "EXPIRED"

    act_exp = await client.post(
        "/api/v1/licenses/activate",
        json={"device_id": dev_id, "application_id": "VEX-POS", "installation_id": inst_id},
        headers=headers,
    )
    assert act_exp.status_code == 402
