# Glowbeat

A Windows and macOS app that follows your music app (Apple Music, Spotify, YouTube Music, Amazon
Music, TIDAL, Deezer, SoundCloud, or any app) in one full screen window: a moving wallpaper
as its background, an edge light along its edges, the artist's albums or synced lyrics in the
middle, a Now Playing panel at the bottom and the queue on the left. Python 3.12 and PySide6. Inspired by iBaila on the Mac (don't copy its
name, logo or wording).

## Talking to the user

- Write plainly, in active voice, to "you". Short and direct, no filler or marketing words.
- Never use dash characters of any kind (no hyphens, en dashes or em dashes), and no semicolons,
  colons, asterisks, emojis or hashtags in replies.
- The user runs installers themselves. Ask before anything that changes their system settings.

## Layout

- `glowbeat/app.py` wires everything together (media info, audio, the window, frame loop, tray, settings).
- `glowbeat/services.py` the music services (setting `follow`), with how each shows up on Windows
  (media session ids, program for its sound) and on a Mac (scripting app, web player address).
  A new person picks one on first start (`service_chosen`).
- `glowbeat/system.py` everything that differs between Windows and macOS, behind one set of functions.
  The rest of the app never checks the platform itself.
- `glowbeat/smtc.py` Windows media controls (play, pause, skip, `skip:N`, `back:N`).
- `glowbeat/mac_media.py` the Mac's media watcher. Music and Spotify through AppleScript (osascript),
  every web player through the browser tab's Media Session (needs Allow JavaScript from Apple Events).
- `glowbeat/mac_audio.py` the Mac's listener, ScreenCaptureKit through PyObjC (Screen Recording permission).
  Written and unit tested here, but only ever run on GitHub's Mac machines, not with real music yet.
- `glowbeat/am_ui.py` reads Apple Music's window through UI Automation (progress bar, Playing Next).
- `glowbeat/catalog.py` Apple's public iTunes Search and Lookup API (art, albums, album tracks).
- `glowbeat/main_window.py` the Glowbeat window. Opens full screen on the main monitor (F11 or Esc
  leaves it), with child widgets for the album cover flow, the lyrics, the Now Playing panel
  (view switch and queue button), the queue panel (Up Next and History) and the edge light on top.
  Closing the window quits Glowbeat. Settings `view` and `queue_shown` remember your picks.
- `glowbeat/lyrics_view.py` the Lyrics view, the Focus look (after Apple Music).
- `glowbeat/wallpaper.py` the moving wallpaper, drawn small and stretched as the window's background.
- `glowbeat/artlookup.py` covers for Up Next and History songs (Apple Music's list is text only).
  Song search first, then the album in the artist's album list. Found covers are saved in
  `art_lookup.json`, so each song is looked up once.
- `glowbeat/ui_kit.py` design tokens after Apple's HIG (labels, fills, radii, glass, Inter fonts).
- `tests/` pytest suite. Run with `QT_QPA_PLATFORM=offscreen python -m pytest -q`.
- `packaging/` the C launcher (Glowbeat.exe calls Py_Main from python312.dll) and the NSIS installer.
- `packaging/mac/` the Mac app: PyInstaller recipe, `build_mac.sh` (ad hoc signed .app, self test, .dmg)
  and the note for whoever opens it. `.github/workflows/mac.yml` runs the tests and builds the dmg on
  GitHub's Mac machines (Apple Silicon and Intel) on every push. `requirements-mac.txt` lists its libraries.

## Installed copy on this PC

- App: `%LOCALAPPDATA%\Programs\Glowbeat` (`app\` holds the Python code, `runtime\` the trimmed Python).
- Data and logs: `%LOCALAPPDATA%\Glowbeat` (`glowbeat.log`, `settings.json`, `history.json`,
  `art_lookup.json`, `apple_music_ui.txt`, `update.log`).
- The installed copy is still the old 2.4.1 with the desktop overlays. Version 3.0.0 (the full
  screen window) runs from source (`.venv\Scripts\pythonw.exe run_glowbeat.pyw`) or from the installer.
- Build the installer with `powershell -ExecutionPolicy Bypass -File packaging\build.ps1` (needs NSIS).
  It takes `Glowbeat.exe` and `runtime\` from the installed copy, stages in `%TEMP%\glowbeat_build`
  (outside OneDrive), runs the self test, and writes `packaging\dist\Glowbeat Setup <version>.exe`.
  The launcher's own version info still says 2.4.0, since there is no C compiler here to rebuild it.
- An `update.zip` of `glowbeat/`, `run_glowbeat.pyw`, `requirements.txt`, `glowbeat.ico` dropped into
  either folder is unpacked on the next start. Version lives in `glowbeat/__init__.py` (now 3.1.0).
- Monitors: ASUS VG279Q1A (Windows primary) and Sceptre L27 (Glowbeat's main screen).

## Open issues (as of 2.4.1)

Status in the source: 1, 2 and 3 are fixed (tests in `tests/test_open_issues.py`). For 3, Apple Music
ignores a press on a Playing Next row, so Glowbeat checks that the song really started and otherwise
skips ahead to it. 4 no longer applies, since the lyrics sit in the window's area above Now Playing.

1. The song search comes back empty on this PC for "Foreword (feat. Rex Orange County)" by
   "Tyler, The Creator", with no error, so the artist number is missing and the album list falls
   back to a name search (5 albums). Log what `catalog.search_song` gets back, and when it fails,
   take the `artistId` from the exact name album results and call `albums_by_artist_id`.
2. Restarting after an update fails with `OSError: [WinError 4551] An Application Control policy
   has blocked this file` (Smart App Control) in `app._check_for_update`, and the app has already
   quit by then. Start the new copy first (through `explorer.exe`, which is how a Start menu
   launch works and that is allowed), and only quit if that worked.
3. Up Next only counts Apple Music's Playing Next list. Its button is `PlayQueueToggleButton`
   (name "Queue", a ToggleButton). Check its toggle state before pressing so an open panel isn't
   closed. The panel's list structure is still unknown: open the panel and read
   `apple_music_ui.txt` to confirm `am_ui.list_kind` spots it, and that pressing a row plays it.
   Song rows in Apple Music support invoke, select and legacy patterns.
4. Focus lyrics overlap the player when both sit on the Sceptre. Keep the lyrics window clear
   of the player's rectangle.
