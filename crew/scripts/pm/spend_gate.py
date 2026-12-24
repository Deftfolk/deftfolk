"""Pre-run spend gate for the PM's monitor jobs (D-128). Hermes runs it after the monitor saw a change; when
the PM is over a cap or its spend is unavailable, the last line is {"wakeAgent": false} and no model runs.
The shared meter is mounted beside this folder (crew/scripts/common); without it the gate holds, never opens."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "common"))
PERSONA = "pm"

if __name__ == "__main__":
    try:
        import spend
    except ImportError:
        print(f"SPEND {PERSONA} held: the spend meter is not mounted")
        print('{"wakeAgent": false}')
    else:
        spend.print_gate("pm")
