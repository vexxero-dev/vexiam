import base64
import time
import uuid
import pytest
import rfc8785
from cryptography.hazmat.primitives.asymmetric import ed25519
from cryptography.hazmat.primitives import serialization
from sqlalchemy import select

from app.domains.organizations.models import Organization
from app.domains.licensing.models import Device, DeviceStatus


def _gen_keypair():
    priv = ed25519.Ed25519PrivateKey.generate()
    pub_bytes = priv.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    return priv, base64.b64encode(pub_bytes).decode("ascii")


def _sign_heartbeat(priv, device_id: str, fingerprint: str, sequence: int):
    canonical_request = {
        "device_id": device_id,
        "fingerprint": fingerprint,
        "sequence": sequence,
        "timestamp": int(time.time()),
    }
    raw = rfc8785.dumps(canonical_request)
    sig = base64.b64encode(priv.sign(raw)).decode("ascii")
    return {"canonical_request": canonical_request, "signature_b64": sig}


@pytest.mark.asyncio
async def test_heartbeat_returns_authoritative_sequence_and_recovery_headers(client, db_session):
    """
    Defect 5: VEXIAM must return authoritative last_sequence / next_expected_sequence
    on heartbeat success and structured recovery headers on sequence mismatch,
    while strictly preserving monotonic replay protection.
    """
    org = Organization(name="Seq Recovery Org")
    db_session.add(org)
    await db_session.flush()

    priv, pub_b64 = _gen_keypair()
    fingerprint = f"VEXPOS-{uuid.uuid4().hex}"
    device = Device(
        organization_id=org.id,
        name="POS-Seq-1",
        terminal_id=fingerprint,
        fingerprint=fingerprint,
        public_key=pub_b64,
        status=DeviceStatus.ACTIVE,
        last_sequence=10,
    )
    db_session.add(device)
    await db_session.commit()
    await db_session.refresh(device)

    # 1. Stale sequence (e.g. after DB restore where local seq reset to 1) -> 400 with structured recovery headers
    stale_payload = _sign_heartbeat(priv, str(device.id), fingerprint, sequence=1)
    resp_stale = await client.post(f"/api/v1/devices/{device.id}/heartbeat", json=stale_payload)
    assert resp_stale.status_code == 400
    assert "replay attack detected" in resp_stale.json()["detail"].lower()
    assert resp_stale.headers.get("x-iam-error-code") == "SEQUENCE_OUT_OF_SYNC"
    assert resp_stale.headers.get("x-iam-last-sequence") == "10"
    assert resp_stale.headers.get("x-iam-next-sequence") == "11"

    # 2. Equal sequence (10) -> still rejected (replay protection preserved)
    equal_payload = _sign_heartbeat(priv, str(device.id), fingerprint, sequence=10)
    resp_equal = await client.post(f"/api/v1/devices/{device.id}/heartbeat", json=equal_payload)
    assert resp_equal.status_code == 400
    assert resp_equal.headers.get("x-iam-last-sequence") == "10"
    assert resp_equal.headers.get("x-iam-next-sequence") == "11"

    # 3. Reconciled next sequence (11) -> 200 OK with authoritative sequence fields
    next_seq = int(resp_stale.headers["x-iam-next-sequence"])
    ok_payload = _sign_heartbeat(priv, str(device.id), fingerprint, sequence=next_seq)
    resp_ok = await client.post(f"/api/v1/devices/{device.id}/heartbeat", json=ok_payload)
    assert resp_ok.status_code == 200
    body = resp_ok.json()
    assert body["is_valid"] is True
    assert body["last_sequence"] == 11
    assert body["next_expected_sequence"] == 12
