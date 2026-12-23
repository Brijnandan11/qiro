"""Dictation lifecycle states (shared with the platform adapters)."""
from __future__ import annotations

from enum import Enum


class DictationState(str, Enum):
    IDLE = "idle"
    STARTING = "starting"
    RECORDING = "recording"
    STOPPING = "stopping"
    AUDIO_READY = "audio_ready"
    PROCESSING = "processing"
    COMPLETED = "completed"
    ERROR = "error"
    CANCELLED = "cancelled"


ACTIVE_STATES = {
    DictationState.STARTING,
    DictationState.RECORDING,
    DictationState.STOPPING,
    DictationState.AUDIO_READY,
    DictationState.PROCESSING,
}
IDLE_LIKE = {DictationState.IDLE, DictationState.COMPLETED, DictationState.ERROR, DictationState.CANCELLED}
