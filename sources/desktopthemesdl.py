"""desktopthemes.co second pass: keeps download links that have a Wayback capture (see sources/vsites.py)."""
from sources.vsites import resolve_desktopthemes


def scrape():
    return resolve_desktopthemes()
