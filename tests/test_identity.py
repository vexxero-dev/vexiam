import pytest
from httpx import AsyncClient


@pytest.mark.asyncio
async def test_health_check(client: AsyncClient):
    res = await client.get("/health")
    assert res.status_code == 200
    assert res.json() == {"status": "healthy", "service": "VEX IAM"}


@pytest.mark.asyncio
async def test_jwks_endpoint(client: AsyncClient):
    res = await client.get("/.well-known/jwks.json")
    assert res.status_code == 200
    data = res.json()
    assert "keys" in data
    key = data["keys"][0]
    assert key["kty"] == "OKP"
    assert key["crv"] == "Ed25519"
    assert key["alg"] == "EdDSA"
    assert key["kid"] == "vex-iam-ed25519-v1"
    assert "x" in key
    assert len(key["x"]) > 20


@pytest.mark.asyncio
async def test_register_and_login(client: AsyncClient):
    # Register
    reg_payload = {
        "email": "cashier@vexxero.com",
        "password": "StrongPassword123!",
        "first_name": "Alex",
        "last_name": "Smith",
        "phone": "+1234567890",
    }
    reg_res = await client.post("/api/v1/auth/register", json=reg_payload)
    assert reg_res.status_code == 201, reg_res.text
    user_data = reg_res.json()
    assert user_data["email"] == "cashier@vexxero.com"
    assert user_data["profile"]["first_name"] == "Alex"

    # Login
    login_payload = {
        "email": "cashier@vexxero.com",
        "password": "StrongPassword123!",
    }
    login_res = await client.post("/api/v1/auth/login", json=login_payload)
    assert login_res.status_code == 200, login_res.text
    token_data = login_res.json()
    assert "access_token" in token_data
    assert "refresh_token" in token_data
    assert token_data["token_type"] == "bearer"
    assert token_data["user"]["email"] == "cashier@vexxero.com"

    refresh_token = token_data["refresh_token"]

    # Refresh token rotation
    refresh_res = await client.post("/api/v1/auth/refresh", json={"refresh_token": refresh_token})
    assert refresh_res.status_code == 200
    new_tokens = refresh_res.json()
    assert "access_token" in new_tokens
    assert "refresh_token" in new_tokens
    assert new_tokens["refresh_token"] != refresh_token

    # Replay of old refresh token MUST fail (Single-use rotation)
    replayed = await client.post("/api/v1/auth/refresh", json={"refresh_token": refresh_token})
    assert replayed.status_code == 401
    assert "revoked or already consumed" in replayed.json()["detail"].lower()

    # Logout and revocation
    logout_res = await client.post(
        "/api/v1/auth/logout",
        headers={"Authorization": f"Bearer {new_tokens['access_token']}"},
        json={"refresh_token": new_tokens["refresh_token"]},
    )
    assert logout_res.status_code == 200

    # Access token must now be rejected as revoked
    revoked_req = await client.get(
        "/api/v1/organizations",
        headers={"Authorization": f"Bearer {new_tokens['access_token']}"},
    )
    assert revoked_req.status_code == 401
    assert "token has been revoked" in revoked_req.json()["detail"].lower()



@pytest.mark.asyncio
async def test_email_verification_flow(client: AsyncClient):
    from app.core.security import create_email_verification_token
    import uuid

    # 1. Register a user
    email = f"verify_{uuid.uuid4().hex[:6]}@vexxero.com"
    reg_payload = {
        "email": email,
        "password": "Password123!",
        "first_name": "Test",
        "last_name": "User",
    }
    reg_res = await client.post("/api/v1/auth/register", json=reg_payload)
    assert reg_res.status_code == 201
    user_id = reg_res.json()["id"]
    assert reg_res.json()["email_verified"] is False
    assert reg_res.json()["status"] == "PENDING_VERIFICATION"

    # 2. Verify with valid token
    token = create_email_verification_token(user_id, email)
    verify_res = await client.post("/api/v1/auth/verify-email", json={"token": token})
    assert verify_res.status_code == 200
    assert verify_res.json()["email_verified"] is True
    assert verify_res.json()["status"] == "ACTIVE"


@pytest.mark.asyncio
async def test_forgot_and_reset_password_flow(client: AsyncClient, mocker):
    from app.core.security import create_password_reset_token, create_email_verification_token
    import uuid

    # 1. Register a user
    email = f"reset_{uuid.uuid4().hex[:6]}@vexxero.com"
    reg_res = await client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "password": "OldPassword123!",
            "first_name": "Reset",
            "last_name": "Tester",
        },
    )
    assert reg_res.status_code == 201
    user_id = reg_res.json()["id"]

    # 2. Forgot password for existing user triggers email
    mock_send = mocker.patch("app.domains.identity.service.send_password_reset_email", return_value=True)
    forgot_res = await client.post("/api/v1/auth/forgot-password", json={"email": email})
    assert forgot_res.status_code == 200
    assert mock_send.call_count == 1
    sent_email, sent_token, sent_first_name = mock_send.call_args[0]
    assert sent_email == email
    assert sent_first_name == "Reset"
    assert isinstance(sent_token, str) and len(sent_token) > 20

    # 3. Forgot password for unknown email still returns 200 (no account enumeration) and does not send email
    mock_send.reset_mock()
    unknown_res = await client.post(
        "/api/v1/auth/forgot-password",
        json={"email": "nonexistent@vexxero.com"},
    )
    assert unknown_res.status_code == 200
    assert mock_send.call_count == 0

    # 4. Wrong token type (email verification token) must be rejected
    verify_token = create_email_verification_token(user_id, email)
    wrong_type_res = await client.post(
        "/api/v1/auth/reset-password",
        json={"token": verify_token, "new_password": "NewPassword123!"},
    )
    assert wrong_type_res.status_code == 400
    assert "invalid password reset token type" in wrong_type_res.json()["detail"].lower()

    # 5. Reset password with valid token succeeds
    reset_res = await client.post(
        "/api/v1/auth/reset-password",
        json={"token": sent_token, "new_password": "NewPassword123!"},
    )
    assert reset_res.status_code == 200

    # 6. Replay of the same reset token MUST fail (single-use)
    replay_res = await client.post(
        "/api/v1/auth/reset-password",
        json={"token": sent_token, "new_password": "AnotherPassword123!"},
    )
    assert replay_res.status_code == 400
    assert "already been used" in replay_res.json()["detail"].lower()

    # 7. Old password no longer works; new password succeeds
    old_login = await client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": "OldPassword123!"},
    )
    assert old_login.status_code == 401

    new_login = await client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": "NewPassword123!"},
    )
    assert new_login.status_code == 200

    # 8. Invalid / garbage token fails
    bad_token_res = await client.post(
        "/api/v1/auth/reset-password",
        json={"token": "not-a-valid-jwt", "new_password": "NewPassword456!"},
    )
    assert bad_token_res.status_code == 400

    # 9. Manually minted token with valid signature works once
    manual_token = create_password_reset_token(user_id, email)
    second_reset = await client.post(
        "/api/v1/auth/reset-password",
        json={"token": manual_token, "new_password": "ManualReset789!"},
    )
    assert second_reset.status_code == 200


@pytest.mark.asyncio
async def test_change_password_authenticated(client: AsyncClient):
    import uuid

    email = f"changepwd_{uuid.uuid4().hex[:6]}@vexxero.com"
    reg_res = await client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "password": "InitialPassword123!",
            "first_name": "Change",
            "last_name": "User",
        },
    )
    assert reg_res.status_code == 201

    login_res = await client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": "InitialPassword123!"},
    )
    assert login_res.status_code == 200
    access_token = login_res.json()["access_token"]
    headers = {"Authorization": f"Bearer {access_token}"}

    # 1. Wrong current password returns 400
    wrong_cur = await client.post(
        "/api/v1/auth/change-password",
        headers=headers,
        json={"current_password": "WrongPassword!", "new_password": "UpdatedPassword123!"},
    )
    assert wrong_cur.status_code == 400
    assert "current password is incorrect" in wrong_cur.json()["detail"].lower()

    # 2. Same password returns 400
    same_pwd = await client.post(
        "/api/v1/auth/change-password",
        headers=headers,
        json={"current_password": "InitialPassword123!", "new_password": "InitialPassword123!"},
    )
    assert same_pwd.status_code == 400
    assert "different" in same_pwd.json()["detail"].lower()

    # 3. Valid password change succeeds
    ok_res = await client.post(
        "/api/v1/auth/change-password",
        headers=headers,
        json={"current_password": "InitialPassword123!", "new_password": "UpdatedPassword123!"},
    )
    assert ok_res.status_code == 200

    # 4. Login with new password works; old password fails
    old_login = await client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": "InitialPassword123!"},
    )
    assert old_login.status_code == 401

    new_login = await client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": "UpdatedPassword123!"},
    )
    assert new_login.status_code == 200

    # 5. Unauthenticated request returns 401/403
    unauth = await client.post(
        "/api/v1/auth/change-password",
        json={"current_password": "UpdatedPassword123!", "new_password": "AnotherPassword123!"},
    )
    assert unauth.status_code in (401, 403)
