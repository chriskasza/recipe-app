# Code Review Findings — `feature/m3-api`

**Review effort:** medium (5 finder angles × 5 agents, 1-vote verify)
**Reviewed:** 22 files, +1691/-455 lines
**Baseline:** 162 tests pass, mypy strict clean, ruff clean

---

## Summary

The PR extracts a shared write layer (`app/services/recipes.py`), adds a REST/JSON API (`app/api/`), and adds Bearer-token auth (`app/auth/tokens.py`). The architecture is sound — one write path, clear separation between service logic and HTTP concerns. Tests are comprehensive and all pass.

**Found 12 findings: 2 confirmed bugs, 2 latent bugs, 8 code-quality issues.**

---

## Confirmed Bugs

### 1. `update_recipe` silently unfavorites on edit (HIGH)

**File:** `app/services/recipes.py:414-444`
**Line:** 429 (reads `existing_archived` but not `existing_favorite`)

`update_recipe` reads `existing_archived` from the existing recipe but does **not** read `existing_favorite`. It passes `draft.favorite` to `build_markdown`, which defaults to `False` in all ingress paths:

- **API:** `RecipeWriteRequest.favorite` defaults to `False`
- **Web:** `FormData.favorite` defaults to `False`, and unchecked HTML checkboxes aren't sent in POST data, so `parse_form` produces `bool(None) == False`

**Impact:** Every update through either the web form or the API silently clears the recipe's favorite flag unless the caller explicitly re-sets it.

**Fix:** Add `existing_favorite = existing_doc.recipe.favorite` before calling `build_markdown`, and pass it through (add an `existing_favorite: bool` parameter to `build_markdown`).

**Failure scenario:** User favorites a recipe, edits the summary, saves — the heart disappears with no warning. API client sends `PUT /api/v1/recipes/{slug}` with partial fields — recipe is silently unfavorited.

---

### 2. `_write_response` panics when `recipes_dir` is a symlink and folder is non-empty

**File:** `app/api/recipes.py:175` + `app/services/recipes.py:138,161`
**Line:** 175 (`outcome.path.relative_to(recipes_dir)`)

`resolve_new_recipe_path` has inconsistent resolution: when `folder` is empty it returns `recipes_dir / f"{slug}.md"` (unresolved), but when `folder` is non-empty it returns `(recipes_dir.resolve() / candidate / f"{slug}.md").resolve()` (fully resolved).

The API's `_write_response` calls `outcome.path.relative_to(recipes_dir)`. If `recipes_dir` is a symlink (e.g., `/app/recipes → /data/recipes`) and a folder is used, the resolved path (`/data/recipes/subdir/slug.md`) cannot be made relative to the unresolved `recipes_dir` (`/app/recipes`), raising `ValueError` → 500.

**Fix:** Either resolve `recipes_dir` before calling `.relative_to()` in `_write_response`, or make `resolve_new_recipe_path` always return unresolved paths (use `recipes_dir / candidate / slug` instead of resolving).

**Failure scenario:** `RECIPES_DIR=/app/recipes` where `/app/recipes` is a symlink. API client creates a recipe with `"folder": "breakfast"`. Server returns 500 instead of 201.

---

## Latent Bugs (plausible mechanism, currently safe)

### 3. `_flip` silently drops `outcome.issues`

**File:** `app/web/crud.py:282-283`
**Line:** 282

The `_flip` helper only checks `outcome.sync_errors`, ignoring `outcome.issues`. Currently `_flip_bool_field` never returns issues (only sync_errors), but if future validation is added to flag-flip operations, issues would be silently dropped — the user sees a 303 redirect with no error feedback.

Also: the API path correctly calls `_raise_for_outcome` which surfaces both, so the web and API would diverge in behavior.

**Failure scenario:** A future change adds validation to `set_favorite` (e.g., rejecting favorite on archived recipes via `ValidationIssue`). Web user clicks the heart, gets redirected, nothing changes.

---

### 4. Logger name mismatch in test

**File:** `tests/test_web_crud.py:505`
**Line:** 505 (`logger="app.web.forms"`)

`test_find_recipe_file_warns_on_duplicate_slug` configures `caplog` to capture warnings from `"app.web.forms"`, but `find_recipe_file` now lives in `app/services/recipes.py` and logs under `"app.services.recipes"`. If log levels are ever tightened, the test assertion `any("duplicate slug" in r.message ...)` may fail give a false negative.

**Failure scenario:** Log level configuration changes in conftest — test falsely reports duplicate-slug detection is broken.

---

## Code Quality & Maintainability

### 5. Private functions imported across module boundaries

**Files:** `app/web/forms.py:21-22`, `app/api/recipes.py:31`

- `_parse_int`, `_split_csv` are underscore-prefixed in `app/services/recipes.py` but imported by `app/web/forms.py`
- `_resolve_sort`, `TIME_CEILING` are module-internal to `app/web/library.py` but imported by `app/api/recipes.py`

Private-by-convention functions are treated as public, creating undocumented cross-module contracts. A rename/removal in the source module silently breaks the dependent module. These should be made public (drop underscore) or moved to a shared utility module.

---

### 6. Dead `ErrorDetail` model

**File:** `app/api/schemas.py:165`
**Line:** 165

`ErrorDetail` is defined but never imported or referenced by any endpoint or response model. The actual error envelope in `_raise_for_outcome` is a raw dict. Dead code rots — it may drift from the real error shape and mislead API consumers reading the OpenAPI schema.

---

### 7. Stale module docstring

**File:** `app/api/recipes.py:1`
**Line:** 1

The docstring reads `"""Read-only JSON API endpoints: search, facets, recipe detail."""` but the module also defines four write endpoints (POST/PUT).

---

### 8. `RecipeWriteRequest` is a near-identical copy of `RecipeDraft`

**File:** `app/api/schemas.py:188`
**Line:** 188

17 of 19 fields map 1:1 between `RecipeWriteRequest` and `RecipeDraft`. `to_draft()` is mechanical field-by-field boilerplate. Adding a field requires updating both models and the conversion method — three places that must stay in sync.

---

### 9. Facets endpoint runs 4 independent SQL queries sequentially

**File:** `app/api/recipes.py:102-122`
**Line:** 102

The `/facets` endpoint calls four facet-counting functions sequentially, each opening its own DB connection and re-applying the same WHERE filters. For larger corpora, batching via `UNION ALL` or concurrent execution would reduce wall-clock time.

---

### 10. `verify_token` reads file from disk on every API write request

**File:** `app/auth/tokens.py:69`
**Line:** 69

`verify_token` calls `load_tokens` which reads and JSON-parses `api_tokens.json` from disk on every request. For a token store that only changes via operator CLI, an in-memory cache (with mtime-based invalidation) would eliminate redundant I/O.

---

### 11. `build_markdown` uses falsy checks for string fields

**File:** `app/services/recipes.py:253,255,274,276`
**Lines:** 253-276

String fields use `if draft.summary:` / `if draft.cuisine:` (truthiness) rather than `is not None` checks. A value of `"0"` is falsy in Python and would be silently dropped from the YAML output. Unlikely for `summary`/`cuisine`, but valid for `yield_note`.

---

### 12. Duplicate minute-boundary normalization

**File:** `app/api/recipes.py:39-47`
**Line:** 39

`_normalize_minutes` in the API layer mirrors the same slider-extreme-to-None logic present in `app/web/library.py`. If the boundary logic changes, the fix must be applied in two places.

---

## What's Good

- **Architecture:** The shared service layer (`app/services/recipes.py`) is at the right level — HTTP-agnostic, no knowledge of forms or JSON. Both callers translate outcomes into their own response shapes. This is exactly the pattern CLAUDE.md prescribes.
- **Auth separation:** Bearer tokens for API, session cookies for web. `test_session_cookie_alone_is_not_accepted` explicitly verifies they're independent.
- **Write pipeline:** Single path through `build_markdown → _write_and_sync → sync_one`. No write-to-DB-without-Markdown.
- **Test coverage:** 162 tests pass. Read API, write API, token store, CRUD roundtrips — all covered.
- **Type safety:** mypy `--strict` clean on all 35 source files.
- **Path traversal defense:** `resolve_new_recipe_path` is thorough (absolute, `..`, symlink, reserved-dir, containment checks).
- **Atomic writes:** Both `auth.json` and `api_tokens.json` use temp-file + `os.replace`.
- **Constant-time comparison:** `hmac.compare_digest` used correctly in token verification.

---

## Verification

```bash
# All tests pass
.venv/bin/pytest tests/ -x -q  # 162 passed

# Type check clean
.venv/bin/mypy app/             # Success: no issues found

# Lint clean
.venv/bin/ruff check app/       # All checks passed
```
