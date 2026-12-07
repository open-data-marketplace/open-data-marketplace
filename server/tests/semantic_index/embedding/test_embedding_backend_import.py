import subprocess
import sys


def test_qwen_backend_import_does_not_load_torch() -> None:
    """Allow API startup without loading the optional embedding runtime."""
    subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import sys; "
                "from app.semantic_index.embedding.qwen import last_token_pool; "
                "assert callable(last_token_pool); "
                "assert 'torch' not in sys.modules"
            ),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
