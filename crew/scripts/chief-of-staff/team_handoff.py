"""The direct-message hand-off job (D-159) in this profile, with this profile's own bot and token. The code is shared:
crew/scripts/common/team_handoff.py."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "common"))
import team_handoff  # noqa: E402

if __name__ == "__main__":
    team_handoff.main()
