from app.authorization import policy
from app.authorization.permission_reference import PERMISSION_REFERENCE
from app.data_use_contracts.models import DataUseContract, DataUseContractDataProduct
from app.users.model import User


def test_contract_role_reference_matches_shared_policy():
    # Compare baseline grants for a person who has no requester or approval assignment.
    reference = next(
        entry
        for entry in PERMISSION_REFERENCE.experiences
        if entry.label == "Data Use Contracts"
    )
    actions = {action.name: action for action in reference.actions}
    contract = DataUseContract(requested_by_user_id=2)
    approval = DataUseContractDataProduct(data_product_owner_id=3)
    for role in PERMISSION_REFERENCE.roles:
        actor = User(id=1, role=role.id if role.scope == "platform" else "guest")
        decisions = {
            "can_update_data_use_contract": policy.can_update_data_use_contract(
                contract, actor
            ),
            "can_decide_data_use_contract_approval": (
                policy.can_decide_data_use_contract_approval(approval, actor)
            ),
            "can_edit_data_use_contract_scope": policy.can_edit_data_use_contract_scope(
                approval, actor
            ),
        }
        for check in (
            policy.can_override_data_use_contract_approval,
            policy.can_retry_data_use_contract_deployment,
            policy.can_delete_data_use_contract,
        ):
            decisions[check.__name__] = check(actor)
        for permission, granted in decisions.items():
            assert granted == (role.id in actions[permission].grants)
        # Each Data Domain responsibility is held alongside an authenticated platform role.
        assert policy.can_submit_data_use_contract(actor)
        if role.scope == "platform":
            assert role.id in actions["can_submit_data_use_contract"].grants


def test_requester_approval_owner_and_admin_authority_remain_distinct():
    # Neither a requester nor an administrator can use another person's ordinary approval assignment.
    contract = DataUseContract(requested_by_user_id=2)
    approval = DataUseContractDataProduct(data_product_owner_id=3)
    requester = User(id=2, role="guest")
    assigned_owner = User(id=3, role="guest")
    admin = User(id=4, role="admin")

    assert policy.is_data_use_contract_requester(contract, requester)
    assert not policy.is_data_use_contract_requester(contract, admin)
    assert policy.can_update_data_use_contract(contract, admin)
    assert not policy.can_update_data_use_contract(contract, assigned_owner)
    assert policy.can_decide_data_use_contract_approval(approval, assigned_owner)
    assert not policy.can_decide_data_use_contract_approval(approval, requester)
    assert not policy.can_decide_data_use_contract_approval(approval, admin)
    assert policy.can_edit_data_use_contract_scope(approval, admin)
    assert policy.can_override_data_use_contract_approval(admin)
    assert not policy.can_override_data_use_contract_approval(assigned_owner)
