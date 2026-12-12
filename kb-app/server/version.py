"""Application version lookup shared by the service and maintenance tools."""
import os


def current_version():
    configured = (os.environ.get("KB_VERSION") or "").strip()
    if configured:
        return configured
    version_file = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "VERSION")
    try:
        with open(version_file, "r", encoding="utf-8") as handle:
            version = handle.read().strip()
    except OSError:
        version = ""
    return version or "0.1"
