# UI-FID-01D — Home acceptance scope

Base: 052368cdebe2871cd445e43c5d1e333f7a690add
Frozen SR05 baseline: d4cf4792798eba3e52e4c6dd0abbc0665bdce55e.
01A #147, 01B #148, 01C #149: exact-head CI 3/3 each. Physical acceptance remains open.

This implementation adds a factual feature strip, home-scoped responsive refinements and mocked browser checks for 320/390/768/1440 CSS-pixel viewports, all seven module routes and return navigation, and both Hero shortcuts. Existing authorization, runtime game/poll logic, infrastructure and release thresholds remain unchanged. CI invokes the new test file in the existing controlled browser suite.

Physical gate: compare exact built candidate against the Master Design on desktop and actual phones; check all seven cards, header shortcuts, Hero shortcuts, long account text, keyboard focus, mobile portrait/landscape and no unintended game/event creation. Re-run affected SR05 physical checks. Mocked routes do not prove real authorization, mobile networking or target capacity. No physical or live GO claim. No merge/deploy until accepted. CI and final closure record pending.
