# Parking and stopping

Track the vehicle against fixed roadside features across frames as the camera moves. Inventory other nearby vehicles. Record the relevant marking, position and stationary evidence in the parking audit. Scan from first visibility to closest approach, then inspect adjacent originals for the offence view.

## Stopping or Parking in White Zig-Zag Zebra-Controlled Area

Required evidence:

- Identify the white **zig-zag** approach markings along the road. These delineate a zebra-crossing controlled stretch where stopping, waiting and parking are prohibited; the black-and-white crossing stripes need not appear in the same frame as the offender.
- Establish the vehicle's position within that marked stretch using same-frame markings, or an adjacent-frame sequence that tracks the same marking/vehicle relationship. If the user explicitly confirms that the vehicle is within the white-zig-zag-controlled stretch, record that confirmation as the location anchor.
- Show the vehicle stationary across multiple frames, or use an explicit user confirmation that it was parked; distinguish an unlawful stop from stopping required to yield, avoid a collision or satisfy another applicable exception.
- Verify the offender and its full plate **independently**, from 3+ consistent original-source frames for a plate longer than six characters; use paired front/rear footage when available.
- Use `park_zebra`. In `notes`, distinguish `user confirmed zone`, `marking visible`, `vehicle stopped/parked`, and `plate verified` as separate evidence facts.

Avoid:

- Requiring a zebra-crossing stripe or beacon in the final still when the white zig-zag approach marking already proves the road restriction; provide separate crossing/marking context frames as needed.
- Misidentifying a plain continuous white kerb/edge line, centre divider, or yellow zig-zag as the white-zig-zag zebra-controlled marking.
- Treating a check-digit pass or an unconfirmed plate guess as visual verification.

Extend the sequence to before the first pedestrians and after the last pedestrians where available. Compare the rider or driver, vehicle position, kerb and crossing across both cameras. A foot down or brake lamp alone cannot establish voluntary parking. If yielding accounts for the entire visible stop, discard. Where a separate kerbside stop remains plausible and its purpose unresolved, record `needs_user_review` with the precise missing interval or fact.

## Illegal Parking on Double Yellow Lines

Required evidence:

- The vehicle is stationary across multiple frames, or user explicitly confirms it is parked.
- Double yellow lines are visible beside or under the vehicle.
- The vehicle is not merely part of slow traffic or stopping momentarily.
- Plate is clear in the same camera or confirmed from paired front/rear footage.

Avoid:

- Using a single frame to infer parking.
- Reporting the wrong parked vehicle when multiple vehicles appear near the markings.
- Cropping out the double yellow lines from the final screenshot.

## Parked on Lane With Solid White Line Divider

Required evidence:

- The vehicle is stationary in or beside a lane.
- A solid white divider line is visible and relevant to the parked position.
- The vehicle is not simply queued, filtering, or passing through.
- The screenshot shows both the vehicle and the lane-divider context where possible.

Avoid:

- Treating lane markings as the offence without proving the vehicle is parked.
- Assigning a plate from a nearby moving vehicle.

## Other registered parking slugs

For stop_dbl_yel_zigzag verify the yellow zig-zag pattern and the stop in that stretch. For ill_park document the actual restriction and why it applies before using the catch-all.
