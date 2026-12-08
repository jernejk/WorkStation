# Review: Schedule done video

**Status:** final, for PR #26 (end card: PR #26 and its link). Rendered, checked by eye and measured. Nobody has watched it at normal speed yet. It's silent, so there's nothing to listen to.

## Creative calls

- **Footage:** the real app on the demo world, at 1920×1080. The page is zoomed 1.33×, so a 1440 px layout is drawn sharp at 1080p and never upscaled.
- **Captions:** they sit in the sidebar column, so they never cover the action. Caption text is 40 px and the sub-line 28 px at 1080p. The cards' headline is 140 px and their second line 60 px.
- **Evidence rail:** bottom centre, on every frame. It reads "Local build · demo data · Microsoft 365 simulated", because the booking goes to a stand-in calendar (`world.FakeMcp`).
- **Pointer:** glides to each target and ripples on a real click. After a click, it's moved aside so it doesn't sit on a caption.
- **Speed:** the footage plays at 1.1×, to keep the film at 29 s, within the done-video range of 15–30 s.
- **Sound:** silent. No licensed music bed is approved for this brand.

## Measured

- **Format:** H.264 (High), yuv420p, 1920×1080, 30 fps, faststart, no audio track, 29.03 s, 6.7 MB (`schedule-done.mp4`). A web copy at CRF 30 is 1.1 MB (`schedule-done-web.mp4`); the poster is a frame at 17.6 s.
- **Phone width:** read at 844 px. The captions and the key facts in the footage can be read there: "Suggested · Mon, 4 Jan, 9:00 am", "Everyone free", "Mei: free" and the Booked notice.

## Looked at

- **Contact sheets** at 1 frame a second (`sheet-preview.png`, and the final `sheet-final.png`).
- **Frame checks:** both notices are clear of the rail, and no caption covers a button while it's clicked.

## Not checked

- **Playback** at normal speed in a browser or on GitHub.
- **An independent read of the on-screen text** by a different model family or a person. The claim table's numbers are dates and a duration, checked against the code and tests listed in BRIEF.md. The PR number on the end card (#26) matches GitHub.

## Weakest shot

The page change from Today to Asked of me, at about 12 s. The list redraws while the caption changes, which is a little busy for a second.
