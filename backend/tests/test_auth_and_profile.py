from tests.conftest import create_test_user_and_return_auth_headers

MESSY_SIGNUP_FORM_TO_PROVE_CLEANUP_WORKS = {
    "email": "Richik@Example.com",
    "password": "correct-horse",
    "name": "Richik",
    "city": "Bangalore",
    "diet": "Veg",
    "allergens": ["Peanut"],
    "default_budget": 400,
}


def test_signup_then_login_then_read_profile_then_logout(api_client_for_tests):
    signup_response = api_client_for_tests.post("/api/auth/signup", json=MESSY_SIGNUP_FORM_TO_PROVE_CLEANUP_WORKS)
    assert signup_response.status_code == 201
    new_user_profile = signup_response.json()["user"]
    assert new_user_profile["email"] == "richik@example.com"
    assert new_user_profile["city"] == "bengaluru"
    assert new_user_profile["diet"] == "veg"
    assert new_user_profile["allergens"] == ["peanut"]

    login_response = api_client_for_tests.post(
        "/api/auth/login", json={"email": "richik@example.com", "password": "correct-horse"}
    )
    assert login_response.status_code == 200
    auth_headers = {"Authorization": f"Bearer {login_response.json()['token']}"}
    assert api_client_for_tests.get("/api/me", headers=auth_headers).json()["name"] == "Richik"

    assert api_client_for_tests.post("/api/auth/logout", headers=auth_headers).status_code == 204
    assert api_client_for_tests.get("/api/me", headers=auth_headers).status_code == 401


def test_wrong_password_unknown_email_and_duplicate_signup_are_refused(api_client_for_tests):
    api_client_for_tests.post("/api/auth/signup", json=MESSY_SIGNUP_FORM_TO_PROVE_CLEANUP_WORKS)
    wrong_password = {"email": MESSY_SIGNUP_FORM_TO_PROVE_CLEANUP_WORKS["email"], "password": "nope-nope"}
    assert api_client_for_tests.post("/api/auth/login", json=wrong_password).status_code == 401
    unknown_email = {"email": "ghost@x.com", "password": "whatever1"}
    assert api_client_for_tests.post("/api/auth/login", json=unknown_email).status_code == 401
    duplicate_signup = api_client_for_tests.post("/api/auth/signup", json=MESSY_SIGNUP_FORM_TO_PROVE_CLEANUP_WORKS)
    assert duplicate_signup.status_code == 409
    assert duplicate_signup.json()["error"]["code"] == "email_taken"


def test_missing_fake_or_non_bearer_tokens_get_401(api_client_for_tests):
    no_token_response = api_client_for_tests.get("/api/me")
    assert no_token_response.status_code == 401
    assert no_token_response.headers["www-authenticate"] == "Bearer"
    assert api_client_for_tests.get("/api/me", headers={"Authorization": "Bearer twg_fake"}).status_code == 401
    assert api_client_for_tests.get("/api/me", headers={"Authorization": "Basic abc"}).status_code == 401


def test_eval_token_endpoint_matches_the_hackathon_contract(api_client_for_tests):
    token_response = api_client_for_tests.post(
        "/api/eval/token", json={"diet": "jain", "allergens": ["nuts"], "city": "Bengaluru", "budget": 300}
    )
    assert token_response.status_code == 200
    assert set(token_response.json()) == {"token"}
    auth_headers = {"Authorization": f"Bearer {token_response.json()['token']}"}
    stored_profile = api_client_for_tests.get("/api/me", headers=auth_headers).json()
    assert stored_profile["diet"] == "jain"
    assert stored_profile["allergens"] == ["peanut", "tree_nut"]
    assert stored_profile["default_budget"] == 300
    assert api_client_for_tests.post("/api/eval/token", json={"diet": "carnivore"}).status_code == 422


def test_profile_update_changes_only_what_was_sent(api_client_for_tests):
    auth_headers = create_test_user_and_return_auth_headers(api_client_for_tests, diet="veg")
    update_response = api_client_for_tests.put(
        "/api/me/profile", headers=auth_headers, json={"diet": "non-veg", "allergens": ["milk"], "address": " 12 MG Road "}
    )
    assert update_response.status_code == 200
    updated_profile = update_response.json()
    assert (updated_profile["diet"], updated_profile["allergens"], updated_profile["address"]) == (
        "nonveg",
        ["dairy"],
        "12 MG Road",
    )
    assert updated_profile["city"] == "bengaluru"  # not sent, so unchanged


def test_one_user_can_never_see_another_users_cart(api_client_for_tests):
    alice_headers = create_test_user_and_return_auth_headers(api_client_for_tests)
    bob_headers = create_test_user_and_return_auth_headers(api_client_for_tests)
    api_client_for_tests.post("/api/cart/items", headers=alice_headers, json={"dish_id": "d1", "quantity": 2})
    assert api_client_for_tests.get("/api/cart", headers=alice_headers).json()["item_count"] == 2
    assert api_client_for_tests.get("/api/cart", headers=bob_headers).json()["item_count"] == 0


def test_health_endpoints_for_kubernetes_probes(api_client_for_tests):
    assert api_client_for_tests.get("/health").json() == {"status": "ok"}
    assert api_client_for_tests.get("/health/ready").json() == {"status": "ready"}
