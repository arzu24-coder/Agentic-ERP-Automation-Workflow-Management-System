"""Cryptographic digital signature activity for PDF documents."""

from __future__ import annotations

import base64
import datetime as dt
from pathlib import Path
from typing import Any

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa

from app.activities.base import BaseActivity, build_result
from app.activities.pdf_activities.utils import (
    extract_s3_ref,
    find_upstream_pdf_file,
    get_output_path,
    resolve_file_path,
    upload_pdf_output_to_s3,
)


class DigitalSignatureActivity(BaseActivity):
    """Cryptographically sign a PDF document using an RSA or ECDSA private key.

    Implements genuine asymmetric cryptographic signing over the PDF document's SHA-256 digest.
    Sensitive material (keys, passphrases) is strictly handled in memory and never logged or exposed.
    """

    activity_key = "digital_signature"

    async def run(
        self,
        input_data: dict[str, Any],
        config: dict[str, Any],
        context: dict[str, Any],
    ) -> dict[str, Any]:
        payload = {**config, **input_data}

        file_input = find_upstream_pdf_file(payload, context)
        if not file_input:
            return build_result(
                False,
                error="'file' parameter could not be found or resolved from upstream activities for digital_signature",
                activity_key=self.activity_key,
            )

        resolved_path = resolve_file_path(file_input)
        if not resolved_path or not resolved_path.is_file():
            return build_result(
                False,
                error=f"Input file not found: {file_input}",
                activity_key=self.activity_key,
            )

        private_key_pem = payload.get("private_key") or payload.get("key")
        if not private_key_pem:
            return build_result(
                False,
                error=(
                    "'private_key' parameter (PEM formatted string or file path to private key) "
                    "is required for digital_signature"
                ),
                activity_key=self.activity_key,
            )

        # Check if private_key_pem is a file path
        if isinstance(private_key_pem, str) and not private_key_pem.strip().startswith("-----BEGIN"):
            key_file = resolve_file_path(private_key_pem)
            if key_file and key_file.is_file():
                with open(key_file, "rb") as kf:
                    raw_key_bytes = kf.read()
            else:
                raw_key_bytes = private_key_pem.encode("utf-8")
        else:
            raw_key_bytes = (
                private_key_pem.encode("utf-8")
                if isinstance(private_key_pem, str)
                else bytes(private_key_pem)
            )

        passphrase = payload.get("passphrase")
        passphrase_bytes = passphrase.encode("utf-8") if passphrase else None

        try:
            private_key = serialization.load_pem_private_key(
                raw_key_bytes,
                password=passphrase_bytes,
            )
        except Exception as exc:
            return build_result(
                False,
                error=f"Failed to load private key: {exc}",
                activity_key=self.activity_key,
            )

        try:
            # Read PDF bytes and compute document SHA-256 digest
            with open(resolved_path, "rb") as f:
                pdf_bytes = f.read()

            digest = hashes.Hash(hashes.SHA256())
            digest.update(pdf_bytes)
            document_hash = digest.finalize().hex()

            # Sign based on key type
            if isinstance(private_key, rsa.RSAPrivateKey):
                sig_bytes = private_key.sign(
                    pdf_bytes,
                    padding.PKCS1v15(),
                    hashes.SHA256(),
                )
                algo = "SHA256withRSA"
            elif isinstance(private_key, ec.EllipticCurvePrivateKey):
                sig_bytes = private_key.sign(
                    pdf_bytes,
                    ec.ECDSA(hashes.SHA256()),
                )
                algo = "SHA256withECDSA"
            else:
                return build_result(
                    False,
                    error=f"Unsupported key type '{type(private_key).__name__}'. Only RSA and ECDSA keys are supported.",
                    activity_key=self.activity_key,
                )

            b64_sig = base64.b64encode(sig_bytes).decode("ascii")

            # Save detached signature file alongside output
            output_filename = payload.get("output_filename")
            dest_sig_path = get_output_path(output_filename, default_prefix="signed", extension=".sig")
            with open(dest_sig_path, "w", encoding="utf-8") as sf:
                sf.write(b64_sig)

            sig_s3 = upload_pdf_output_to_s3(dest_sig_path, activity_key=self.activity_key)
            s3_ref = extract_s3_ref(file_input)
            return build_result(
                True,
                data={
                    "status": "success",
                    "file": s3_ref["s3_uri"] if s3_ref else str(resolved_path),
                    "signature_file": sig_s3["file"],
                    "s3_uri": sig_s3.get("s3_uri"),
                    "signature": b64_sig,
                    "algorithm": algo,
                    "document_hash": document_hash,
                    "signed_at": dt.datetime.now(dt.timezone.utc).isoformat(),
                },
                activity_key=self.activity_key,
            )
        except Exception as exc:
            return build_result(
                False,
                error=f"Failed to cryptographically sign PDF: {exc}",
                activity_key=self.activity_key,
            )
