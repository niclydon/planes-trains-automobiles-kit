#!/bin/sh
# privacy_scan.sh - prove the public tree carries nothing private.
#
# Run from the repo root before every publish (AGENT_GUIDE.md
# ch. 11 makes it an acceptance check). It greps the tree for
# the identifier classes that must never ship: real people's
# names and handles, a real home's location or address
# fragments, private network addresses, estate hostnames and
# paths, and credential-shaped strings.
#
# Three deliberate exceptions, all reviewed by hand:
#   - The fictional example's neighbourhood centroid in
#     examples/ is allowed; the scan still forbids any more
#     precise location pattern there (see ADDRESS below).
#   - src/flights/airport_index.json is excluded by name below:
#     it is generated verbatim from the public-domain OurAirports
#     dataset by scripts/build_airport_index.py, and the world's
#     public geography contains places (Quincy in Illinois and
#     California, Wollaston Lake in Saskatchewan, Furnace Creek
#     in Death Valley) whose names collide with the identifier
#     patterns without being this project's identifiers. Review
#     for that file happens at the builder and the source data,
#     not by grepping 28,000 public place names. Every
#     hand-written file is scanned in full.
#   - The word "example" credentials like OPENSKY_CLIENT_ID are
#     environment variable NAMES, which are fine; credential
#     VALUES are what the CRED patterns hunt.
#
# Exit code 0 = clean. Any hit prints and fails the scan; a
# human reviews every hit before overriding, and an override
# means editing this list in the open, never ignoring output.

set -u
cd "$(dirname "$0")/.."
FAIL=0

scan() {
    label="$1"; pattern="$2"
    hits=$(grep -rInE "$pattern" \
        --exclude-dir=.git --exclude=.git --exclude-dir=__pycache__ \
        --exclude-dir=.pytest_cache --exclude-dir=data \
        --exclude=privacy_scan.sh --exclude=airport_index.json \
        . 2>/dev/null)
    if [ -n "$hits" ]; then
        echo "HIT [$label]"
        echo "$hits" | head -n 20
        FAIL=1
    fi
}

# Names, handles, places tied to a real person.
scan "names/handles" 'niclydon|Lydon|Quincy|Wollaston|North Quincy|JFK/UMass'
# Private network space and estate infrastructure.
scan "private networks" '192\.168\.|100\.105\.|10\.10\.|tailnet|tailscale'
scan "estate paths/hosts" '/services/|/home/hatch|/home/niclydon|secrets-vault|furnace'
# The estate's original service ports (the kit uses 8077/8078).
scan "estate ports" '\b7941\b|\b7943\b'
# Credential-shaped values (names of env vars are fine).
scan "credential shapes" 'ghp_[A-Za-z0-9]{20,}|sk-[A-Za-z0-9]{16,}|-----BEGIN [A-Z ]*PRIVATE KEY-----|Bearer [A-Za-z0-9._-]{20,}|AKIA[A-Z0-9]{16}'
# Address-shaped precision anywhere, including the example:
# a street number + street name pattern has no business here.
scan "street addresses" '[0-9]{1,5} [A-Z][a-z]+ (St|Ave|Avenue|Street|Rd|Road|Blvd|Lane|Ln|Drive|Dr)\b'

if [ "$FAIL" -eq 0 ]; then
    echo "privacy scan: CLEAN"
else
    echo "privacy scan: HITS FOUND - do not publish"
fi
exit "$FAIL"
