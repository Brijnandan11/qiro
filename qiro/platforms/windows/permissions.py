"""Windows microphone availability and privacy guidance."""
from __future__ import annotations


def microphone_status() -> tuple[bool, str]:
    """Return (usable, message) for the default Windows microphone."""
    try:
        from qiro.platforms.windows import audio

        devices = audio.list_input_devices()
    except Exception as exc:
        return False, str(exc)
    if not devices:
        return (
            False,
            "No microphone was found. Connect a microphone and check "
            "Settings > Privacy & security > Microphone.",
        )
    default = next((d for d in devices if d.get("default")), devices[0])
    return True, f"Microphone ready: {default['name']}"


def permission_help() -> str:
    return (
        "If recording fails, open Windows Settings > Privacy & security > "
        "Microphone and allow desktop apps to access the microphone. "
        "Also check Sound settings that an input device is enabled."
    )
