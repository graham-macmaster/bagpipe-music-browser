"""The names and addresses other devices at home can use for this computer."""

import socket
import subprocess


def _local_name() -> str:
    try:
        found = subprocess.run(
            ["scutil", "--get", "LocalHostName"], capture_output=True, text=True, check=True
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        found = ""
    return (found or socket.gethostname()).lower().removesuffix(".local")


def _address() -> str | None:
    """This computer's address on the network it would use. Nothing is sent."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        try:
            probe.connect(("192.0.2.1", 80))
        except OSError:
            return None
        return str(probe.getsockname()[0])


def lan_hosts() -> tuple[str, list[str]]:
    """The name to tell the user, and every name the server should answer to."""
    preferred = f"{_local_name()}.local"
    address = _address()
    return preferred, ["localhost", "127.0.0.1", preferred, *([address] if address else [])]
