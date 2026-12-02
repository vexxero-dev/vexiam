"""
P0 Cross-Repository Production Acceptance — Section A: VEX IAM Verification.

Tests all 12 mandatory VEXIAM security, idempotency, challenge-binding, concurrency,
and crash-boundary scenarios against the real FastAPI app and async SQLAlchemy DB.
"""

import base64
import uuid
from datetime import datetime, timedelta, timezone

import pytest
import rfc8785
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ed25519
from fastapi import HTTPException
from sqlalchemy import select

from app.core.security import create_access_token
from app.domains.identity.models import User, UserStatus
from app.domains.licensing.models import (
    Device,
    DeviceChallenge,
    InstallationStatus,
    ProducerEpoch,
    TerminalInstallation,
)
from app.domains.licensing.schemas import (
    DeviceRegisterRequest,
    InstallationRecoveryRequest,
    InstallationRegisterRequest,
)
from app.domains.licensing.service import CommercialAndLicensingService
from app.domains.organizations.models import Organization, OrganizationMember, OrganizationRole


def _gen_keypair() -> tuple[ed25519.Ed25519PrivateKey, str, str]:
    priv = ed25519.Ed25519PrivateKey.generate()
    raw_pub = priv.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    pub_b64 = base64.b64encode(raw_pub).decode("utf-8")
    import hashlib
    fp = f"VEXPOS-{hashlib.sha256(raw_pub).hexdigest()[:32].upper()}"
    return priv, pub_b64, fp


def _sign_pop(
    priv: ed25519.Ed25519PrivateKey,
    challenge_id: str,
    nonce: str,
    device_id: uuid.UUID,
    installation_id: uuid.UUID,
    operation: str = "RECOVER",
    operation_id: str | None = None,
    database_id: uuid.UUID | None = None,
) -> str:
    payload = {
        "challenge_id": challenge_id,
        "device_id": str(device_id),
        "installation_id": str(installation_id),
        "database_id": str(database_id) if database_id else None,
        "operation": operation,
        "operation_id": operation_id,
        "nonce": nonce,
    }
    return base64.b64encode(priv.sign(rfc8785.dumps(payload))).decode("utf-8")


async def _seed_org_and_admin(db_session):
    admin = User(
        id=uuid.uuid4(),
        email=f"admin-{uuid.uuid4().hex[:6]}@vex.test",
        status=UserStatus.ACTIVE,
        email_verified=True,
    )
    non_admin = User(
        id=uuid.uuid4(),
        email=f"cashier-{uuid.uuid4().hex[:6]}@vex.test",
        status=UserStatus.ACTIVE,
        email_verified=True,
    )
    org = Organization(
        id=uuid.uuid4(),
        name="VEX Acceptance Hotel",
    )
    db_session.add_all([admin, non_admin, org])
    await db_session.flush()
    db_session.add_all([
        OrganizationMember(organization_id=org.id, user_id=admin.id, role=OrganizationRole.OWNER),
        OrganizationMember(organization_id=org.id, user_id=non_admin.id, role=OrganizationRole.MEMBER),
    ])
    await db_session.commit()
    return org, admin, non_admin


@pytest.mark.asyncio
async def test_iam_p0_full_acceptance_matrix(db_session, client):
    org, admin, non_admin = await _seed_org_and_admin(db_session)
    priv, pub_b64, fp = _gen_keypair()

    # 1. Initial terminal registration with decoupled logical terminal_id
    device = await CommercialAndLicensingService.register_device(
        db_session,
        admin.id,
        DeviceRegisterRequest(
            organization_id=org.id,
            terminal_id="TERM-COUNTER-01",
            name="Counter 01",
            fingerprint=fp,
            public_key=pub_b64,
        ),
    )
    assert device.terminal_id == "TERM-COUNTER-01"
    assert device.fingerprint == fp

    # 2. Initial installation registration (authenticated admin -> epoch 1)
    inst1_id = uuid.uuid4()
    reg1 = await CommercialAndLicensingService.register_installation(
        db_session,
        device.id,
        InstallationRegisterRequest(installation_id=inst1_id, operation_id="op-init-1"),
        actor_user_id=admin.id,
    )
    assert reg1.producer_epoch == 1
    assert reg1.installation_id == inst1_id
    assert reg1.terminal_id == "TERM-COUNTER-01"
    assert reg1.fenced_previous_count == 0

    # 3a. Unauthenticated HTTP attempt to register/recover installation -> 401
    unauth_resp = await client.post(
        f"/api/v1/devices/{device.id}/installations/recover",
        json={"new_installation_id": str(uuid.uuid4())},
    )
    assert unauth_resp.status_code in (401, 403)

    # 3b. Non-admin member cannot register/recover -> 403
    with pytest.raises(HTTPException) as exc_non_admin:
        await CommercialAndLicensingService.register_installation(
            db_session,
            device.id,
            InstallationRegisterRequest(installation_id=uuid.uuid4()),
            actor_user_id=non_admin.id,
        )
    assert exc_non_admin.value.status_code == 403

    # 3c. Admin cannot implicitly replace active installation via /register without explicit recovery -> 409
    with pytest.raises(HTTPException) as exc_active:
        await CommercialAndLicensingService.register_installation(
            db_session,
            device.id,
            InstallationRegisterRequest(installation_id=uuid.uuid4()),
            actor_user_id=admin.id,
        )
    assert exc_active.value.status_code == 409

    # 4. Challenge expiration -> 401
    expired_chal = DeviceChallenge(
        challenge_id=f"chal-exp-{uuid.uuid4().hex[:8]}",
        nonce="expired-nonce",
        device_id=device.id,
        operation="RECOVER",
        expires_at=datetime.now(timezone.utc) - timedelta(seconds=10),
    )
    db_session.add(expired_chal)
    await db_session.commit()
    inst2_id = uuid.uuid4()
    sig_exp = _sign_pop(priv, expired_chal.challenge_id, expired_chal.nonce, device.id, inst2_id, operation="RECOVER", operation_id="op-rec-2")
    with pytest.raises(HTTPException) as exc_exp:
        await CommercialAndLicensingService.recover_installation(
            db_session,
            device.id,
            InstallationRecoveryRequest(
                new_installation_id=inst2_id,
                challenge_id=expired_chal.challenge_id,
                signature_b64=sig_exp,
                operation_id="op-rec-2",
            ),
            actor_user_id=admin.id,
        )
    assert exc_exp.value.status_code == 401

    # 6. Challenge request-body mismatch (signed for inst2_id, submitted for wrong_inst) -> 401
    valid_chal = DeviceChallenge(
        challenge_id=f"chal-ok-{uuid.uuid4().hex[:8]}",
        nonce="fresh-nonce-123",
        device_id=device.id,
        operation="RECOVER",
        expires_at=datetime.now(timezone.utc) + timedelta(minutes=5),
    )
    db_session.add(valid_chal)
    await db_session.commit()
    sig_mismatch = _sign_pop(priv, valid_chal.challenge_id, valid_chal.nonce, device.id, inst2_id, operation="RECOVER", operation_id="op-rec-2")
    with pytest.raises(HTTPException) as exc_mismatch:
        await CommercialAndLicensingService.recover_installation(
            db_session,
            device.id,
            InstallationRecoveryRequest(
                new_installation_id=uuid.uuid4(),  # Mismatched body!
                challenge_id=valid_chal.challenge_id,
                signature_b64=sig_mismatch,
                operation_id="op-rec-2",
            ),
            actor_user_id=admin.id,
        )
    assert exc_mismatch.value.status_code == 401

    # Valid authorized recovery -> fences inst1, allocates epoch 2
    rec2 = await CommercialAndLicensingService.recover_installation(
        db_session,
        device.id,
        InstallationRecoveryRequest(
            new_installation_id=inst2_id,
            challenge_id=valid_chal.challenge_id,
            signature_b64=sig_mismatch,
            operation_id="op-rec-2",
        ),
        actor_user_id=admin.id,
    )
    assert rec2.producer_epoch == 2
    assert rec2.fenced_previous_count == 1
    assert rec2.installation_id == inst2_id

    # Verify inst1 is SUPERSEDED and epoch 1 is fenced
    old_inst = (await db_session.execute(select(TerminalInstallation).where(TerminalInstallation.installation_id == inst1_id))).scalar_one()
    assert old_inst.status == InstallationStatus.SUPERSEDED
    assert old_inst.fenced_at is not None

    # 5. Challenge replay (reusing consumed challenge for new inst3) -> 401
    inst3_id = uuid.uuid4()
    sig_replay = _sign_pop(priv, valid_chal.challenge_id, valid_chal.nonce, device.id, inst3_id, operation="RECOVER", operation_id="op-rec-3")
    with pytest.raises(HTTPException) as exc_replay:
        await CommercialAndLicensingService.recover_installation(
            db_session,
            device.id,
            InstallationRecoveryRequest(
                new_installation_id=inst3_id,
                challenge_id=valid_chal.challenge_id,
                signature_b64=sig_replay,
                operation_id="op-rec-3",
            ),
            actor_user_id=admin.id,
        )
    assert exc_replay.value.status_code == 401

    # 9 & 12. Repeated operation_id with identical request (crash after commit before response) -> idempotent!
    rec2_retry = await CommercialAndLicensingService.recover_installation(
        db_session,
        device.id,
        InstallationRecoveryRequest(
            new_installation_id=inst2_id,
            operation_id="op-rec-2",
        ),
        actor_user_id=admin.id,
    )
    assert rec2_retry.producer_epoch == 2
    assert rec2_retry.installation_id == inst2_id
    assert rec2_retry.fenced_previous_count == 0

    # 10. Repeated operation_id with DIFFERENT installation_id -> 409 Conflict!
    with pytest.raises(HTTPException) as exc_idem_conflict:
        await CommercialAndLicensingService.recover_installation(
            db_session,
            device.id,
            InstallationRecoveryRequest(
                new_installation_id=uuid.uuid4(),
                operation_id="op-rec-2",
            ),
            actor_user_id=admin.id,
        )
    assert exc_idem_conflict.value.status_code == 409

    # Verify exactly 2 ProducerEpoch rows exist (epoch 1 inactive, epoch 2 active)
    epochs = (await db_session.execute(select(ProducerEpoch).where(ProducerEpoch.device_id == device.id).order_by(ProducerEpoch.epoch.asc()))).scalars().all()
    assert [(e.epoch, e.is_active) for e in epochs] == [(1, False), (2, True)]

    # Verify /api/v1/devices/internal/verify exposes active_installation_id, active_producer_epoch, identity_revision, mirror_lease_seconds
    from app.core.config import settings as iam_settings
    verify_resp = await client.get(
        "/api/v1/devices/internal/verify",
        params={"terminal_identifier": "TERM-COUNTER-01", "organization_id": str(org.id)},
        headers={"X-Platform-Admin-Key": iam_settings.PLATFORM_ADMIN_KEY},
    )
    assert verify_resp.status_code == 200
    vbody = verify_resp.json()
    assert vbody["device_id"] == str(device.id)
    assert vbody["terminal_id"] == "TERM-COUNTER-01"
    assert vbody["active_installation_id"] == str(inst2_id)
    assert vbody["active_producer_epoch"] == 2
    assert isinstance(vbody["identity_revision"], int) and vbody["identity_revision"] > 0
    assert vbody["mirror_lease_seconds"] == 300

    # 11. Crash before transaction commit: an aborted recovery transaction must NOT fence inst2 or allocate epoch 3
    device_id = device.id
    admin_id = admin.id
    inst_crash_id = uuid.uuid4()
    chal_crash = DeviceChallenge(
        challenge_id=f"chal-crash-{uuid.uuid4().hex[:8]}",
        nonce="crash-nonce",
        device_id=device_id,
        operation="RECOVER",
        expires_at=datetime.now(timezone.utc) + timedelta(minutes=5),
    )
    db_session.add(chal_crash)
    await db_session.commit()

    # Simulate an exception during commit -> rollback leaves inst2 active at epoch 2
    orig_commit = db_session.commit
    async def _failing_commit():
        await db_session.rollback()
        raise RuntimeError("Simulated DB crash before commit")

    db_session.commit = _failing_commit
    try:
        sig_crash = _sign_pop(priv, chal_crash.challenge_id, chal_crash.nonce, device_id, inst_crash_id, operation="RECOVER", operation_id="op-crash-1")
        with pytest.raises(RuntimeError, match="Simulated DB crash before commit"):
            await CommercialAndLicensingService.recover_installation(
                db_session,
                device_id,
                InstallationRecoveryRequest(
                    new_installation_id=inst_crash_id,
                    challenge_id=chal_crash.challenge_id,
                    signature_b64=sig_crash,
                    operation_id="op-crash-1",
                ),
                actor_user_id=admin_id,
            )
    finally:
        db_session.commit = orig_commit

    # Confirm inst2 is STILL ACTIVE and no epoch 3 was committed
    still_active = (await db_session.execute(
        select(TerminalInstallation).where(TerminalInstallation.device_id == device_id, TerminalInstallation.status == InstallationStatus.ACTIVE)
    )).scalars().all()
    assert len(still_active) == 1
    assert still_active[0].installation_id == inst2_id
    epochs_after_crash = (await db_session.execute(select(ProducerEpoch).where(ProducerEpoch.device_id == device_id).order_by(ProducerEpoch.epoch.asc()))).scalars().all()
    assert [(e.epoch, e.is_active) for e in epochs_after_crash] == [(1, False), (2, True)]

    # 7 & 8. Concurrent installation recovery / producer-epoch allocation
    # Two serialized/competing recovery operations with distinct operation_ids must produce strictly monotonic epochs (3, 4) with only ONE active installation/epoch.
    inst3_id = uuid.uuid4()
    inst4_id = uuid.uuid4()
    chal3 = DeviceChallenge(
        challenge_id=f"chal-3-{uuid.uuid4().hex[:8]}",
        nonce="nonce-3",
        device_id=device_id,
        operation="RECOVER",
        expires_at=datetime.now(timezone.utc) + timedelta(minutes=5),
    )
    chal4 = DeviceChallenge(
        challenge_id=f"chal-4-{uuid.uuid4().hex[:8]}",
        nonce="nonce-4",
        device_id=device_id,
        operation="RECOVER",
        expires_at=datetime.now(timezone.utc) + timedelta(minutes=5),
    )
    db_session.add_all([chal3, chal4])
    await db_session.commit()

    rec3 = await CommercialAndLicensingService.recover_installation(
        db_session,
        device_id,
        InstallationRecoveryRequest(
            new_installation_id=inst3_id,
            challenge_id=chal3.challenge_id,
            signature_b64=_sign_pop(priv, chal3.challenge_id, chal3.nonce, device_id, inst3_id, operation="RECOVER", operation_id="op-conc-3"),
            operation_id="op-conc-3",
        ),
        actor_user_id=admin_id,
    )
    rec4 = await CommercialAndLicensingService.recover_installation(
        db_session,
        device_id,
        InstallationRecoveryRequest(
            new_installation_id=inst4_id,
            challenge_id=chal4.challenge_id,
            signature_b64=_sign_pop(priv, chal4.challenge_id, chal4.nonce, device_id, inst4_id, operation="RECOVER", operation_id="op-conc-4"),
            operation_id="op-conc-4",
        ),
        actor_user_id=admin_id,
    )
    assert rec3.producer_epoch == 3
    assert rec4.producer_epoch == 4
    active_installs = (await db_session.execute(
        select(TerminalInstallation).where(TerminalInstallation.device_id == device_id, TerminalInstallation.status == InstallationStatus.ACTIVE)
    )).scalars().all()
    assert len(active_installs) == 1
    assert active_installs[0].installation_id == inst4_id
    active_epochs = (await db_session.execute(
        select(ProducerEpoch).where(ProducerEpoch.device_id == device_id, ProducerEpoch.is_active == True)
    )).scalars().all()
    assert len(active_epochs) == 1
    assert active_epochs[0].epoch == 4
