"""External integration adapters (Firebase Admin SDK today; APNs / WebPush / SMS in future modules)."""

from app.integrations.firebase_client import (
    AppFactory,
    CredentialsFactory,
    FirebaseClient,
    FirebaseConfigurationException,
    FirebaseCredentialException,
    FirebaseInitializationException,
    get_firebase_client,
    set_firebase_client,
)
from app.integrations.firebase_config import (
    FIREBASE_CREDENTIALS_MAX_LENGTH,
    FIREBASE_CREDENTIALS_MIN_LENGTH,
    FIREBASE_NAME_MAX_LENGTH,
    FIREBASE_NAME_MIN_LENGTH,
    FirebaseConfig,
)
from app.integrations.firebase_health import FirebaseHealth

__all__ = [
    "FIREBASE_CREDENTIALS_MAX_LENGTH",
    "FIREBASE_CREDENTIALS_MIN_LENGTH",
    "FIREBASE_NAME_MAX_LENGTH",
    "FIREBASE_NAME_MIN_LENGTH",
    "AppFactory",
    "CredentialsFactory",
    "FirebaseClient",
    "FirebaseConfig",
    "FirebaseConfigurationException",
    "FirebaseCredentialException",
    "FirebaseHealth",
    "FirebaseInitializationException",
    "get_firebase_client",
    "set_firebase_client",
]
