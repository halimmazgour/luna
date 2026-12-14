from datetime import datetime

from registry import tool


@tool
def get_datetime() -> str:
    """Get the current local date, time and day of the week."""
    now = datetime.now().astimezone()
    return now.strftime("%A %d %B %Y, %H:%M:%S (%Z)")
