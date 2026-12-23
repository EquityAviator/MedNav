"""Fixed local defaults for MedNav (Architecture §4.6, §6.1).

All values are loopback-only defaults. Runtime values are loaded from `.env`
via the configuration service (P0-4); nothing here should hardcode an active
LLM server or external FHIR URL.
"""

# --- Network bindings (fixed ports, loopback only) ---
BACKEND_HOST = "127.0.0.1"
BACKEND_PORT = 8000
FRONTEND_HOST = "127.0.0.1"
FRONTEND_PORT = 3000
FRONTEND_ORIGIN = f"http://{FRONTEND_HOST}:{FRONTEND_PORT}"

# --- Local HAPI FHIR (Docker, embedded H2) ---
HAPI_PORT = 8080
FHIR_BASE_URL_DEFAULT = f"http://127.0.0.1:{HAPI_PORT}/fhir"

# --- Reserved external local-LLM ports (documentation only; never hardcoded as active) ---
VLLM_PORT = 8001
LLAMACPP_PORT = 8081

# --- Context ceiling (enforced in code, not prompt; Architecture §4.2, SDLC §4.2) ---
MAX_CONTEXT_TOKENS = 3000

# --- Privacy ---
ALLOW_EXTERNAL_ENDPOINTS_DEFAULT = False
