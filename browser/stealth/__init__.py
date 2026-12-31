"""Optional anti-bot-detection compatibility layer.

Isolated submodule -- NOT part of the core client. See README.md
in this directory for what it does, when to use it, and the
honest limits.
"""

from .stealth import (  # noqa: F401
    get_site_stealth_config,
    get_recommended_level,
    test_detection,
    human_delay,
    human_typing,
    human_mouse_move,
    human_scroll,
    show_level_info,
    check_domain,
    apply_stealth,
)
