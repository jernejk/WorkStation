# Refresh frequency for WorkStation 0.9.3

## Problem and users

[WorkStation #239](https://gitea.strant.casa/loryanstrant/WorkStation/issues/239) asks for less frequent automatic collection to control usage. People using the Windows desktop app need a saved choice in Settings, not another setup step.

## Design and flow

1. Open Settings > WorkStation > Collection (also reachable through `/settings#collection`).
2. Below the collection status, show a labelled **Refresh every** dropdown and the existing primary **Save** button style. Choices: **15 minutes**, **30 minutes**, **1 hour**, **2 hours**, **4 hours**. Keep the existing **Run now** action.
3. Explain: **Longer intervals check for new information less often. Run now still checks immediately.** Do not promise an exact usage or cost reduction.
4. Save persists the choice in the existing saved app settings. The worker adopts the setting without a restart, within the existing settings-refresh window (normally a minute while idle). An active collection finishes normally. The next automatic run is due relative to the latest run's request time, matching current scheduling behaviour; shortening an interval may make a run due immediately. Manual runs remain immediate.
5. While loading, show **Loading refresh frequency...** and disable saving. While saving, disable duplicate submissions and show **Saving...**. Confirm **Saved. Automatic refresh is every <interval>. The collector picks this up within a minute when idle.** An error says the frequency could not be confirmed and retains the selected value for retry (a lost response can follow a successful save). Do not replace pending edits during periodic status updates or tab switches.
6. Preserve existing environment defaults for installations that have not saved a choice, including custom intervals. Show a nonstandard existing interval as a read-only current-value option until one of the supported choices is selected; never silently change existing configuration. Saved values take precedence. New installs retain 15 minutes.

## Options

Recommended: dropdown with explicit Save in Collection. Compact and consistent with neighbouring Settings forms; an accidental selection is not immediately applied.

Alternative: five radio choices with immediate save. All choices are visible, but lengthens the Collection card and changes scheduling on a single click. Not recommended.

## Acceptance criteria

- [x] Settings offers exactly the five supported new choices; setup has no interval control.
- [x] Save/read/restart retains each supported choice and does not overwrite unrelated saved settings.
- [x] Invalid, boolean, fractional and out-of-range saved interval inputs are rejected without changing effective settings.
- [x] Missing saved preference uses the existing environment default; custom environment defaults are not silently overwritten.
- [x] The worker in a separate process loads the saved choice and schedules against that interval; boundary timing and both longer/shorter interval changes are tested.
- [x] Manual runs are served regardless of interval; active collection is not cancelled.
- [x] Status reflects the effective interval after settings are loaded; UI drafts survive status polling and Settings-tab switches.
- [x] Loading, saving, success and failed-save feedback are accessible and factual; failed saves can be retried.
- [x] The existing styling and navigation are preserved; the running built screen is exercised at desktop 1440 x 1000 with fictional data and no horizontal overflow.
- [x] Automated Python checks, frontend build and one independent implementation review are completed with any pre-existing failures distinguished.
- [x] The change is documented under Unreleased for the intended 0.9.3 release; no version tag, Windows release build or publication is performed.

## Integration and verification

Reuse `saw.appconfig` persistence and worker refresh, the app-settings API, and the existing Collection card. Keep API validation explicit and retain unrelated values on partial updates. No new database migration is needed.

Tests: parameterised API and saved-state round trips, new-process load, invalid values, defaults/custom defaults, and worker due/not-due boundary tests with fictional runs and controlled time. Drive the Settings control in the demo through save, reload, tab navigation, delayed/failed requests and retry. Check the actual served preference and status, not merely success text. Run the full Python gate and frontend build; check the full diff once independently before merging.

Desktop only per `.agent/screens.yaml`; WorkStation has no mobile counterpart in this scope. The five fixed options do not need list sorting or filtering.

## Design preview

Hand-edited from the existing WorkStation Settings preview with its real compiled stylesheet, logo and SVG icons. Browser rendering preserves those assets. The [desktop preview](refresh-frequency/settings-preview.png) was explicitly approved before product implementation. A mock does not count as built-screen verification.

## Boundaries

Do not change individual source-specific collection throttles, background history backfill, update checks, telemetry, live Azure resources, or existing release assets. This preference controls the normal collection schedule only; do not imply all background work or all usage stops between scheduled collections.

[WorkStation #174](https://gitea.strant.casa/loryanstrant/WorkStation/issues/174) is checked separately. Closure requires real Windows launcher and installer signatures, intended publisher and timestamps, not just an Active Azure profile or configured workflow.


## Verification

The approved preview was retained before implementation. The frontend builds. The final full Python gate reports 653 passed, 11 skipped and the same five previously documented failures: the Windows-protection expectations in test_copilot_usage, test_model_settings and test_setup, and meeting-count expectations in test_background_bookings and test_today. The full suite is not reported as green. All 39 new refresh-frequency tests pass, covering all supported values, strict input validation and atomic failure, custom environment defaults, reset and unrelated-value retention, a separate-process settings load, scheduling boundaries, longer/shorter interval changes, manual runs, naive/aware timestamps and saving while a synchronous worker collection finishes normally. These checks ran with SQLite; a live Postgres run was not performed for this feature.

The retained fictional-demo browser regression passes all five real API saves, unsaved selection across polling and tabs, explicit-save-only behaviour, slow-save feedback, rejected writes and retry, successful server commit with a lost browser response and idempotent retry, reload persistence and Run now. Additional driven checks pass for loading, load failure/retry, a custom existing interval, keyboard focus, and light/dark layout. Both final PNGs and the page layout were measured at 1440 x 1000 with no horizontal overflow. The initial loading check reused the same address without a forced reload; it was corrected to force a reload before observing loading. No product change was needed for that test correction.

One independent helper reviewed the complete implementation diff and relevant changed files and found no concrete defects. Its three named test gaps (timezone forms, active collection and a committed save with a lost response) were filled and exercised afterwards without a second review. A visual consultant found no clipping in the new dropdown or confirmation; existing sidebar scrolling and disabled-button styling were left unchanged. No shared CSS was changed.

The public-release setup was rechecked against current issue comments, GitHub releases and build history. The latest release/build remains 0.9.2; no new signed launcher/installer was available for inspection. Issue 174 remains open with an evidence comment. No Windows release build, version tag, publication, Azure change or shared-service restart was performed.
