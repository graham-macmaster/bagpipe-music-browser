# bagpipe

Splits scans and photos of pipe music into one PDF per tune, then lets you search
them across books and play from them.

## Setup

    brew install uv
    cd backend
    uv sync
    ant auth login   # or: export ANTHROPIC_API_KEY=...
    docker compose -f ../docker-compose.yml up -d --wait   # the library database

## Use

    uv run bagpipe extract ~/Scans/book.pdf ~/Photos/pages/ --out work/run1

| Option | Meaning |
|---|---|
| `--hint auto\|book\|pages\|loose` | What the sources are (default `auto`) |
| `--book-title T` | Put every page in this book |
| `--budget 10` | Stop before spending more than this many USD |
| `--yes` | Skip the cost confirmation |

Sources may be PDF, JPEG, PNG or HEIC files, or folders of them. Page images are
sent to the Claude API to be read.

Output goes to `Books/<title>/tunes/`, `Loose Sheets/tunes/` or `Unknown/tunes/`,
and `index.json` is the record of what was found. Results are cached in
`<out>/.work`, so rerunning the same command only reads pages not yet read. A rerun
replaces the tune PDFs that the previous run listed in `index.json`; other files in
the folder are left alone.

Exit codes: 0 success, 1 declined, 2 could not run or budget reached, 3 some pages
failed.

The output contains copyrighted music. Keep it on your machine; never commit it.

## Library

    uv run bagpipe load work/run1     # add (or update) an extract output folder
    (cd ../frontend && npm install && npm run build)   # once, and after updates
    uv run bagpipe serve              # the app, on http://127.0.0.1:8000

To start everything in one step (the database too, with live reload), use
`./dev.sh` from the top folder, and open http://localhost:5173. For tablets and
phones, build the web app as above and use `./dev.sh --lan`. Stop it with Ctrl-C.

The API is described at `http://127.0.0.1:8000/docs`, for example:

    curl 'http://127.0.0.1:8000/api/search?q=foxhunter'
    curl 'http://127.0.0.1:8000/api/search?tune_type=reel&time_signature=2/2'
    curl -X PATCH http://127.0.0.1:8000/api/tunes/1 \
         -H 'content-type: application/json' -d '{"parts": 4}'

Search accepts `q`, `composer`, `tune_type`, `time_signature`, `parts`, `book_id`,
`source` (`book`, `loose`), `reviewed`, `limit` and `offset`. The same
tune from several sources is one result. `/api/facets` and `/api/books` list what
can be filtered on; `/api/tunes/{id}/pdf` returns the sheet music. A `book_id` is
the one `/api/books` gives; `source` is `book` or `loose` by where the tune starts.

- The library holds metadata only and reads files from the output folder, so keep
  the folder where it was when you loaded it. If you move it, load it again.
- Loading again never overwrites what you changed. A tune you edited or reviewed
  that is no longer found is kept and flagged `missing_from_reload`.
- If a folder no longer holds files it was loaded with, `load` stops; `--replace`
  removes their tunes. Folders made by earlier versions must be extracted again.
- Without `--lan` the server only listens on this computer.
- `BAGPIPE_DATABASE_URL` selects another database.

## Google Drive

You need your own Google Cloud project (free):

1. At <https://console.cloud.google.com>, make a project.
2. Under "APIs & Services", enable **Google Drive API** and **Google Picker API**.
3. Set up the consent screen ("Google Auth Platform"): user type External; add only
   the scope `https://www.googleapis.com/auth/drive.file`; under **Audience**, add
   your own Google account as a **test user**. While the app is in "Testing",
   sign-in expires every **7 days** and you connect again. Publishing it ("In
   production") stops that, but Google first requires a home page and a privacy
   policy page on a domain you list under **Branding**.
4. Create an OAuth client of type **Web application** with authorised JavaScript
   origin `http://localhost:8000` and redirect URI
   `http://localhost:8000/api/drive/callback`.
5. Create an API key (restrict it to the Google Picker API).
6. Save these as `~/.config/bagpipe/google.json`, readable only by you
   (`chmod 600`). `app_id` is the project **number**, on the project's dashboard.

        {"client_id": "...", "client_secret": "...", "api_key": "...", "app_id": "..."}

Then run `uv run bagpipe serve`, open <http://localhost:8000> **on this computer**
(not `127.0.0.1`), and choose "Connect Google Drive". The app can only see files it
creates and files you pick. The stored sign-in is encrypted with
`~/.config/bagpipe/key`.

    uv run bagpipe drive check            # a renamed, moved file is still readable
    uv run bagpipe drive check --picker   # the file picker works (stop `serve` first)

### Move your library into Drive

    uv run bagpipe drive push --sources ~/Scans ~/Photos

This uploads page images, tune PDFs and copies of your original scans to a
`Bagpipe Music Browser` folder. Nothing is read again, so it costs nothing, and
your edits are kept. The library records file names, not locations, so name the
folders holding your originals; they are matched by content. Run it again after
loading more, or if it was interrupted: only what is missing is uploaded. You may
rename or move the app's folders in Drive.

- Pages you view are **cached** on this computer (`~/Library/Caches/bagpipe`, up to
  2 GB), so they show without a connection. `BAGPIPE_CACHE_MB=0` turns this off;
  `BAGPIPE_CACHE_DIR` moves it.
- A page missing from Drive can be **rebuilt** in the app from the copy of its
  source. A missing tune PDF is remade when you open it.
- The library's details (not the music, passcode or Drive sign-in) are **backed
  up** to Drive about a minute after you change something, and after `load` and
  `push`. The newest ten and one a day for a month are kept; older ones go to the
  Drive trash. `uv run bagpipe drive backup` saves one now.
- **Restore** into an empty library (on a new computer, connect Drive first):
  `uv run bagpipe restore`. Do this before adding any music. If Drive holds
  backups of more than one library, it lists them; pick one with `--name`.
- **Disconnect** in the app forgets the sign-in and leaves Drive as it is.

### Add music from Drive

`serve` reads pages with Claude, so give it credentials first (`ant auth login`, or
`export ANTHROPIC_API_KEY=...`). Without them the rest of the app works, and it
says so before you confirm anything.

On this computer, choose **Add music**, pick PDFs or pictures in Drive, say what
each is, and look at the page count, estimated cost and spending limit (default
$10). Nothing is spent until you press **Add**. A copy of each file goes to
`Sources/`.

- Up to 20 pages are read at once. Larger adds go to Claude as a **batch**: about
  half the price, usually under an hour but possibly up to a day.
- The limit is checked before each page, or before each batch with a margin of a
  half on top of its estimate. A batch holds only the pages that fit, so a limit
  close to the estimate means more than one batch, one after another. A job with
  no room for another page pauses; resume with a higher limit.
- The computer must be **awake with `serve` running** to send and collect work.
  A batch already sent carries on without it. Closing the browser is fine.
- A job pauses if Drive needs connecting again, is full or cannot be reached, or
  Claude cannot be reached. Resume it; pages already paid for are not read again.
- If `serve` stopped while a batch was being sent, the job says it cannot tell
  whether it arrived. Resuming sends it again, which may cost twice.
- Only one `serve` at a time does the reading.
- Files being worked on are held in `~/.local/share/bagpipe/work`
  (`BAGPIPE_WORK_DIR` moves it). It holds copyrighted music.

### Books

A PDF of 10 pages or more is a book. **Books** lists them; open one to leaf through
every page as printed. Turn with the buttons, a swipe or the arrow keys, type a
page number, or take a **Random page** (one with a tune on it). Tap a tune to open
it, and **Back to the book** returns to the page. **Open in book** on a tune goes
to the page it starts on.

"Page 5 of 90" counts pages of the PDF; the number printed on the page is shown
beside it when it differs. **Rename** changes a book's name, and an empty name
brings back the suggested one: the title most often read from its pages, else the
file name. Tunes from shorter files and pictures show as loose sheets. Drive
folders are laid out from what was read on each page and renaming leaves them be.

### When something was read wrongly

**This is wrong** on a tune, from any device, marks it with an optional note.
**Flagged pages** lists them. On the computer you can read those pages again, or a
whole file, a book, or everything read by an older method (from **Add music**).
The cost is shown first, and pages the current method has already read are free.

Nothing changes until you accept. **To review** shows each page as it is and as
newly read. Accepting keeps whatever you edited; a tune you edited or checked that
the new reading lacks is kept unless you tick it. Discarding changes nothing. If a
new reading is the same as before, nothing is asked and your marks stay.

Re-reading needs the copy of the file in Drive. A tune found to carry on into a
different file is not joined.

## Tablets and phones

    uv run bagpipe passcode           # at least 6 characters
    uv run bagpipe serve --lan        # prints the address to open on other devices

- Every device, this computer included, asks for the passcode once and stays
  signed in for 90 days. Setting a new passcode signs every device out.
- **The connection is not encrypted.** Someone on the same Wi-Fi could capture the
  passcode, so do not reuse an important one, use only a network you trust, and do
  not forward the port from your router.
- The computer must be awake. macOS may ask you to allow incoming connections.
- The music stand view cannot always keep the screen on over a plain connection;
  if the screen sleeps, lengthen the tablet's auto-lock.
- Turn pages by swiping, tapping the left or right third, or with arrow or page
  keys (as sent by Bluetooth pedals). Tap the middle for Close.

## Develop

The web app is in `../frontend`:

    npm run dev        # live reload; needs `uv run bagpipe serve` running too
                       # (or just run `../dev.sh`, which starts both and the database)
    npm run lint && npm run typecheck && npm test
    npm run build && npm run e2e      # real browsers; first: npx playwright install


Tests need the database running; each run creates and drops its own.


    uv run ruff check && uv run ruff format --check && uv run mypy src eval && uv run pytest -q
