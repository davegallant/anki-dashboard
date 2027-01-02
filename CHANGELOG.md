# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org/). Each release is published as
`ghcr.io/davegallant/anki-dashboard:<version>`.

## [Unreleased]

## [0.6.1] - 2027-01-01

### Fixed

- Remove the sync widget from Browse, Stats and Settings so it no longer
  overlaps page content. Sync remains available on the deck list and review.

## [0.6.0] - 2027-01-01

### Added

- A pinned sync button and the last successful sync time on signed-in pages.
- A "Sync complete" toast after a successful manual sync or after returning
  to the deck list from a finished review. The toast respects reduced motion.

### Changed

- Review no longer syncs every tenth answer or when the review page closes.
  Background sync waits while a review is open so it won't clear Undo.
- If review pauses the note editor's pre-save sync, it asks before saving
  without checking for changes from another device.

### Fixed

- The deck list retries a sync that was paused during review and clears the
  pause banner when syncing is no longer deferred.
- Deck imports report when their sync has been deferred.

## [0.5.0] - 2026-12-29

### Added

- An optional built-in sync server: set `ANKI_DASHBOARD_SYNC_USERS` and Anki's official
  server (26.11) runs inside the container, for desktop Anki and AnkiDroid on the same
  address as the website. Using your own sync server works as before.
- The page footer shows the Anki version.
- More graphs in Stats: a review calendar, answer buttons, hours of the day, added
  cards, intervals and ease, or difficulty, stability and retrievability with FSRS.
- Optimize FSRS for a preset in deck options. It shows the new parameters before
  you save them.
- Make, copy and rename presets in deck options.
- Settings creates decks, and each deck's ⋯ there renames, moves or exports it as an
  `.apkg`, with or without your progress. Filtered decks can be rebuilt and emptied.
- Subdecks fold away on the deck list, in step with desktop Anki. Decks collapsed
  there now start folded here.
- Change many cards at once in Browse: Select, then suspend, unsuspend, flag, tag,
  move or delete them. Undo takes back the last of these until the next sync.
- Edit a note's fields and tags while reviewing or in Browse (E), with a preview of
  the card. It warns about an empty or duplicate first field, cloze mistakes and
  changes made on another device. Undo takes an edit back while reviewing.
- Custom study once a deck is done for the day: increase today's new card limit,
  review ahead, go over forgotten cards, or cram, optionally by tag. It uses Anki's
  own Custom Study Session deck.
- Card info while reviewing, in the ⋯ menu or with I: the card's dates, interval,
  ease or FSRS memory, and its review history.
- More in the review page's ⋯ menu: mark the note (`*`), bury (`=`) or suspend
  (`!`) all of its cards, set a due date, and reset the card. Undo takes each back.

### Changed

- The review completion screen uses a checkmark and opens Custom Study, where the
  new-card limit option is grouped with the other study choices.

### Fixed

- The link in Gotify reminders can be clicked, and tapping the notification opens the app
  again. Both need `ANKI_DASHBOARD_PUBLIC_URL`.
- Syncing a large media folder through the built-in sync server no longer fails partway
  with "stream failure".
- Changing the sync server's address now takes effect for people who are already signed in.
- When the sync server refuses a stored sign-in, such as after a password change, the page
  says to sign in again instead of "Offline".
- When Anki needs a full sync, note changes that haven't synced yet are kept, like
  reviews, instead of being replaced by the server's copy.
- A rating key pressed right after Show answer is no longer missed when the card
  is slow to draw.
- Reviewing follows the deck's "Don't play audio automatically" option. R and the
  🔊 buttons still play it.

## [0.4.0] - 2026-12-24

### Added

- Each deck in Settings has Options, laid out like desktop Anki's and saved the
  same way: daily limits (preset, this deck or today only), learning steps,
  lapses, display order, FSRS and burying, and which preset the deck uses.
  Decks numbered across their subdecks, such as WaniKani by level, can now be
  studied in that order from the parent deck.
- The deck list shows Anki's "Studied … cards in … today" line.

### Changed

- "New / day" moved from Settings to a deck's Options.

## [0.3.1] - 2026-12-23

### Fixed

- After an update, pages no longer mix with styles and scripts the browser kept
  from the previous version.

## [0.3.0] - 2026-12-23

### Added

- Browse the deck you are reviewing: "Browse deck" in the ⋯ menu, or B, opens it
  in a new tab and leaves the session where it was.

## [0.2.1] - 2026-12-22

### Fixed

- Reviewing no longer freezes when a sync reorders the queue in a deck with both
  new and due cards. Every tenth answer or so could be refused.
- When an answer can't be saved, the page carries on with the next card or shows
  a "Try again" button, instead of ignoring every button.

## [0.2.0] - 2026-12-21

### Added

- Reminders through [Apprise](https://github.com/caronc/apprise): set
  `ANKI_DASHBOARD_NOTIFY_URLS` to send them to ntfy, Gotify, Discord,
  Telegram, email and many more.

### Removed

- `ANKI_DASHBOARD_GOTIFY_URL` and `ANKI_DASHBOARD_GOTIFY_TOKEN`. To keep Gotify
  reminders, set `ANKI_DASHBOARD_NOTIFY_URLS` to
  `gotifys://<server>/<token>` (`gotify://` for plain HTTP). The link to the app
  is now in the message instead of opening on tap.

### Fixed

- Image occlusion cards show their masks, with Toggle Masks on the back.
- Text-to-speech on cards (`{{tts}}`) is read out by the browser. On cards that
  mix it with sound files, each 🔊 button plays the right one.

## [0.1.1] - 2026-12-21

### Added

- The New / Learn / Due count the current card belongs to is underlined while
  reviewing, like in Anki.

## [0.1.0] - 2026-12-21

### Added

- Undo (Ctrl+Z or the button) takes back the last answer and shows that card
  again.
- R replays the sound on the side of the card that is showing.
- Bury, suspend or flag a card while reviewing, from the ⋯ menu; undo works for
  these too.
- Install to a phone's home screen or a desktop as an app. It still needs a
  connection.
- Stats page: reviews and upcoming cards by day or week, retention, streak and
  card counts, for everything or one deck.
- Card browser: find cards with Anki's search, look at both sides, and suspend
  or unsuspend them.
- Formulas (MathJax) render on cards, chemistry included. MathJax ships with
  the app, so nothing loads from other servers.
- Sign-in limit: 5 wrong passwords for a username within 5 minutes block
  sign-in for that username for 5 minutes.

## [0.0.1] - 2026-12-20

First release: Anki in the browser on top of an Anki sync server.

### Added

- Deck list with Anki's New / Learn / Due counts.
- Review with Show answer (Space), then Again / Hard / Good / Easy (1–4).
- Cards use the deck's own templates, styling and media.
- Deck scripts run in an isolated frame that can't reach your account or
  send data anywhere.
- Type-in-the-answer cards, compared like in Anki.
- "Add 10 more new cards today" when today's new cards are used up.
- Settings: add a shared deck from an `.apkg` link or upload, and set each
  deck's new cards per day.
- Container images for release tags (`v*`), with the version in the footer.

### Fixed

- Anki's day rolls over in `ANKI_DASHBOARD_TZ`, not the container's UTC.
- Showing the answer no longer lags on decks with large fonts: the card frame
  loads once, so deck fonts download once instead of on every card.

[Unreleased]: https://github.com/davegallant/anki-dashboard/compare/v0.6.1...HEAD
[0.6.1]: https://github.com/davegallant/anki-dashboard/compare/v0.6.0...v0.6.1
[0.6.0]: https://github.com/davegallant/anki-dashboard/compare/v0.5.0...v0.6.0
[0.5.0]: https://github.com/davegallant/anki-dashboard/compare/v0.4.0...v0.5.0
[0.4.0]: https://github.com/davegallant/anki-dashboard/compare/v0.3.1...v0.4.0
[0.3.1]: https://github.com/davegallant/anki-dashboard/compare/v0.3.0...v0.3.1
[0.3.0]: https://github.com/davegallant/anki-dashboard/compare/v0.2.1...v0.3.0
[0.2.1]: https://github.com/davegallant/anki-dashboard/compare/v0.2.0...v0.2.1
[0.2.0]: https://github.com/davegallant/anki-dashboard/compare/v0.1.1...v0.2.0
[0.1.1]: https://github.com/davegallant/anki-dashboard/compare/v0.1.0...v0.1.1
[0.1.0]: https://github.com/davegallant/anki-dashboard/compare/v0.0.1...v0.1.0
[0.0.1]: https://github.com/davegallant/anki-dashboard/releases/tag/v0.0.1
