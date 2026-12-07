from enum import StrEnum


class ModelErrorCode(StrEnum):
    CONFIGURATION = "configuration_invalid"
    MISSING = "model_missing"
    INVALID = "invalid_artifact"
    MISMATCH = "model_mismatch"
    DISABLED = "download_disabled"
    OFFLINE = "offline"
    LOCK_TIMEOUT = "lock_timeout"
    DOWNLOAD_TIMEOUT = "download_timeout"
    DOWNLOAD = "download_failed"
    FILESYSTEM = "filesystem_error"
    RUNTIME = "runtime_unavailable"
    LOAD = "load_failed"
    UNLOAD = "unload_failed"
    UNEXPECTED = "lifecycle_failed"


MESSAGES = {
    ModelErrorCode.CONFIGURATION: "Check EMBEDDING_MODEL configuration.",
    ModelErrorCode.MISSING: "The local model directory is missing.",
    ModelErrorCode.INVALID: "The local artifact is incomplete or invalid; inspect it offline.",
    ModelErrorCode.MISMATCH: "Configured, registered, or installed model identities differ.",
    ModelErrorCode.DISABLED: "The model is missing and downloading is disabled.",
    ModelErrorCode.OFFLINE: "The model is missing and local-files-only mode is enabled.",
    ModelErrorCode.LOCK_TIMEOUT: "Timed out waiting for the model download lock; retry later.",
    ModelErrorCode.DOWNLOAD_TIMEOUT: "Model download exceeded its configured time limit.",
    ModelErrorCode.DOWNLOAD: "Model download failed; check connectivity and pinned revision.",
    ModelErrorCode.FILESYSTEM: "Model storage could not be accessed; check paths and permissions.",
    ModelErrorCode.RUNTIME: "Install the model-runtime extra to validate or load this artifact.",
    ModelErrorCode.LOAD: "Model loading failed; check artifact, device support, and memory.",
    ModelErrorCode.UNLOAD: "Model resources could not be fully released.",
    ModelErrorCode.UNEXPECTED: "Model lifecycle failed; inspect server diagnostics.",
}


class ModelError(RuntimeError):
    """Carry only stable, safe diagnostics across CLI and application boundaries."""

    def __init__(self, code: ModelErrorCode) -> None:
        self.code = code
        super().__init__(MESSAGES[code])
