import uuid
from datetime import datetime
from pydantic import BaseModel, Field, ConfigDict
from typing import Optional, Any
from app.domains.subscriptions.models import OwnerType, SubscriptionStatus
from app.domains.licensing.models import (
    DeviceStatus,
    LicenseStatus,
    AllocationStatus,
    AllocationReleaseReason,
)


# Subscription Schemas
class PlanCreateRequest(BaseModel):
    application_id: uuid.UUID
    code: str = Field(..., min_length=2, max_length=50)
    name: str = Field(..., min_length=2, max_length=100)
    description: Optional[str] = None
    user_seats: int = Field(default=1, ge=1)
    device_seats: int = Field(default=0, ge=0)


class PlanResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    application_id: uuid.UUID
    code: str
    name: str
    description: Optional[str] = None
    user_seats: int
    device_seats: int
    created_at: datetime


class SubscriptionCreateRequest(BaseModel):
    plan_id: uuid.UUID
    owner_type: OwnerType
    organization_id: Optional[uuid.UUID] = None
    user_id: Optional[uuid.UUID] = None


class SubscriptionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    plan_id: uuid.UUID
    owner_type: OwnerType
    organization_id: Optional[uuid.UUID] = None
    user_id: Optional[uuid.UUID] = None
    status: SubscriptionStatus
    expires_at: Optional[datetime] = None
    created_at: datetime
    plan: Optional[PlanResponse] = None


class EntitlementsResponse(BaseModel):
    application_code: str
    organization_id: uuid.UUID
    location_id: Optional[uuid.UUID] = None
    plan_tier: str
    max_terminals: int
    active_terminals: int
    available_terminals: int
    entitlements: list[str] = Field(default_factory=list)
    status: str
    message: Optional[str] = None


# Device & Licensing Schemas
# Device Challenge & Registration Schemas
class DeviceChallengeResponse(BaseModel):
    challenge_id: str
    nonce: str
    expires_at: datetime


class TimeRevalidationChallengeRequest(BaseModel):
    device_id: uuid.UUID
    fingerprint: str
    terminal_id: str


class TimeRevalidationChallengeResponse(BaseModel):
    challenge_id: str
    nonce: str
    expires_at: datetime


class TimeRevalidationVerifyRequest(BaseModel):
    challenge_id: str
    device_id: uuid.UUID
    fingerprint: str
    terminal_id: str
    signature_b64: str = Field(..., description="Device signature over canonical challenge verification payload")


class TimeRevalidationSignedResponse(BaseModel):
    signed_payload: dict
    signature_b64: str
    signing_key_id: str
    status: str
    message: str


class HeartbeatPayload(BaseModel):
    device_id: str
    fingerprint: str
    sequence: int = Field(..., ge=1, description="Monotonically increasing request sequence number")
    timestamp: int = Field(..., description="Unix epoch timestamp in seconds")
    application_id: Optional[str] = None
    installation_id: Optional[str] = None
    credential_id: Optional[str] = None
    producer_epoch: Optional[int] = None
    hardware_fingerprint: Optional[str] = None


class MachineHeartbeatRequest(BaseModel):
    canonical_request: HeartbeatPayload
    signature_b64: str = Field(..., description="Device Ed25519 signature over canonical RFC 8785 JSON of canonical_request")


class DeviceRegisterRequest(BaseModel):
    organization_id: uuid.UUID
    location_id: Optional[uuid.UUID] = Field(None, description="Optional location scope")
    terminal_id: Optional[str] = Field(None, min_length=4, max_length=128, description="Optional decoupled logical terminal identifier")
    name: str = Field(..., min_length=2, max_length=100)
    fingerprint: str = Field(..., min_length=8, max_length=128)
    hardware_fingerprint: Optional[str] = Field(None, min_length=8, max_length=128, description="Optional physical hardware matching signal (non-auth)")
    installation_id: Optional[str] = Field(None, max_length=64, description="Optional local installation UUID")
    public_key: str = Field(..., min_length=10, description="Device's Ed25519 public key (Base64)")
    challenge_id: Optional[str] = Field(None, description="One-time challenge ID from /devices/challenge")
    signature_b64: Optional[str] = Field(None, description="Ed25519 signature over canonical challenge payload")


class DeviceReassignRequest(BaseModel):
    target_location_id: Optional[uuid.UUID] = Field(
        ...,
        description="Target location UUID, or explicit JSON null to unassign device to organization scope. Field must not be omitted."
    )


class DeviceReassignResponse(BaseModel):
    device_id: uuid.UUID
    organization_id: uuid.UUID
    old_location_id: Optional[uuid.UUID]
    new_location_id: Optional[uuid.UUID]
    revoked_licenses_count: int
    reassigned_at: datetime
    message: str


class DeviceLicenseSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    application_id: uuid.UUID
    current_subscription_id: Optional[uuid.UUID] = None
    status: LicenseStatus
    expires_at: datetime
    issued_at: datetime


class DeviceLicenseAllocationSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    device_license_id: uuid.UUID
    subscription_id: uuid.UUID
    allocation_status: AllocationStatus
    allocated_at: datetime
    released_at: Optional[datetime] = None
    release_reason: Optional[AllocationReleaseReason] = None


class SubscriptionAllocationProvenance(BaseModel):
    subscription_id: uuid.UUID
    plan_code: str
    plan_name: str
    allocated_seats: int
    total_seats: int
    expires_at: Optional[datetime] = None
    created_at: datetime


class LicensingAdminDashboardResponse(BaseModel):
    organization_id: uuid.UUID
    organization_name: str
    application_code: str
    total_pooled_capacity: int
    active_device_licenses_count: int
    available_seats: int
    utilization_percentage: float
    subscriptions: list[SubscriptionAllocationProvenance] = Field(default_factory=list)
    recent_allocations: list[DeviceLicenseAllocationSummary] = Field(default_factory=list)



class DeviceResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    device_id: Optional[uuid.UUID] = None  # Alias for backward-compatible client SDKs
    organization_id: uuid.UUID
    location_id: Optional[uuid.UUID] = None
    name: str
    fingerprint: str
    hardware_fingerprint: Optional[str] = None
    status: DeviceStatus
    sync_enabled: bool = False
    menu_mode: Optional[str] = None  # Explicit terminal configuration (or None if inheriting location default)
    effective_menu_mode: str = "LOCAL"  # Authoritatively resolved mode against location policy
    last_heartbeat_at: Optional[datetime] = None
    created_at: datetime
    licenses: list[DeviceLicenseSummary] = Field(default_factory=list)

    def model_post_init(self, __context: Any) -> None:
        if self.device_id is None:
            self.device_id = self.id


class LicenseIssueRequest(BaseModel):
    device_id: uuid.UUID
    application_id: Optional[str] = None  # Accepts UUID string or application code (e.g., 'VEX-POS' / 'vexxero-pos')
    installation_id: Optional[str] = None  # Persistent software installation identifier
    client_code: Optional[str] = None  # Authorized client code (e.g. 'VEX-POS-WINDOWS')
    is_recovery: bool = False  # When True, refuses to restore revoked/expired licenses or allocate a new seat



class DeviceHeartbeatRequest(BaseModel):
    fingerprint: str = Field(..., min_length=8, max_length=128)
    application_id: Optional[str] = None


class DeviceHeartbeatResponse(BaseModel):
    device_id: uuid.UUID
    device_status: DeviceStatus
    license_status: LicenseStatus
    organization_id: Optional[uuid.UUID] = None
    organization_name: Optional[str] = None
    product_name: Optional[str] = None
    is_valid: bool
    sync_entitled: bool = False
    sync_enabled: bool = False
    menu_mode: Optional[str] = None
    effective_menu_mode: str = "LOCAL"
    installation_id: Optional[uuid.UUID] = None
    producer_epoch: Optional[int] = None
    installation_status: Optional[str] = None
    last_sequence: Optional[int] = None
    next_expected_sequence: Optional[int] = None
    message: str
    license: Optional["LicenseResponse"] = None


class InstallationRegisterRequest(BaseModel):
    installation_id: uuid.UUID
    database_id: Optional[uuid.UUID] = None
    credential_id: Optional[uuid.UUID] = None
    challenge_id: Optional[str] = None
    signature_b64: Optional[str] = None
    operation_id: Optional[str] = Field(None, max_length=64)
    replace_active: bool = False
    reason: str = Field(default="INSTALLATION_REGISTRATION", max_length=256)


class InstallationRecoveryRequest(BaseModel):
    new_installation_id: uuid.UUID
    database_id: Optional[uuid.UUID] = None
    credential_id: Optional[uuid.UUID] = None
    challenge_id: Optional[str] = None
    signature_b64: Optional[str] = None
    operation_id: Optional[str] = Field(None, max_length=64)
    reason: str = Field(default="INSTALLATION_RECOVERY", max_length=256)


class InstallationRegisterResponse(BaseModel):
    device_id: uuid.UUID
    terminal_id: str
    installation_id: uuid.UUID
    producer_epoch: int
    status: str
    fenced_previous_count: int = 0
    operation_id: Optional[str] = None
    recovery_state: str = "COMPLETED"


class DeviceInternalVerificationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    device_id: uuid.UUID
    terminal_id: Optional[str] = None
    organization_id: uuid.UUID
    location_id: Optional[uuid.UUID] = None
    fingerprint: str
    name: str
    public_key: str
    credential_id: Optional[uuid.UUID] = None
    credential_version: Optional[int] = None
    key_fingerprint: Optional[str] = None
    credential_status: Optional[str] = None
    active_installation_id: Optional[uuid.UUID] = None
    active_producer_epoch: Optional[int] = None
    identity_revision: int = 1
    mirror_lease_seconds: int = 300
    status: DeviceStatus
    is_valid: bool
    sync_entitled: bool = True
    sync_enabled: bool = False
    menu_mode: Optional[str] = None
    effective_menu_mode: str = "LOCAL"


class PosSyncActivationRequest(BaseModel):
    challenge_id: Optional[str] = Field(None, description="Cryptographic challenge ID if proof-of-possession is required")
    signature_b64: Optional[str] = Field(None, description="Ed25519 signature of client challenge or activation payload")
    application_code: str = Field("VEX-POS", description="Target application code to activate sync for")


class PosSyncTicketPayload(BaseModel):
    ticket_id: str
    organization_id: str
    location_id: Optional[str] = None
    device_id: str
    terminal_identifier: str
    public_key: str
    application_code: str
    issued_at: int
    expires_at: int
    sync_endpoint: str
    signing_key_id: str


class PosSyncActivationResponse(BaseModel):
    device_id: uuid.UUID
    organization_id: uuid.UUID
    location_id: Optional[uuid.UUID] = None
    status: DeviceStatus
    sync_endpoint: str
    ticket_payload: PosSyncTicketPayload
    signed_ticket: str  # RFC 8785 canonical JSON string
    signature_b64: str  # IAM Ed25519 signature
    signing_key_id: str
    expires_at: datetime
    message: str



class LicenseResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    device_license_id: Optional[uuid.UUID] = None  # Spec alias for id
    device_id: uuid.UUID
    application_id: uuid.UUID
    installation_id: Optional[uuid.UUID] = None
    subscription_id: Optional[uuid.UUID] = None
    organization_id: Optional[uuid.UUID] = None
    organization_name: Optional[str] = None
    product_name: Optional[str] = None
    signed_payload: str
    signature: str
    status: LicenseStatus
    expires_at: datetime
    issued_at: datetime

    # Backward-compatible envelope fields for POS clients expecting IAMLicenseActivationResponse
    is_valid: bool = True
    device_status: str = "ACTIVE"
    license_status: str = "ACTIVE"
    license: Optional[dict] = None

    def model_post_init(self, __context: Any) -> None:
        if self.device_license_id is None:
            self.device_license_id = self.id
        if self.license is None:
            self.license = {
                "license_version": 1,
                "issued_at": int(self.issued_at.timestamp()),
                "expires_at": int(self.expires_at.timestamp()),
                "offline_grace_until": int(self.expires_at.timestamp()),
                "key_id": "iam-ed25519-primary",
                "signed_payload": self.signed_payload,
                "signature": self.signature,
            }


class OfflineLicensePayload(BaseModel):
    license_id: str
    lease_id: Optional[str] = None
    device_id: str
    terminal_id: Optional[str] = None
    installation_id: Optional[str] = None
    device_public_key_hash: Optional[str] = None
    organization_id: str
    subscription_id: Optional[str] = None
    organization_name: Optional[str] = None
    application_code: str
    product_name: Optional[str] = None
    fingerprint: str
    lease_sequence: Optional[int] = None
    issued_at: int
    expires_at: int
    offline_grace_until: Optional[int] = None
    grace_period_days: int
    entitlements: list[str] = Field(default_factory=list)


class BoundChallengeRequest(BaseModel):
    operation: str = Field(..., pattern="^(ROTATE|RECOVER)$")
    new_public_key: str = Field(..., min_length=10)


class BoundChallengeResponse(BaseModel):
    challenge_id: str
    nonce: str
    device_id: uuid.UUID
    organization_id: uuid.UUID
    operation: str
    expires_at: datetime


class CredentialReplaceRequest(BaseModel):
    new_public_key: str = Field(..., min_length=10)
    challenge_id: str = Field(..., min_length=8)
    signature_b64: str = Field(..., min_length=10)
    reason: Optional[str] = Field(None, max_length=256)
    hardware_fingerprint: Optional[str] = Field(None, max_length=128)
    new_installation_id: Optional[str] = Field(None, max_length=64)
    database_id: Optional[str] = Field(None, max_length=64)
    operation_id: Optional[str] = Field(None, max_length=64)


class RevokeActionRequest(BaseModel):
    reason: Optional[str] = Field(None, max_length=256)


class CredentialLifecycleResponse(BaseModel):
    device_id: uuid.UUID
    terminal_id: str
    credential_id: Optional[uuid.UUID] = None
    credential_version: Optional[int] = None
    key_fingerprint: Optional[str] = None
    credential_status: Optional[str] = None
    device_status: str
    installation_replacement_authorized: bool = False
    installation_id: Optional[str] = None
    producer_epoch: Optional[int] = None
    audit_id: uuid.UUID
