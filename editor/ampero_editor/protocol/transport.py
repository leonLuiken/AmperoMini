"""MIDI transport abstraction and Linux ALSA USB-MIDI backend via python-rtmidi."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Callable, Sequence

from . import constants as C

MidiCallback = Callable[[bytes], None]


class MidiTransport(ABC):
    """Bidirectional MIDI message transport (SysEx + CC + PC)."""

    def __init__(self) -> None:
        self._callback: MidiCallback | None = None

    def set_receive_callback(self, cb: MidiCallback | None) -> None:
        self._callback = cb

    def _emit(self, data: bytes) -> None:
        if self._callback is not None:
            self._callback(data)

    @property
    @abstractmethod
    def name(self) -> str:
        ...

    @property
    @abstractmethod
    def is_open(self) -> bool:
        ...

    @abstractmethod
    def open(self) -> None:
        ...

    @abstractmethod
    def close(self) -> None:
        ...

    @abstractmethod
    def send(self, data: bytes) -> None:
        ...


def list_midi_ports() -> tuple[list[str], list[str]]:
    """Return (input_port_names, output_port_names) via ALSA / python-rtmidi."""
    try:
        import rtmidi  # type: ignore
    except ImportError:
        return [], []
    midi_in = rtmidi.MidiIn()
    midi_out = rtmidi.MidiOut()
    try:
        return list(midi_in.get_ports()), list(midi_out.get_ports())
    finally:
        midi_in.delete()
        midi_out.delete()


def find_ampero_ports() -> tuple[str | None, str | None]:
    """Auto-detect matching Ampero Mini MIDI input and output port names."""
    in_ports, out_ports = list_midi_ports()
    hint = C.USB_MIDI_PORT_HINT.lower()
    in_match = next((p for p in in_ports if hint in p.lower()), None)
    out_match = next((p for p in out_ports if hint in p.lower()), None)
    return in_match, out_match


class RtMidiTransport(MidiTransport):
    """Real USB-MIDI transport backed by python-rtmidi (ALSA sequencer on Linux)."""

    def __init__(self, in_port_name: str, out_port_name: str) -> None:
        super().__init__()
        self._in_port_name = in_port_name
        self._out_port_name = out_port_name
        self._midi_in = None
        self._midi_out = None
        self._open = False

    @property
    def name(self) -> str:
        return f"USB-MIDI ({self._out_port_name})"

    @property
    def is_open(self) -> bool:
        return self._open

    def open(self) -> None:
        import rtmidi  # type: ignore

        self.close()
        midi_in = rtmidi.MidiIn(name="AmperoMiniEditorIn")
        midi_out = rtmidi.MidiOut(name="AmperoMiniEditorOut")
        # CRITICAL: Do NOT ignore SysEx messages!
        midi_in.ignore_types(sysex=False, timing=True, active_sense=True)

        in_ports = midi_in.get_ports()
        out_ports = midi_out.get_ports()
        if self._in_port_name not in in_ports:
            midi_in.delete()
            midi_out.delete()
            raise RuntimeError(f"MIDI input port not found: {self._in_port_name}")
        if self._out_port_name not in out_ports:
            midi_in.delete()
            midi_out.delete()
            raise RuntimeError(f"MIDI output port not found: {self._out_port_name}")

        midi_in.open_port(in_ports.index(self._in_port_name))
        midi_out.open_port(out_ports.index(self._out_port_name))
        midi_in.set_callback(self._on_rtmidi_msg)

        self._midi_in = midi_in
        self._midi_out = midi_out
        self._open = True

    def _on_rtmidi_msg(self, event: tuple[Sequence[int], float], _data=None) -> None:
        msg, _delta = event
        if msg:
            self._emit(bytes(msg))

    def send(self, data: bytes) -> None:
        if not self._open or self._midi_out is None:
            raise RuntimeError("MIDI transport is not open")
        self._midi_out.send_message(list(data))

    def close(self) -> None:
        self._open = False
        if self._midi_in is not None:
            try:
                self._midi_in.cancel_callback()
                self._midi_in.close_port()
                self._midi_in.delete()
            except Exception:
                pass
            self._midi_in = None
        if self._midi_out is not None:
            try:
                self._midi_out.close_port()
                self._midi_out.delete()
            except Exception:
                pass
            self._midi_out = None
