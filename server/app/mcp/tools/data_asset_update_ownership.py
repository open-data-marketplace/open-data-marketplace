"""Independent-agent Asset integration capability over checked API business policy."""

from starlette.requests import Request

from app.external_applications.asset_schemas import ApplicationAssetMetadataRead
from app.mcp import runtime
from app.mcp.asset_maintenance import AssetOwnershipInput, change_ownership
from app.mcp.runtime import _HTTP_REQUEST, mcp
from app.mcp.transport import documented_tool


@documented_tool(
    mcp,
    annotations={
        "readOnlyHint": False,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": False,
    },
)
async def data_asset_update_ownership(
    input: AssetOwnershipInput, request: Request = _HTTP_REQUEST
) -> ApplicationAssetMetadataRead:
    """Assign an existing human User as explicit Asset Data Owner, or clear that assignment with null, only after explicit intent and confirmed=true. Independent agents only; requires data_asset_update_ownership and data_asset_get, for any configured domain role. Obtain candidate User IDs from data_domain_list_responsibilities.items[].user_id, not responsibility-row IDs; that lookup is separately granted and not required for an exact known ID. The API validates human User existence; roster membership is not a new eligibility rule. Asset must be scan eligible and belong to the agent's exact effective Data Domain; no Product membership, parent/child domain or owner-domain fallback. Paused contributions deny changes. Existing owner-since handling and read-time ownership inheritance are preserved; null clears only explicit ownership. No description or technical field changes are accepted. Returns explicit owner ID/date, description and updated_at. History, agent audit attribution and success receipt commit together. Same-owner retries retain the original date, but no request-key replay or conditional-version protection is provided; inspect state before retrying after intervening edits. Ownership grants no access provisioning or personal approval rights."""
    # Ownership and description remain independently selected authorities over one shared Asset write policy.
    return await runtime._execute(
        "data_asset_update_ownership",
        request,
        lambda db, actor: change_ownership(db, actor, input),
    )
