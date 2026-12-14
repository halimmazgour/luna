"""Open a set of apps in one go. The sets live in config.WORKSPACES."""

import time

import config
from registry import tool
from tools.pc import open_app


@tool(action=True)
def setup_workspace(name: str = "work") -> str:
    """Set up a workspace: open all of its apps at once. Use for "set up my workspace", "get me ready for work".

    Args:
        name: Which workspace, e.g. "work". Defaults to "work".
    """
    key = name.lower().strip()
    if key not in config.WORKSPACES:
        known = ", ".join(config.WORKSPACES)
        raise LookupError(f"No workspace called '{name}'. Known: {known}. Add one in WORKSPACES in config.py.")
    opened, failed = [], []
    for app in config.WORKSPACES[key]:
        try:
            open_app(app)
            opened.append(app)
            time.sleep(0.5)  # small gap so the windows don't fight for focus
        except Exception as e:
            failed.append(f"{app} ({e})")
    result = f"Workspace '{key}': opened {', '.join(opened) or 'nothing'}."
    if failed:  # an error, so Luna explains instead of just saying "Done."
        raise RuntimeError(f"{result} Couldn't open: {'; '.join(failed)}.")
    return result
