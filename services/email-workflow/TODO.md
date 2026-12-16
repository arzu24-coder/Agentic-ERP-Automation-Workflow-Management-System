# Workflow Service Rebuild - TODO

Rebuilding `workflow-service` from scratch as an email workflow service.

## Steps

- [x] 1. Rewrite `app/models/email.py` — add `EmailConnection` ORM model
- [x] 2. Rewrite `app/models/__init__.py` — register `EmailConnection`
- [x] 3. Create `app/routes/email.py` — GET API returning "Hello Email workflow"
- [x] 4. Rewrite `app/main.py` — clean workflow-service FastAPI app
- [x] 5. Rewrite `app/config.py` — workflow-service metadata
- [x] 6. Rewrite `pyproject.toml` — workflow-service metadata, remove storage deps
- [x] 7. Rewrite `Dockerfile` — workflow-service paths/port
- [x] 8. Update `alembic/env.py` docstring + add fresh initial migration; remove old storage migrations
- [x] 9. Update `app/db/session.py` docstring
- [x] 10. Update `tests/conftest.py` docstring; add `tests/test_email_routes.py`; remove storage tests
- [x] 11. Remove obsolete storage route/service/schema files

## Follow-up (email connection CRUD)

- [x] 12. Add `app/schemas/email.py` — EmailConnection create/output schemas
- [x] 13. Add GET (list) + POST (create) email connection endpoints
- [x] 14. Add email route tests

## Follow-up (activities table)

- [x] 15. Add `app/models/activity.py` — `Activity` ORM model for the `activities` table
- [x] 16. Add `app/schemas/activity.py` — Activity create/output schemas
- [x] 17. Add `app/routes/activity.py` — GET (list) + POST (create) activities APIs
- [x] 18. Register `Activity` in models and mount router in main
- [x] 19. Add activity route tests
</content>

