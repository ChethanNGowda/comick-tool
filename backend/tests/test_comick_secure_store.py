import os

import pytest

from app.connectors.comick.secure_store import protect, unprotect


@pytest.mark.skipif(os.name != "nt", reason="Windows DPAPI storage is Windows-specific")
def test_windows_dpapi_roundtrip_does_not_store_cleartext():
    secret = b"test-only-access-token"
    encrypted = protect(secret)
    assert encrypted != secret
    assert secret not in encrypted
    assert unprotect(encrypted) == secret
