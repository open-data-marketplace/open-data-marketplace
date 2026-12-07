from typing import Literal

DataUseContractStatus = Literal["proposed", "approved", "rejected", "implemented"]
DataUseContractApprovalStatus = Literal["pending", "approved", "rejected"]

# Request risk records the sensitivity of the originally submitted scope.
RequestRiskLevel = Literal["low", "medium", "high"]
DeploymentState = Literal[
    "queued", "deploying", "retry_scheduled", "blocked", "deployed"
]
