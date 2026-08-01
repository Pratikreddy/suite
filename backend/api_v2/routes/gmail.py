"""Gmail local-history jobs; remote mutations remain closed."""

from backend.jobs.repository import submit_job

from ..context import HandlerResult, RequestContext
from ..manifest import RouteRegistry, RouteSpec
from ..models import PratikrEventPullRequest


def import_local(context: RequestContext) -> HandlerResult:
    body = context.body
    assert isinstance(body, PratikrEventPullRequest)
    connection = context.connection()
    try:
        job, created = submit_job(connection, {
            "idempotency_key": context.request.headers.get("idempotency-key", ""),
            "job_type": "gmail.import_local", "lane": "gmail_api",
            "lock_scope": "lane:gmail_api:local-import", "payload": body.model_dump(),
            "priority": 100, "timeout_seconds": 1800,
        })
    finally:
        connection.close()
    return HandlerResult({"created":created,"job":job},201 if created else 200)


def register(registry: RouteRegistry) -> None:
    registry.register(RouteSpec(
        route_id="gmail.local_import.create", method="POST", path="/v2/gmail/local-imports",
        module="gmail", handler=import_local, mutation=True, scopes=("admin","jobs.write"),
        request_model=PratikrEventPullRequest, response_schema="job",
        idempotency_required=True, confirmation_required=True,
        description="Queue projection of the existing read-only local Gmail export.",
    ))
