# Install

Written for an agent (Claude Code) setting the journal up on someone's machine.
Talk to them in their own language, and remember they are a trader: show them
the result and keep the code to yourself. Installing by hand follows the same
steps.

## What is needed

- **Python 3.10+**, the standard library only. No pip packages to install.
  - Linux/macOS: `python3 --version`. On macOS, the Python that
    `xcode-select --install` brings is 3.9, older than what is needed: offer
    Homebrew (`brew install python`) or the installer from python.org.
  - Windows: `py --version`. If missing, the installer from python.org, ticking
    "Add python.exe to PATH".
- **A browser**, any of them. A Chromium-based one (Chrome, Chromium, Edge,
  Brave) understands `--app=URL`, which opens the journal in a window of its
  own.
- **git**, optional but well worth it: the journal is files, and git gives them
  a history and a guard against an accidental mangling.

## Getting the code

- With git: `git clone https://github.com/stop-loss-enjoyer/plainbook.git`.
- Without git: the releases page,
  <https://github.com/stop-loss-enjoyer/plainbook/releases/latest>, under
  *Assets*, *Source code (zip)*. Unzip it; the folder inside is the program
  folder the steps below speak of (the records folder of the downloaded file
  is called `Plainbook` as well, so keep the two apart). A zip handed over by
  another trader is the same thing.
- Or skip the source: the same page has a ready file per system, see
  [The ready-made file](#the-ready-made-file) at the end. Python is not needed
  for it, the tests do not apply, and the steps below shrink to where the
  records live and the autostart.

## Common steps (every OS)

1. Put the program folder where they keep their projects (agree the path
   with them).
2. Run the tests: `python3 -m unittest discover -s tests` (Windows:
   `py -m unittest discover -s tests`). They all have to pass; that is the
   check that Python and the encodings are in order. (With the ready-made
   file there is nothing to run here.)
3. **Decide where the records will live.** Two arrangements:
   - *next to the program*: nothing to do, the journal writes into `./journal`;
   - *in a folder of their own*: set `PLAINBOOK_ROOT` (see the unit below). Prefer
     this one if the program itself is going to be under git or shared: then the
     code and the private records never share a repository.

   The folders inside `journal/` are created by the server on start, so there is
   nothing to lay out by hand.
4. If there is git: `git init && git add -A && git commit` in the **data**
   folder, the one worth a history. Agree a rhythm with them (new
   trades do not commit themselves).
5. Start the server (see your OS below) and open http://localhost:8778.
6. Create their account together, on the **Accounts** tab, *Create account*:
   an id, a name and the start balance. **The start balance is the real
   balance of the account today**, then the computed balance is right from
   the first minute.
   Add their trading pairs on the same tab.
7. Check it together: create a test trade, close it, see that the balance and R
   were worked out, then delete the test trade and show them where it landed,
   in `.trash`, so they know a deletion can be undone. Show where the files
   live.
8. Hand them [GUIDE.md](GUIDE.md); the daily round is all in there. Do not
   recite it: show it once on a live example and say where the text is. The
   **Playbooks** tab is amber until the first playbook is written; the colour
   means the journal is asking for the rules. When they are ready to write
   them down, [PLAYBOOK.md](PLAYBOOK.md) takes the form apart.

The default port is 8778; if it is taken, set another one through `PLAINBOOK_PORT` (and
use it everywhere below). Two files of `desktop/` carry the port themselves:
`plainbook-toggle` reads `PLAINBOOK_PORT` and falls back to 8778 (a hotkey does
not see the variables of a terminal, so change the 8778 in its `URL` line
instead), and `trader.plainbook/Journal.qml` holds the address in the `curl` line
of its `poll` process; edit that one by hand. The addresses typed
in the lines below are the default port too.

## Linux

Autostart is a user systemd unit. The sample is `desktop/plainbook.service`
(`WorkingDirectory=%h/plainbook` and `Environment=PLAINBOOK_ROOT=%h/plainbook-data`
so correct both to the real paths).

    mkdir -p ~/.config/systemd/user
    cp desktop/plainbook.service ~/.config/systemd/user/
    systemctl --user enable --now plainbook
    systemctl --user status plainbook   # check

### Omarchy (Hyprland)

On top of the unit, if they want it:

- **A window toggle**: `desktop/plainbook-toggle` → `~/.local/bin/` (+`chmod +x`).
  The script opens the journal as a web app; pressing again focuses or closes it.

  It finds the window by its CLASS. For a Chromium web app that is
  `<browser>-localhost__-Default`, which is why the address in the script is
  `localhost` and not `127.0.0.1`. With another browser or another way of
  launching, check the real class (`hyprctl clients -j | jq -r '.[].class'`
  with the journal open) and fix the `test("-localhost__")` line. The dash in front is the one the browser
  puts before the host, and it keeps out a web app on a name such as
  `plaindesk.localhost`, whose class holds `localhost__` after a dot.
  Look the window up by its class, never by its title: "Plainbook" is also
  the title of a file manager window opened on the project folder and of a
  terminal sitting in that directory, and a toggle that went by the title
  would raise those instead of the journal.
- **A hotkey**: in `~/.config/hypr/bindings.lua` a line like
  `o.bind("SUPER + E", "Trading journal", "plainbook-toggle")`. Agree the
  combination with them, SUPER+E may be taken.
- **A button in the top bar**: `desktop/trader.plainbook/` →
  `~/.config/omarchy/plugins/`, then add `{"id":"trader.plainbook"}` to
  `bar.layout.right` in `~/.config/omarchy/shell.json`. The icon carries the
  number of open positions. After editing the QML, `omarchy restart shell` is required.

Load the `omarchy` skill before touching the bar or the hotkeys, if it is available.

### Other Linux

Just the unit plus a browser shortcut to http://localhost:8778 (or a web app
through `chromium --app=http://localhost:8778`).

### Backup files (both Linux sections)

A `.plainbook` file is a backup of the journal (Accounts tab, Backup). To make
a double click on one open its restore page in the journal, tie the file type
to the program:

    xdg-mime install desktop/plainbook-backup.xml
    cp desktop/plainbook-backup.desktop ~/.local/share/applications/
    update-desktop-database ~/.local/share/applications
    xdg-mime default plainbook-backup.desktop application/x-plainbook-backup

The `.desktop` file runs `plainbook %f`, which is right for a pipx install.
For the downloaded file, put its path in `Exec=` in place of `plainbook`; for
the source, use the commented line in the file with the real folders. Without
this step nothing is lost: the **Restore** button of the Backup card does the
same thing.

## Windows

By hand: `py -m plainbook.server` from the project folder.

Autostart is a shortcut in the startup folder, and `desktop/plainbook-startup.ps1`
makes it:

    powershell -ExecutionPolicy Bypass -File desktop\plainbook-startup.ps1 -Source C:\Users\NAME\plainbook

The shortcut starts `pythonw -m plainbook.server --background` in the program
folder: the journal comes up at login with no window, and the running journal
shows in the Task Manager as pythonw. `-Remove` takes the shortcut out again.

To keep the records elsewhere, set `PLAINBOOK_ROOT` as a user environment variable
(System properties → Environment Variables).

A shortcut on the desktop or the taskbar: target
`msedge --app=http://localhost:8778` (or the path to chrome.exe with the same flag).

The same script ties `.plainbook` files, the backups of the journal, to it for
the current user (no administrator needed), so that a double click opens the
restore page: with `-File` the association points at that exe, with `-Source`
at the program folder. `-Remove` takes out the file type as well as the
shortcut. When the downloaded exe is moved, run the script again with its new
path.

After a reboot, check that the server came up (open the address).

## macOS

By hand: `python3 -m plainbook.server` from the project folder.

Autostart is a LaunchAgent. The sample is `desktop/plainbook.plist`; put the
real paths in (`which python3`, the project folder, the records folder), then

    mkdir -p ~/Library/LaunchAgents
    cp desktop/plainbook.plist ~/Library/LaunchAgents/
    launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/plainbook.plist

It is started again only when it fails: a copy that finds the journal already
running exits cleanly, and a plain `KeepAlive` would restart it every ten
seconds. `launchctl bootout gui/$(id -u)/plainbook` stops it.

An application shortcut: Chrome → "Save as application" on the journal page, or
`open -a "Google Chrome" --args --app=http://localhost:8778`.

A backup file does not open by a double click on macOS, since the release is a
bare program and the system ties a file type only to an application. A backup is
restored from the Accounts tab: Backup, choose the file, **Restore**.

## The ready-made file

`Plainbook-<version>-windows.exe`, `Plainbook-<version>-macos-arm64.zip`,
`Plainbook-<version>-macos-x86_64.zip` and `Plainbook-<version>-linux-x86_64`
on the releases page are the source of
that release packed with a Python interpreter into one file. It installs
nothing and writes nothing into the operating system, and deleting the file
removes it. Started by a double-click, the file prints the address and the
records folder in a small console window and opens the journal in the
browser, as an app window when Chrome, Chromium, Edge or Brave is there and
as a tab otherwise. Closing the console window stops the journal. The records live in `Plainbook` in the home folder
unless `PLAINBOOK_ROOT` says otherwise; a newer file finds them there, and the
same folder serves a source install later, the files are the same. A second
start while the journal runs does not start a second journal: it opens the
browser on the one that runs.

The first run: Windows SmartScreen (*More info*, *Run anyway*); macOS
*Privacy & Security*, *Open Anyway*, after unzipping; Linux `chmod +x` once.
The README, "Checking a downloaded file", says how the file is verified.

For autostart the file takes the place of `python3 -m plainbook.server` in
the recipes above, started with `--background`: a login then opens no
browser, and on Windows leaves no console window either.

- Linux: `ExecStart=%h/Applications/Plainbook-<version>-linux-x86_64 --background`
  in the unit, and the `WorkingDirectory` line taken out, since there is no
  source folder for it to point at. A unit whose working directory does not
  exist never starts.
- Windows: `desktop/plainbook-startup.ps1 -File` with the path of the exe
  makes the shortcut. Started with `--background`, the file starts a copy of
  itself with no window and closes its own console at once; the running
  journal shows in the Task Manager as Plainbook, and that is where it is
  stopped. Keep the exe where it is: the shortcut points at that path.
- macOS: the path of the file in `ProgramArguments` of `desktop/plainbook.plist`,
  followed by `--background`, and the `WorkingDirectory` pair taken out.

## The check after installing

1. The tests are green.
2. http://localhost:8778 opens, their account is there, and the balance on the
   front page equals their real balance.
3. After a reboot the server comes up by itself (if autostart was set up).
4. With you watching, they opened and closed a test trade with a screenshot
   pasted by Ctrl+V, that all of it worked, and that the files appeared under
   `journal/trades/`.
5. With you watching, they filled a daily card (**+ DRC**) and it opened again
   filled in after saving.

Pasting a screenshot is the one place where browser script does the work, so
it is where a break usually shows. Check it by hand, because the tests go
around the browser on that path.

## Updating

Make a backup first (Accounts tab, Backup).

- **pipx**: `pipx upgrade plainbook-journal`.
- **The ready-made file**: download the new one and delete the old. The records
  stay where they are. An autostart entry, or the tie of backup files to the
  program, names the file by its path: point it at the new file.
- **A git clone**: `git pull`.
- **A zip**: stop the journal and unzip the new source beside the old one. It
  comes with an empty `journal` folder: put yours in its place, and move
  `.trash` across if there is one. Then give the new folder the name and the
  place of the old one (move the old one aside first), so that the autostart
  finds it. Records kept elsewhere through `PLAINBOOK_ROOT` stay where they are.

Restart the journal afterwards.

The scripts of `tools/` come with the source only and need Python. With pipx
or the file, download the source of the same version and give the scripts the
records folder, `~/Plainbook` unless another one was set: `--root` for
`import_csv.py`, the first argument for `check_journal.py` and
`attach_playbook.py`.

## Moving old trades in

Once the check is done, ask them one question: did they keep trades somewhere
before, in Notion, in a spreadsheet, in another app, and do they want that
history here, so the statistics count from the first day? If the answer is
no, the journal starts with what they enter from now on. If it is yes, the
job belongs to `tools/import_csv.py`: they export the old journal as CSV, you
map its columns to the fields of a trade, the tool writes the trades the way
the interface would, and the balance is then reconciled with the broker on
the Accounts tab. Run `python3 tools/import_csv.py --help` for the columns it
takes and the two switches that settle what a table leaves open: `--date-order
dmy|mdy` for dates written with slashes (the tool decides alone when a date
in the column has a part above 12, and refuses a column that stays
ambiguous), and `--decimal-comma` for a PnL written as 3,5 (without it a PnL
with a comma is refused, with the row named). One thing differs from step 6
above: for an import, the start balance of an account is the balance it had
before the first old trade, and the difference to today is written as a
correction afterwards.

You need the header line of their table and nothing more. Leave the rows
unread and do not ask for them; the tool prints only counts and sums, and
those are what you check against the old journal.

### With a Notion connection

An agent that has Notion connected can take the trades straight from the
database, and that path brings what a CSV export cannot: the text of every
page and its pictures, tied to the right trade. It also means the agent reads
the records, so say that plainly before starting and go on only with their
consent; afterwards, never retell what was in a trade. The order that worked:

1. **The schema first.** Fetch the database and its properties. Every select
   property (account, direction, style, result, timeframe) stores an id per
   option: fetch the name of each id and write the table down, never guess a
   name from the id. Map the accounts to the ids of the journal's accounts,
   the results to Win, Lose and BE, the directions to long and short.
2. **All the rows.** Query the database to the last page and keep the rows
   as they came, in a working folder outside `journal/` and outside the code.
   The number of rows must equal the number of trades they see in Notion.
3. **The pages.** For every row fetch the page body: the idea, the
   conclusions. Download the pictures the moment a page is fetched, the file
   links Notion hands out expire within minutes. One file per page and one
   folder of pictures per page, named by the Notion id.
4. **A table for the tool.** Build one CSV from the rows: a column per field
   the tool takes, the page body in the idea and conclusions columns, the
   Notion id in the id column, the picture file names in a column and their
   folder as `--pictures-dir`. Then it is the same `tools/import_csv.py`, the
   dry run, the summary, the real run. Leave the writing of the trade files to
   the tool: it checks every row the way the interface does, and a second run
   skips what is already in.
5. **The check.** Counts and the sum of PnL per account against Notion, then
   trade by trade: if Notion kept an R for each trade, compare it with the R
   the journal computed. Every R off by the same factor means a wrong start
   balance; one R off means one row. Finish with the balance on the front page
   against the broker, corrected on the Accounts tab.
6. **The working folder** with the downloaded rows and pages is their records
   too. Keep it beside the data, never beside the code, or delete it once the
   check is done and they agree.

When you are done, read [CLAUDE.md](CLAUDE.md) and [AGENTS.md](AGENTS.md),
the rules for living with the journal afterwards: whose data this is, how a
change is checked, what must not be broken.
