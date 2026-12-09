import uuid
from datetime import datetime, timezone
from fastapi import APIRouter, Depends, Query, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, and_, or_, func
from sqlalchemy.orm import selectinload
from typing import Optional
from app.core.database import get_db
from app.core.dependencies import get_current_user, require_platform_admin, require_verified_user
from app.domains.identity.models import User
from app.domains.licensing.models import Device, DeviceStatus
from app.domains.locations.models import Location, LocationStatus
from app.domains.subscriptions.models import Subscription, Plan, SubscriptionStatus
from app.domains.applications.models import Application
from app.domains.licensing.schemas import (
    PlanCreateRequest,
    PlanResponse,
    SubscriptionCreateRequest,
    SubscriptionResponse,
    DeviceChallengeResponse,
    TimeRevalidationChallengeRequest,
    TimeRevalidationChallengeResponse,
    TimeRevalidationVerifyRequest,
    TimeRevalidationSignedResponse,
    DeviceRegisterRequest,
    DeviceReassignRequest,
    DeviceReassignResponse,
    DeviceResponse,
    DeviceHeartbeatRequest,
    MachineHeartbeatRequest,
    DeviceHeartbeatResponse,
    DeviceInternalVerificationResponse,
    BoundChallengeRequest,
    BoundChallengeResponse,
    CredentialReplaceRequest,
    RevokeActionRequest,
    CredentialLifecycleResponse,
    LicenseIssueRequest,
    LicenseResponse,
    EntitlementsResponse,
    LicensingAdminDashboardResponse,
    PosSyncActivationRequest,
    PosSyncActivationResponse,
)
from app.domains.licensing.service import CommercialAndLicensingService

router = APIRouter(tags=["Subscriptions & Device Licensing"])


# Proof of Possession Device Challenge
@router.get(
    "/admin/licensing/dashboard",
    response_model=LicensingAdminDashboardResponse,
    summary="Admin dashboard for pooled capacity, subscription allocation provenance, and audit logs (Platform Admin only)",
)
async def get_admin_licensing_dashboard(
    organization_id: uuid.UUID = Query(..., description="Organization identifier"),
    application_code: str = Query("VEX-POS", description="Application code (default: VEX-POS)"),
    _admin: bool = Depends(require_platform_admin),
    db: AsyncSession = Depends(get_db),
):
    return await CommercialAndLicensingService.get_admin_licensing_dashboard(
        db,
        organization_id=organization_id,
        application_code=application_code,
    )


@router.get(
    "/licenses/entitlements",
    response_model=EntitlementsResponse,
    summary="Query authoritative terminal seats quota and active POS entitlements for an organization",
)
async def get_entitlements(
    organization_id: uuid.UUID = Query(..., description="Organization / tenant identifier"),
    location_id: Optional[uuid.UUID] = Query(None, description="Optional target location scope"),
    application_code: str = Query("VEX-POS", description="Application code (default: VEX-POS)"),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await CommercialAndLicensingService.get_entitlements(
        db,
        actor_user_id=current_user.id,
        organization_id=organization_id,
        location_id=location_id,
        application_code=application_code,
    )


# Proof of Possession Device Challenge
@router.post(
    "/devices/challenge",
    response_model=DeviceChallengeResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Issue a one-time cryptographic challenge nonce for proof-of-possession device registration",
)
async def create_device_challenge(
    db: AsyncSession = Depends(get_db),
):
    return await CommercialAndLicensingService.create_device_challenge(db)


@router.post(
    "/devices/time-challenge",
    response_model=TimeRevalidationChallengeResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Issue a one-time cryptographic challenge nonce for device time revalidation",
)
async def create_time_challenge(
    req: TimeRevalidationChallengeRequest,
    db: AsyncSession = Depends(get_db),
):
    chal = await CommercialAndLicensingService.create_time_revalidation_challenge(
        db, device_id=req.device_id, fingerprint=req.fingerprint, terminal_id=req.terminal_id
    )
    return TimeRevalidationChallengeResponse(
        challenge_id=chal.challenge_id,
        nonce=chal.nonce,
        expires_at=chal.expires_at,
    )


@router.post(
    "/devices/time-revalidate",
    response_model=TimeRevalidationSignedResponse,
    summary="Verify device proof-of-possession over challenge and issue authoritative IAM-signed timestamp",
)
async def verify_time_challenge(
    req: TimeRevalidationVerifyRequest,
    db: AsyncSession = Depends(get_db),
):
    return await CommercialAndLicensingService.verify_time_revalidation_challenge(
        db,
        challenge_id=req.challenge_id,
        device_id=req.device_id,
        fingerprint=req.fingerprint,
        terminal_id=req.terminal_id,
        signature_b64=req.signature_b64,
    )


# Plans & Subscriptions
@router.get(
    "/plans",
    response_model=list[PlanResponse],
    summary="List all available subscription plans",
)
async def list_plans(
    db: AsyncSession = Depends(get_db),
):
    return await CommercialAndLicensingService.list_plans(db)


@router.get(
    "/organizations/{org_id}/subscriptions",
    response_model=list[SubscriptionResponse],
    summary="List subscriptions for an organization",
)
async def list_org_subscriptions(
    org_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await CommercialAndLicensingService.list_organization_subscriptions(db, org_id)


@router.get(
    "/organizations/{org_id}/devices",
    response_model=list[DeviceResponse],
    summary="List registered devices for an organization",
)
async def list_org_devices(
    org_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await CommercialAndLicensingService.list_organization_devices(db, org_id)


@router.post(
    "/plans",
    response_model=PlanResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a subscription tier plan",
)
async def create_plan(
    req: PlanCreateRequest,
    _admin: bool = Depends(require_platform_admin),
    db: AsyncSession = Depends(get_db),
):
    return await CommercialAndLicensingService.create_plan(db, req)


@router.post(
    "/subscriptions",
    response_model=SubscriptionResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create/Purchase an application subscription for an individual or organization",
)
async def create_subscription(
    req: SubscriptionCreateRequest,
    current_user: User = Depends(require_verified_user),
    db: AsyncSession = Depends(get_db),
):
    return await CommercialAndLicensingService.create_subscription(db, current_user.id, req)


# Devices & Licensing
@router.post(
    "/devices/register",
    response_model=DeviceResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Register a physical hardware device/terminal with its public key and fingerprint",
)
async def register_device(
    req: DeviceRegisterRequest,
    current_user: User = Depends(require_verified_user),
    db: AsyncSession = Depends(get_db),
):
    return await CommercialAndLicensingService.register_device(
        db, current_user.id, req
    )


@router.post(
    "/licenses/activate",
    response_model=LicenseResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Activate and issue an Ed25519-signed offline device license for an application",
)
async def activate_device_license(
    req: LicenseIssueRequest,
    current_user: User = Depends(require_verified_user),
    db: AsyncSession = Depends(get_db),
):
    return await CommercialAndLicensingService.issue_device_license(
        db, current_user.id, req
    )


@router.post(
    "/devices/{device_id}/reassign",
    response_model=DeviceReassignResponse,
    summary="Reassign device to a target location or unassign to organization scope",
)
async def reassign_device(
    device_id: uuid.UUID,
    req: DeviceReassignRequest,
    current_user: User = Depends(require_verified_user),
    db: AsyncSession = Depends(get_db),
):
    return await CommercialAndLicensingService.reassign_device(
        db, current_user.id, device_id, req
    )


@router.get(
    "/locations/{location_id}/devices",
    response_model=list[DeviceResponse],
    summary="List devices assigned to a specific location (Admin only)",
)
async def list_location_devices(
    location_id: uuid.UUID,
    current_user: User = Depends(require_verified_user),
    db: AsyncSession = Depends(get_db),
):
    # Verify location exists and caller has admin privileges in owning organization
    from app.domains.locations.models import Location
    from app.domains.organizations.models import OrganizationMember, OrganizationRole

    stmt_loc = select(Location).where(Location.id == location_id)
    res_loc = await db.execute(stmt_loc)
    loc = res_loc.scalar_one_or_none()
    if not loc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Location not found.",
        )

    stmt_actor = select(OrganizationMember).where(
        and_(
            OrganizationMember.organization_id == loc.organization_id,
            OrganizationMember.user_id == current_user.id,
        )
    )
    res_actor = await db.execute(stmt_actor)
    actor = res_actor.scalar_one_or_none()
    if not actor or actor.role not in [OrganizationRole.OWNER, OrganizationRole.ADMIN]:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only organization owners and administrators can view location device inventory.",
        )

    stmt_devs = (
        select(Device)
        .options(selectinload(Device.licenses))
        .where(
            and_(
                Device.organization_id == loc.organization_id,
                Device.location_id == location_id,
            )
        )
        .order_by(Device.created_at.asc())
    )
    res_devs = await db.execute(stmt_devs)
    return list(res_devs.scalars().all())


@router.post(
    "/devices/{device_id}/revoke",
    response_model=DeviceResponse,
    summary="Revoke a device terminal and all its active licenses",
)
async def revoke_device(
    device_id: uuid.UUID,
    current_user: User = Depends(require_verified_user),
    db: AsyncSession = Depends(get_db),
):
    return await CommercialAndLicensingService.revoke_device(
        db, current_user.id, device_id
    )


@router.delete(
    "/devices/{device_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a registered device terminal and free its quota",
)
async def delete_device(
    device_id: uuid.UUID,
    current_user: User = Depends(require_verified_user),
    db: AsyncSession = Depends(get_db),
):
    await CommercialAndLicensingService.delete_device(
        db, current_user.id, device_id
    )
    return None


@router.post(
    "/devices/{device_id}/heartbeat",
    response_model=DeviceHeartbeatResponse,
    summary="POS terminal heartbeat check-in to verify status and refresh offline license lease",
)
async def device_heartbeat(
    device_id: uuid.UUID,
    req: MachineHeartbeatRequest,
    db: AsyncSession = Depends(get_db),
):
    return await CommercialAndLicensingService.process_heartbeat(
        db, device_id, req
    )


@router.post(
    "/devices/{device_id}/installations/register",
    summary="Register terminal installation and allocate producer epoch (authenticated)",
)
async def register_terminal_installation(
    device_id: uuid.UUID,
    req: dict,
    current_user: User = Depends(require_verified_user),
    db: AsyncSession = Depends(get_db),
):
    from app.domains.licensing.schemas import InstallationRegisterRequest
    parsed = InstallationRegisterRequest.model_validate(req)
    return await CommercialAndLicensingService.register_installation(
        db, device_id, parsed, actor_user_id=current_user.id
    )


@router.post(
    "/devices/{device_id}/installations/recover",
    summary="Recover terminal with new installation_id and fence previous installations (authenticated)",
)
async def recover_terminal_installation(
    device_id: uuid.UUID,
    req: dict,
    current_user: User = Depends(require_verified_user),
    db: AsyncSession = Depends(get_db),
):
    from app.domains.licensing.schemas import InstallationRecoveryRequest
    parsed = InstallationRecoveryRequest.model_validate(req)
    return await CommercialAndLicensingService.recover_installation(
        db, device_id, parsed, actor_user_id=current_user.id
    )


# Internal Device Verification for VEX Ecosystem Gateways (e.g. VEXPOSCLOUD)
@router.get(
    "/devices/internal/verify",
    response_model=DeviceInternalVerificationResponse,
    summary="Internal ecosystem endpoint to verify device registration and retrieve public key",
)
async def internal_verify_device(
    organization_id: uuid.UUID = Query(..., description="Organization / tenant identifier"),
    terminal_identifier: str = Query(..., description="Logical terminal ID, hardware fingerprint, or device UUID"),
    _admin: bool = Depends(require_platform_admin),
    db: AsyncSession = Depends(get_db),
):
    """
    Direct Policy Decision Point query for downstream gateways (like Cloud Sync).
    Allows authentication lookup by logical terminal_id, hardware fingerprint, or device UUID without duplicate registration.
    """
    # Try parsing terminal_identifier as UUID if possible
    terminal_uuid = None
    try:
        terminal_uuid = uuid.UUID(terminal_identifier)
    except (ValueError, TypeError):
        pass

    conditions = [
        Device.terminal_id == terminal_identifier,
        Device.fingerprint == terminal_identifier,
    ]
    if terminal_uuid is not None:
        conditions.append(Device.id == terminal_uuid)

    stmt = select(Device).where(
        Device.organization_id == organization_id,
        or_(*conditions),
    )
    res = await db.execute(stmt)
    device = res.scalar_one_or_none()

    if not device:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Device '{terminal_identifier}' not found in organization '{organization_id}'.",
        )

    # Determine sync entitlement based on authoritative PDP check
    is_sync_entitled = await CommercialAndLicensingService.evaluate_sync_entitlement(
        db, organization_id, device
    )

    loc = None
    if device.location_id:
        stmt_loc = select(Location).where(Location.id == device.location_id)
        res_loc = await db.execute(stmt_loc)
        loc = res_loc.scalar_one_or_none()

    effective_mode = CommercialAndLicensingService.resolve_effective_terminal_mode(device, loc)

    from app.domains.licensing.models import (
        DeviceCredential,
        CredentialStatus,
        TerminalInstallation,
        InstallationStatus,
    )
    active_cred = (
        await db.execute(
            select(DeviceCredential).where(
                DeviceCredential.device_id == device.id,
                DeviceCredential.status == CredentialStatus.ACTIVE,
            )
        )
    ).scalar_one_or_none()

    active_inst = (
        await db.execute(
            select(TerminalInstallation)
            .where(
                TerminalInstallation.device_id == device.id,
                TerminalInstallation.status == InstallationStatus.ACTIVE,
            )
            .order_by(TerminalInstallation.current_epoch.desc())
        )
    ).scalars().first()

    # P0.8: Monotonic identity_revision increments whenever credential_version or active_producer_epoch advances
    cred_ver = active_cred.credential_version if active_cred else 1
    inst_epoch = active_inst.current_epoch if active_inst else 0
    identity_revision = int(cred_ver) * 1000 + int(inst_epoch)

    return DeviceInternalVerificationResponse(
        device_id=device.id,
        terminal_id=device.terminal_id or device.fingerprint,
        organization_id=device.organization_id,
        location_id=device.location_id,
        fingerprint=device.fingerprint,
        name=device.name,
        public_key=active_cred.public_key if active_cred else device.public_key,
        credential_id=active_cred.id if active_cred else None,
        credential_version=cred_ver,
        key_fingerprint=active_cred.key_fingerprint if active_cred else None,
        credential_status=active_cred.status.value if active_cred else "ACTIVE",
        active_installation_id=active_inst.installation_id if active_inst else None,
        active_producer_epoch=active_inst.current_epoch if active_inst else None,
        identity_revision=identity_revision,
        mirror_lease_seconds=300,
        status=device.status,
        is_valid=(device.status == DeviceStatus.ACTIVE),
        sync_entitled=is_sync_entitled,
        sync_enabled=device.sync_enabled,
        menu_mode=device.menu_mode,
        effective_menu_mode=effective_mode,
    )


@router.post(
    "/devices/{device_id}/sync-activate",
    response_model=PosSyncActivationResponse,
    status_code=status.HTTP_200_OK,
    summary="Activate POS cloud synchronization for a registered terminal device",
)
async def activate_device_sync(
    device_id: uuid.UUID,
    req: PosSyncActivationRequest,
    db: AsyncSession = Depends(get_db),
):
    """
    Authoritative IAM activation step for POS terminals.
    Ensures terminal is registered, active, location-assigned, and holds an active subscription
    before generating an Ed25519-signed sync ticket with the cloud sync gateway endpoint.
    """
    return await CommercialAndLicensingService.activate_device_sync(
        db, device_id, req
    )


@router.post(
    "/devices/{device_id}/sync-deactivate",
    status_code=status.HTTP_200_OK,
    summary="Deactivate/disable POS cloud synchronization for a registered terminal device",
)
async def deactivate_device_sync(
    device_id: uuid.UUID,
    current_user: User = Depends(require_verified_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Authoritative IAM step to disable cloud synchronization for a registered terminal device.
    """
    return await CommercialAndLicensingService.deactivate_device_sync(
        db, device_id, actor_user_id=current_user.id
    )


@router.post(
    "/devices/{device_id}/menu-mode",
    status_code=status.HTTP_200_OK,
    summary="Configure authoritative POS menu management mode (LOCAL or CLOUD)",
)
async def set_device_menu_mode(
    device_id: uuid.UUID,
    mode: str = Query(..., description="Target menu mode: 'LOCAL' or 'CLOUD'"),
    current_user: User = Depends(require_verified_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Authoritative IAM PDP endpoint to configure whether a terminal manages menus locally or acts as a cloud replica.
    """
    return await CommercialAndLicensingService.set_device_menu_mode(
        db, device_id, mode, actor_user_id=current_user.id
    )



@router.post(
    "/devices/{device_id}/challenge",
    response_model=BoundChallengeResponse,
    summary="Issue a bound one-time challenge for credential rotation or terminal recovery",
)
async def create_bound_device_challenge(
    device_id: uuid.UUID,
    req: BoundChallengeRequest,
    current_user: User = Depends(require_verified_user),
    db: AsyncSession = Depends(get_db),
):
    return await CommercialAndLicensingService.create_bound_device_challenge(
        db=db,
        actor_user_id=current_user.id,
        device_id=device_id,
        operation=req.operation,
        new_public_key=req.new_public_key,
    )


@router.post(
    "/devices/{device_id}/credentials/rotate",
    response_model=CredentialLifecycleResponse,
    summary="Rotate a terminal's active cryptographic credential without replacing installation",
)
async def rotate_terminal_credential(
    device_id: uuid.UUID,
    req: CredentialReplaceRequest,
    current_user: User = Depends(require_verified_user),
    db: AsyncSession = Depends(get_db),
):
    return await CommercialAndLicensingService.rotate_terminal_credential(
        db=db,
        actor_user_id=current_user.id,
        device_id=device_id,
        new_public_key=req.new_public_key,
        challenge_id=req.challenge_id,
        signature_b64=req.signature_b64,
        reason=req.reason,
        operation_id=req.operation_id,
    )


@router.post(
    "/devices/{device_id}/recover",
    response_model=CredentialLifecycleResponse,
    summary="Recover a logical terminal identity with a new credential and authorize installation replacement",
)
async def recover_terminal_identity(
    device_id: uuid.UUID,
    req: CredentialReplaceRequest,
    current_user: User = Depends(require_verified_user),
    db: AsyncSession = Depends(get_db),
):
    return await CommercialAndLicensingService.recover_terminal_identity(
        db=db,
        actor_user_id=current_user.id,
        device_id=device_id,
        new_public_key=req.new_public_key,
        challenge_id=req.challenge_id,
        signature_b64=req.signature_b64,
        reason=req.reason,
        hardware_fingerprint=req.hardware_fingerprint,
        new_installation_id=req.new_installation_id,
        database_id=req.database_id,
        operation_id=req.operation_id,
    )


@router.post(
    "/devices/{device_id}/credentials/{credential_id}/revoke",
    response_model=CredentialLifecycleResponse,
    summary="Revoke a specific terminal credential without revoking the logical terminal",
)
async def revoke_terminal_credential(
    device_id: uuid.UUID,
    credential_id: uuid.UUID,
    req: RevokeActionRequest,
    current_user: User = Depends(require_verified_user),
    db: AsyncSession = Depends(get_db),
):
    return await CommercialAndLicensingService.revoke_terminal_credential(
        db=db,
        actor_user_id=current_user.id,
        device_id=device_id,
        credential_id=credential_id,
        reason=req.reason,
    )


@router.post(
    "/devices/{device_id}/revoke-terminal",
    response_model=CredentialLifecycleResponse,
    summary="Revoke a logical terminal, its active credential, and its active license seats",
)
async def revoke_terminal(
    device_id: uuid.UUID,
    req: RevokeActionRequest,
    current_user: User = Depends(require_verified_user),
    db: AsyncSession = Depends(get_db),
):
    return await CommercialAndLicensingService.revoke_terminal(
        db=db,
        actor_user_id=current_user.id,
        device_id=device_id,
        reason=req.reason,
    )
