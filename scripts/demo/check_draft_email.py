"""Check DraftEmail against the temporary demo. Use the Playwright environment from shoot.py.

    npm --prefix frontend run build
    python scripts/demo/check_draft_email.py [--screenshots]
"""

import argparse

from playwright.sync_api import Page, Route, expect, sync_playwright

from shoot import FEATURES, INIT, ME, Server, Shots, morning_tz


def check(page: Page, server: Server, screenshots: bool) -> None:
    # Exercise the real component and demo API, without reading or writing the system clipboard.
    page.add_init_script(INIT)
    page.add_init_script("""Object.defineProperty(navigator, 'clipboard', {
        value: {writeText: async text => { window.copied = text; }}
    })""")
    page.route("**/*", lambda route: route.continue_() if route.request.url.startswith(server.base + "/") else route.abort())
    shots = Shots(page, server)
    shots.go("/asks")
    row = shots.expand("Send the champion list and three training dates")
    row.locator('[title^="Reply by email"]').first.click()
    form = page.get_by_role("region", name="Draft an email")
    body = form.get_by_label("Email", exact=True)
    outlook = form.get_by_role("link", name="Open in Outlook")

    def button(name):
        return form.get_by_role("button", name=name, exact=True)

    def mode(name):
        return form.get_by_role("radio", name=name, exact=True)

    def save(label="Save to Outlook Drafts"):
        with page.expect_request("**/api/drafts/save") as request:
            button(label).click()
        expect(button("Saved")).to_be_disabled()
        expect(outlook).to_be_visible()
        return request.value.post_data_json

    # Switching before the first answer arrives leaves no previous draft to restore.
    held: list[Route] = []
    page.route("**/api/drafts/write", lambda route: held.append(route), times=1)
    button("Write it").click()
    expect(button("Writing…")).to_be_disabled()
    mode("Reply all").click()
    expect(button("Write it")).to_be_enabled()
    expect(form.get_by_role("status")).to_have_count(0)
    pending = held.pop()
    with page.expect_response("**/api/drafts/write"):
        pending.fulfill(response=pending.fetch())
    expect(body).to_have_count(0)
    mode("Reply").click()

    # Reply has one recipient. A change of mode must retire both the text and the actions.
    button("Write it").click()
    expect(form).to_contain_text("Reply to dana.whitfield@harbourside.example")
    button("Copy").click()
    assert page.evaluate("window.copied") == body.input_value()
    mode("Reply all").click()
    expect(form.get_by_role("status")).to_contain_text("out of date")
    expect(body).to_have_count(0)
    expect(form).not_to_contain_text("dana.whitfield@harbourside.example")
    for label in ("Copy", "Copied", "Save to Outlook Drafts"):
        expect(button(label)).to_have_count(0)
    mode("Reply").click()
    expect(body).to_be_visible()
    expect(form.get_by_role("status")).to_have_count(0)
    mode("Reply all").click()
    if screenshots:
        shots.snap(FEATURES, "email-draft-mode", target=form)
    button("Write again").click()
    expect(form).to_contain_text("nina.patel@harbourside.example")
    reply = save()
    assert reply["mode"] == "reply_all" and reply["reply_to"]
    assert set(reply["to"]) == {"dana.whitfield@harbourside.example", "nina.patel@harbourside.example"}

    # A late save only covers the snapshot sent. Keep typing, then undo back to that snapshot.
    edited = "Hi Dana and Nina,\n\nI've added the training dates to the list. See you both at 10.\n\nThanks,\nAlex"
    body.fill(edited)
    expect(outlook).to_have_count(0)
    expect(button("Save as new draft")).to_be_enabled()
    expect(form.get_by_role("status")).to_contain_text("new draft")
    if screenshots:
        shots.snap(FEATURES, "email-draft-changes", target=form)
    page.route("**/api/drafts/save", lambda route: held.append(route), times=1)
    button("Save as new draft").click()
    expect(button("Saving…")).to_be_disabled()
    expect(mode("New email")).to_be_disabled()
    body.fill(edited + " Morgan")
    pending = held.pop()
    assert pending.request.post_data_json["body"] == edited
    pending.fulfill(response=pending.fetch())
    expect(button("Save as new draft")).to_be_enabled()
    expect(outlook).to_have_count(0)
    expect(body).to_have_value(edited + " Morgan")
    body.fill(edited)
    expect(button("Saved")).to_be_disabled()

    # A slower Reply must not replace a newer New email, even if it comes back last.
    mode("Reply").click()
    page.route("**/api/drafts/write", lambda route: held.append(route), times=1)
    button("Write again").click()
    expect(button("Writing…")).to_be_disabled()
    mode("New email").click()
    button("Write again").click()
    subject = form.get_by_label("Subject", exact=True)
    to = form.get_by_label("To", exact=True)
    expect(subject).to_be_visible()
    expect(form.get_by_role("status")).to_have_count(0)
    expect(button("Save to Outlook Drafts")).to_be_enabled()
    pending = held.pop()
    with page.expect_response("**/api/drafts/write"):
        pending.fulfill(response=pending.fetch())
    subject.fill("Training dates")
    to.fill("nina.patel@harbourside.example")
    # Type the separator as a person would. Pasting a whole list can hide a lost delimiter.
    to.press("End")
    to.press_sequentially("; dana.whitfield@harbourside.example")
    expect(to).to_have_value("nina.patel@harbourside.example; dana.whitfield@harbourside.example")
    body.fill("Hi Nina, can you hold the rooms until midday?")
    button("Copy").click()
    assert page.evaluate("window.copied") == "Training dates\n\n" + body.input_value()
    new = save()
    assert new["mode"] == "new" and new["reply_to"] is None
    assert new["to"] == ["nina.patel@harbourside.example", "dana.whitfield@harbourside.example"]
    assert new["subject"] == subject.input_value()
    for field, change in ((subject, "New dates"), (to, "dana.whitfield@harbourside.example")):
        original = field.input_value()
        field.fill(change)
        expect(button("Save as new draft")).to_be_enabled()
        expect(outlook).to_have_count(0)
        field.fill(original)
        expect(button("Saved")).to_be_disabled()

    # The API truncates long lists and subjects. Don't mark a partial save as Saved.
    to.fill(", ".join(f"person{i}@kestrel.example" for i in range(21)))
    button("Save as new draft").click()
    expect(form.get_by_role("alert")).to_contain_text("20 people")
    to.fill(new["to"][0])
    subject.fill("x" * 201)
    button("Save as new draft").click()
    expect(form.get_by_role("alert")).to_contain_text("200 characters")

    # Protect manual edits across cancelled or failed rewrites and failed saves.
    subject.fill("Updated training dates")
    mode("Reply").click()
    page.once("dialog", lambda dialog: dialog.dismiss())
    button("Write again").click()
    page.route("**/api/drafts/write", lambda r: r.fulfill(status=502, json={"detail": "Demo write failed"}), times=1)
    page.once("dialog", lambda dialog: dialog.accept())
    button("Write again").click()
    expect(form.get_by_role("alert")).to_have_text("Demo write failed")
    expect(button("Copy")).to_have_count(0)
    button("Restore previous draft").click()
    expect(mode("New email")).to_be_checked()
    expect(subject).to_have_value("Updated training dates")
    page.route("**/api/drafts/save", lambda r: r.fulfill(status=502, json={"detail": "Demo save failed"}), times=1)
    button("Save as new draft").click()
    expect(form.get_by_role("alert")).to_have_text("Demo save failed")
    expect(button("Save as new draft")).to_be_enabled()
    assert save("Save as new draft")["subject"] == "Updated training dates"

    # With saving turned off, the rewritten reply can still be copied.
    mode("Reply all").click()
    page.route("**/api/drafts/write", lambda r: r.fulfill(json={**reply, "can_save": False}), times=1)
    button("Write again").click()
    expect(form.get_by_role("link", name="Email drafts")).to_be_visible()
    expect(button("Save to Outlook Drafts")).to_have_count(0)
    button("Copy").click()
    assert page.evaluate("window.copied") == reply["body"]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8838)
    parser.add_argument("--screenshots", action="store_true")
    args = parser.parse_args()
    tz = morning_tz()
    server = Server(args.port, tz)
    try:
        if server.get("/api/status")["me"]["email"] != ME:
            raise SystemExit("Refusing to run outside the fictional demo")
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1440, "height": 1100}, timezone_id=tz,
                                    locale="en-AU", reduced_motion="reduce", device_scale_factor=1.5)
            check(page, server, args.screenshots)
            page.close()
            browser.close()
    finally:
        server.stop()
    print("Draft email checks passed.")


if __name__ == "__main__":
    main()
