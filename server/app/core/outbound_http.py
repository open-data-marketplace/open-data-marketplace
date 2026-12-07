"""Application-owned API trust extends public roots without altering infrastructure TLS."""

import logging
import os
import re
import ssl
from functools import lru_cache
from pathlib import Path
from tempfile import NamedTemporaryFile

import certifi
from cryptography import x509
from cryptography.hazmat.primitives import serialization

from app.core.config import extra_ca_certs, verify_tls

CA_BUNDLE_PATH = Path(__file__).resolve().parents[2] / ".certificates" / "ca-bundle.pem"
_PEM_CERTIFICATE = re.compile(
    rb"-----BEGIN CERTIFICATE-----.*?-----END CERTIFICATE-----", re.DOTALL
)
logger = logging.getLogger(__name__)


def _read_certificates(path: Path) -> list[x509.Certificate]:
    # Reject incomplete files and non-certificate material rather than accepting a partial trust bundle.
    try:
        content = path.read_bytes()
    except FileNotFoundError:
        raise RuntimeError(
            f"Invalid EXTRA_CA_CERTS: certificate file does not exist: {path}"
        ) from None
    except (OSError, ValueError):
        raise RuntimeError(
            f"Invalid EXTRA_CA_CERTS: certificate file is unreadable: {path}"
        ) from None
    if not content.strip():
        raise RuntimeError(f"Invalid EXTRA_CA_CERTS: certificate file is empty: {path}")
    try:
        if _PEM_CERTIFICATE.sub(b"", content).strip():
            raise ValueError("Non-certificate content")
        certificates = x509.load_pem_x509_certificates(content)
        if not certificates:
            raise ValueError("No certificates")
        return certificates
    except ValueError:
        raise RuntimeError(
            f"Invalid EXTRA_CA_CERTS: expected valid PEM certificates: {path}"
        ) from None


@lru_cache
def _tls_verification(enabled: bool, paths: tuple[Path, ...]) -> bool | ssl.SSLContext:
    if not paths:
        return enabled
    certificates = [
        certificate for path in paths for certificate in _read_certificates(path)
    ]
    temporary: Path | None = None
    try:
        # Retain system trust and certifi's public roots, even when adding private deployment CAs.
        context = ssl.create_default_context()
        context.load_verify_locations(cafile=certifi.where())
        public_roots = sorted(context.get_ca_certs(binary_form=True))
        content = b"".join(
            ssl.DER_cert_to_PEM_cert(root).encode("ascii") for root in public_roots
        ) + b"".join(
            certificate.public_bytes(serialization.Encoding.PEM)
            for certificate in certificates
        )
        CA_BUNDLE_PATH.parent.mkdir(parents=True, exist_ok=True)
        # Atomic replacement lets multiple API workers initialize without reading a partial file.
        with NamedTemporaryFile(dir=CA_BUNDLE_PATH.parent, delete=False) as bundle:
            temporary = Path(bundle.name)
            bundle.write(content)
        os.replace(temporary, CA_BUNDLE_PATH)
        context.load_verify_locations(cafile=str(CA_BUNDLE_PATH))
    except OSError:
        raise RuntimeError(
            "Could not initialize outbound API CA bundle; "
            "check public trust configuration and the .certificates directory permissions"
        ) from None
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    logger.info("Additional trusted CA certificates configured: %d", len(certificates))
    return context if enabled else False


def outbound_tls_verification() -> bool | ssl.SSLContext:
    # Production policy is checked before any custom trust configuration can take effect.
    return _tls_verification(verify_tls(), extra_ca_certs())


def outbound_tls_context() -> ssl.SSLContext:
    # urllib needs a context, whereas the SDK transports also accept boolean defaults.
    verification = outbound_tls_verification()
    if isinstance(verification, ssl.SSLContext):
        return verification
    context = ssl.create_default_context()
    if not verification:
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
    return context


def initialize_outbound_tls() -> None:
    # Rebuild on every process startup so changed CA files cannot leave a stale trusted bundle.
    _tls_verification.cache_clear()
    if outbound_tls_verification() is False:
        logger.warning(
            "TLS certificate verification is DISABLED for outbound API connections. "
            "Development use only."
        )
