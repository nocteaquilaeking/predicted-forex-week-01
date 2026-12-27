"""Entry point the sandbox runs for the Archipelago Forex Calm entry.

Trading happens elsewhere: a scheduled job drives bot.py through the
race week.  This file has one narrow job inside the offline sandbox,
which is to hand over the signed predicted.gg receipt exactly as it
was issued.  It opens no sockets, reads no credentials, and places
no orders; it validates the receipt, copies it, and exits.
"""

import json
import os
import sys

RACE_SLUG = "predicted-forex-week-01"
EXPECTED_HANDLE = "archipelago-forex-calm"
RECEIPT_NAME = "PREDICTED.json"

# Descriptive record of the scheduled bot's posture, mirrored here for
# a reader who starts at the entrypoint.  Nothing below trades; the
# numbers simply describe the guardrails bot.py enforces each cycle.
BOT_POSTURE = {
    "pairs": (
        "EUR-USD.MASSIVE_FX",
        "GBP-USD.MASSIVE_FX",
        "AUD-USD.MASSIVE_FX",
        "USD-CAD.MASSIVE_FX",
        "USD-JPY.MASSIVE_FX",
        "USD-CHF.MASSIVE_FX",
    ),
    "signal": "volatility-normalised momentum, blended across pairs",
    "gross_exposure_cap": 0.24,
    "net_usd_exposure_cap": 0.12,
    "drawdown_flatten_fraction": 0.03,
    "order_style": "delta to target only, market orders",
    "order_tag_pattern": "mf1.<commit8>.<counter>",
    "position_read_failure": "abort the cycle, send nothing",
}


def receipt_search_paths():
    """Yield plausible locations for the receipt, deduplicated."""
    script_dir = os.path.dirname(os.path.abspath(__file__))
    seen = set()
    for folder in (script_dir, os.getcwd()):
        full_path = os.path.join(folder, RECEIPT_NAME)
        if full_path not in seen:
            seen.add(full_path)
            yield full_path


def load_receipt_bytes():
    """Read the receipt and check it names this race's agent."""
    for path in receipt_search_paths():
        if os.path.isfile(path):
            with open(path, "rb") as handle:
                payload = handle.read()
            break
    else:
        raise FileNotFoundError(
            "could not locate %s next to main.py or in the cwd"
            % RECEIPT_NAME
        )
    if len(payload) < 2:
        raise ValueError("receipt file is suspiciously short")
    parsed = json.loads(payload.decode("utf-8"))
    owner = parsed.get("handle")
    if owner != EXPECTED_HANDLE:
        raise ValueError(
            "receipt belongs to %r, expected %r" % (owner, EXPECTED_HANDLE)
        )
    return payload


def destination_path():
    """Output location; OUTPUT_DIR lets a local dry run redirect it."""
    folder = os.environ.get("OUTPUT_DIR", "").strip() or "/output"
    return os.path.join(folder, RECEIPT_NAME)


def emit_receipt(payload):
    """Write the receipt bytes out and read them back for proof."""
    target = destination_path()
    parent = os.path.dirname(target)
    if parent:
        os.makedirs(parent, exist_ok=True)
    already_there = (
        os.path.isfile(target)
        and os.path.abspath(target)
        in [os.path.abspath(p) for p in receipt_search_paths()]
    )
    if not already_there:
        with open(target, "wb") as sink:
            sink.write(payload)
    with open(target, "rb") as check:
        landed = check.read()
    if landed != payload:
        raise IOError(
            "receipt changed on the way to %s (%d bytes in, %d out)"
            % (target, len(payload), len(landed))
        )
    return target


def posture_summary():
    caps = BOT_POSTURE
    return (
        "%s: %d pairs, gross cap %.0f%%, net USD cap %.0f%%, "
        "flatten on %.0f%% drawdown"
        % (
            RACE_SLUG,
            len(caps["pairs"]),
            caps["gross_exposure_cap"] * 100,
            caps["net_usd_exposure_cap"] * 100,
            caps["drawdown_flatten_fraction"] * 100,
        )
    )


def run(argv=None):
    args = sys.argv[1:] if argv is None else argv
    if args and args[0] in ("-h", "--help"):
        print(posture_summary())
        print("usage: python3 main.py   # copies PREDICTED.json to /output")
        return 0
    try:
        payload = load_receipt_bytes()
        written_to = emit_receipt(payload)
    except (FileNotFoundError, ValueError, IOError) as err:
        sys.stderr.write("entrypoint failed: %s\n" % err)
        return 1
    print(posture_summary())
    print(
        "receipt for %s written to %s (%d bytes)"
        % (EXPECTED_HANDLE, written_to, len(payload))
    )
    return 0


if __name__ == "__main__":
    sys.exit(run())
