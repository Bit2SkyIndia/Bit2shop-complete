import frappe
import base64
import json
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)
from cryptography.hazmat.primitives import serialization

PRIVATE_KEY_CONF = "bit2shop_licence_private_key"
PUBLIC_KEY_CONF = "bit2shop_licence_public_key"


def ensure_signing_keys():
    if frappe.conf.get(PRIVATE_KEY_CONF) and frappe.conf.get(PUBLIC_KEY_CONF):
        return frappe.conf.get(PUBLIC_KEY_CONF)

    private_key = Ed25519PrivateKey.generate()
    priv_bytes = private_key.private_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PrivateFormat.Raw,
        encryption_algorithm=serialization.NoEncryption(),
    )
    pub_bytes = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )

    priv_b64 = base64.b64encode(priv_bytes).decode()
    pub_b64 = base64.b64encode(pub_bytes).decode()

    from frappe.installer import update_site_config

    update_site_config(PRIVATE_KEY_CONF, priv_b64)
    update_site_config(PUBLIC_KEY_CONF, pub_b64)
    frappe.conf[PRIVATE_KEY_CONF] = priv_b64
    frappe.conf[PUBLIC_KEY_CONF] = pub_b64
    return pub_b64


def get_public_key():
    return frappe.conf.get(PUBLIC_KEY_CONF)


def _canonical(data):
    return json.dumps(data, sort_keys=True, separators=(",", ":")).encode()


def sign_payload(data):
    priv_b64 = frappe.conf.get(PRIVATE_KEY_CONF)
    if not priv_b64:
        frappe.throw("Licence signing keys are not set up on this site")
    private_key = Ed25519PrivateKey.from_private_bytes(base64.b64decode(priv_b64))
    signature = private_key.sign(_canonical(data))
    return base64.b64encode(signature).decode()


def verify_payload(data, signature_b64):
    pub_b64 = frappe.conf.get(PUBLIC_KEY_CONF)
    if not pub_b64:
        return False
    public_key = Ed25519PublicKey.from_public_bytes(base64.b64decode(pub_b64))
    try:
        public_key.verify(base64.b64decode(signature_b64), _canonical(data))
        return True
    except Exception:
        return False
