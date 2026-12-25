# Offence Discovery

Use this reference during the discovery phase before final candidate confirmation. The goal is to avoid missing visible offences while still keeping weak observations out of the final report.

## Required Scan Pass

For each video set:

1. Create broad front and rear contact sheets at about 1 fps.
2. Create parking candidate sheets for every clip pair that has roadside parked/stopped vehicles, edge lines, lane dividers, bus lanes, construction areas, bus stops, yellow boxes, or signs.
3. Review every parking window and fill `parking_review_audit.tsv`.
4. Inventory markings in each window:
   `double yellow`, `solid white divider`, `bus lane`, `yellow box`, `white zig-zag (zebra controlled)`, `yellow zig-zag`, `arrows`, `curb/edge markings`, `signs`.
5. List every vehicle near those markings, including opposite-side vehicles.
6. Promote a vehicle to `candidates.tsv` when the marking and vehicle relationship could support an offence, even if plate verification is not complete.

## Route from observed behaviour

Use the registry for the matching family. Open parking for stationary roadside vehicles near a restriction, bus lanes for travel within marked bus lanes, signals for a turn during a relevant red signal, and lane discipline for markings, direction, changed lanes or obstruction. For sustained rightmost-lane travel with a visible open road ahead and a possible opportunity to move left, open road hogging. Keep each observation as a candidate until the family checklist and shared evidence rules support a decision.
