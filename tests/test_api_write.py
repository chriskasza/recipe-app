"""Tests for the bearer-token-gated JSON API write endpoints."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

NEW_RECIPE = {
    "title": "API Test Pancakes",
    "summary": "Fluffy test pancakes.",
    "cuisine": "american",
    "meal_type": ["breakfast"],
    "tags": ["quick"],
    "dietary": [],
    "equipment": ["griddle"],
    "prep_minutes": 5,
    "cook_minutes": 10,
    "total_minutes": 15,
    "servings": 4,
    "ingredients": [
        {"name": "flour", "qty": 1, "unit": "cup", "original": "1 cup flour"},
        {"name": "egg", "qty": 1, "unit": "whole", "original": "1 egg"},
    ],
    "body": "## Description\n\nFluffy pancakes for testing.\n",
}


def test_create_recipe_requires_token(api_client: tuple[TestClient, str]) -> None:
    client, _token = api_client
    resp = client.post("/api/v1/recipes", json=NEW_RECIPE)
    assert resp.status_code == 401
    assert resp.headers["www-authenticate"] == "Bearer"


def test_create_recipe_garbage_token_rejected(api_client: tuple[TestClient, str]) -> None:
    client, _token = api_client
    resp = client.post(
        "/api/v1/recipes",
        json=NEW_RECIPE,
        headers={"Authorization": "Bearer recipes_not-a-real-token"},
    )
    assert resp.status_code == 401


def test_session_cookie_alone_is_not_accepted(crud_client: TestClient) -> None:
    """The API must ignore the session cookie even if the user is logged in."""
    resp = crud_client.post("/api/v1/recipes", json=NEW_RECIPE)
    assert resp.status_code == 401


def test_create_recipe_success(api_client: tuple[TestClient, str], crud_recipes_dir: Path) -> None:
    client, token = api_client
    resp = client.post(
        "/api/v1/recipes",
        json=NEW_RECIPE,
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["slug"] == "api-test-pancakes"
    assert resp.headers["location"] == "/api/v1/recipes/api-test-pancakes"

    on_disk = crud_recipes_dir / "api-test-pancakes.md"
    assert on_disk.is_file()

    detail = client.get("/api/v1/recipes/api-test-pancakes")
    assert detail.status_code == 200
    assert detail.json()["title"] == "API Test Pancakes"


def test_create_recipe_duplicate_slug_409(api_client: tuple[TestClient, str]) -> None:
    client, token = api_client
    headers = {"Authorization": f"Bearer {token}"}
    first = client.post("/api/v1/recipes", json=NEW_RECIPE, headers=headers)
    assert first.status_code == 201

    second = client.post("/api/v1/recipes", json=NEW_RECIPE, headers=headers)
    assert second.status_code == 409
    assert second.json()["detail"]["code"] == "validation_error"


def test_create_recipe_bad_url_422(api_client: tuple[TestClient, str]) -> None:
    client, token = api_client
    payload = {**NEW_RECIPE, "title": "Bad URL Recipe", "image_url": "not-a-url"}
    resp = client.post(
        "/api/v1/recipes", json=payload, headers={"Authorization": f"Bearer {token}"}
    )
    assert resp.status_code == 422
    issues = resp.json()["detail"]["issues"]
    assert any(i["path"] == "image_url" for i in issues)


def test_create_recipe_in_folder(
    api_client: tuple[TestClient, str], crud_recipes_dir: Path
) -> None:
    client, token = api_client
    payload = {**NEW_RECIPE, "title": "Folder Pancakes", "folder": "breakfast"}
    resp = client.post(
        "/api/v1/recipes", json=payload, headers={"Authorization": f"Bearer {token}"}
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["path"] == "breakfast/folder-pancakes.md"
    assert (crud_recipes_dir / "breakfast" / "folder-pancakes.md").is_file()


def test_update_recipe_preserves_id_and_created_at(api_client: tuple[TestClient, str]) -> None:
    client, token = api_client
    headers = {"Authorization": f"Bearer {token}"}

    before = client.get("/api/v1/recipes/miso-glazed-eggplant").json()

    update_payload = {**NEW_RECIPE, "title": "Miso-Glazed Eggplant", "summary": "Updated summary."}
    resp = client.put("/api/v1/recipes/miso-glazed-eggplant", json=update_payload, headers=headers)
    assert resp.status_code == 200, resp.text

    after = client.get("/api/v1/recipes/miso-glazed-eggplant").json()
    assert after["id"] == before["id"]
    assert after["summary"] == "Updated summary."


def test_update_recipe_preserves_favorite(api_client: tuple[TestClient, str]) -> None:
    """Updating a recipe via PUT must preserve the existing favorite flag."""
    client, token = api_client
    headers = {"Authorization": f"Bearer {token}"}

    # Favorite the recipe first.
    client.put(
        "/api/v1/recipes/miso-glazed-eggplant/favorite",
        json={"value": True},
        headers=headers,
    )
    detail = client.get("/api/v1/recipes/miso-glazed-eggplant").json()
    assert detail["favorite"] is True

    # Update the recipe (partial payload, no favorite field).
    update_payload = {
        "title": "Miso-Glazed Eggplant",
        "summary": "Updated without touching favorite.",
    }
    resp = client.put(
        "/api/v1/recipes/miso-glazed-eggplant",
        json=update_payload,
        headers=headers,
    )
    assert resp.status_code == 200, resp.text

    after = client.get("/api/v1/recipes/miso-glazed-eggplant").json()
    assert after["favorite"] is True, "favorite flag should survive a PUT update"


def test_create_recipe_preserves_favorite_true(api_client: tuple[TestClient, str]) -> None:
    """Creating a recipe with favorite=True must store the flag."""
    client, token = api_client
    headers = {"Authorization": f"Bearer {token}"}

    payload = {**NEW_RECIPE, "title": "Favorite Pancakes", "favorite": True}
    resp = client.post("/api/v1/recipes", json=payload, headers=headers)
    assert resp.status_code == 201, resp.text

    detail = client.get(f"/api/v1/recipes/{resp.json()['slug']}").json()
    assert detail["favorite"] is True


def test_update_unknown_slug_404(api_client: tuple[TestClient, str]) -> None:
    client, token = api_client
    resp = client.put(
        "/api/v1/recipes/no-such-recipe",
        json=NEW_RECIPE,
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 404


@pytest.mark.parametrize("field", ["archived", "favorite"])
def test_set_flag_roundtrip(api_client: tuple[TestClient, str], field: str) -> None:
    client, token = api_client
    headers = {"Authorization": f"Bearer {token}"}

    resp = client.put(
        f"/api/v1/recipes/miso-glazed-eggplant/{field}",
        json={"value": True},
        headers=headers,
    )
    assert resp.status_code == 200, resp.text

    detail = client.get("/api/v1/recipes/miso-glazed-eggplant").json()
    assert detail[field] is True

    resp = client.put(
        f"/api/v1/recipes/miso-glazed-eggplant/{field}",
        json={"value": False},
        headers=headers,
    )
    assert resp.status_code == 200

    detail = client.get("/api/v1/recipes/miso-glazed-eggplant").json()
    assert detail[field] is False


def test_set_flag_unknown_slug_404(api_client: tuple[TestClient, str]) -> None:
    client, token = api_client
    resp = client.put(
        "/api/v1/recipes/no-such-recipe/favorite",
        json={"value": True},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 404


def test_set_flag_requires_token(api_client: tuple[TestClient, str]) -> None:
    client, _token = api_client
    resp = client.put("/api/v1/recipes/miso-glazed-eggplant/favorite", json={"value": True})
    assert resp.status_code == 401


def test_write_response_handles_symlinked_recipes_dir(tmp_path: Path) -> None:
    """_write_response must handle paths resolved through a symlinked recipes_dir.

    When `resolve_new_recipe_path` is called with a non-empty folder, it
    resolves the base directory (following symlinks), so the returned path
    is inside the real target.  ``_write_response`` must still produce a
    correct relative path for the API response body.
    """
    from app.api.recipes import _write_response
    from app.services.recipes import WriteOutcome

    real_dir = tmp_path / "real_recipes"
    real_dir.mkdir()
    symlink_dir = tmp_path / "recipes_link"
    symlink_dir.symlink_to(real_dir)

    # Simulate what resolve_new_recipe_path returns for a non-empty folder:
    # a resolved absolute path inside the real (non-symlink) directory.
    sub = real_dir / "sub"
    sub.mkdir()
    recipe_path = (sub / "slug.md").resolve()
    recipe_path.write_text("---\ntitle: Test\n---\n")

    outcome = WriteOutcome(slug="slug", path=recipe_path)
    resp = _write_response(outcome, symlink_dir)
    assert resp.path == "sub/slug.md"
