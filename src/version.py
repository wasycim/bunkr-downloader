"""Uygulama surum ve sahip bilgileri."""

from typing import Literal, NamedTuple


class VersionInfo(NamedTuple):
    """Anlamsal surum numarasi yapisi."""

    major: int
    minor: int
    micro: int
    release_level: Literal["alpha", "beta", "final"]


version_info = VersionInfo(major=1, minor=0, micro=0, release_level="final")
is_prerelease = version_info.release_level != "final"

__author__ = "wasycim"
__title__ = "bunkr-final"
__version__ = (
    f"{version_info.major}.{version_info.minor}.{version_info.micro}"
    + (f"-{version_info.release_level}" if is_prerelease else "")
)


def get_version_string() -> str:
    """Ekranda ve --version ciktisinda gosterilen surum metnini dondurur."""
    return f"{__title__} v{__version__} - {__author__}"
