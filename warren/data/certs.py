"""Trust the operating system's certificate store in addition to certifi.

Antivirus "web shields" (AVG, Avast, ...) and corporate proxies re-sign HTTPS traffic with a root that
lives only in the Windows store, so Python/curl fail with CERTIFICATE_VERIFY_FAILED. We keep verification
ON and build a combined CA bundle (certifi + Windows ROOT/CA stores) used by requests and curl_cffi.
"""

from __future__ import annotations

import logging
import os
import ssl
import sys
from pathlib import Path

log = logging.getLogger(__name__)
_DONE = False


def ensure_system_certs(bundle_dir: Path) -> str | None:
    global _DONE
    if _DONE or os.environ.get("REQUESTS_CA_BUNDLE") or os.environ.get("CURL_CA_BUNDLE"):
        return os.environ.get("REQUESTS_CA_BUNDLE")
    _DONE = True
    if sys.platform != "win32":
        return None
    try:
        import certifi

        pems = [Path(certifi.where()).read_text(encoding="ascii", errors="ignore")]
        for store in ("ROOT", "CA"):
            for der, enc, trust in ssl.enum_certificates(store):
                if enc == "x509_asn" and (trust is True or "1.3.6.1.5.5.7.3.1" in trust):
                    pems.append(ssl.DER_cert_to_PEM_cert(der))
        bundle_dir.mkdir(parents=True, exist_ok=True)
        path = bundle_dir / "ca_bundle.pem"
        path.write_text("\n".join(pems), encoding="ascii")
        os.environ["REQUESTS_CA_BUNDLE"] = str(path)
        os.environ["CURL_CA_BUNDLE"] = str(path)
        return str(path)
    except Exception as exc:  # never block startup on this
        log.warning("Could not build system CA bundle: %s", exc)
        return None
