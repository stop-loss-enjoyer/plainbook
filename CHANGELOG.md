# Changelog

What changed and why. Newest first.

## v1.16.0, 24.12.2026

- **Two saves at the same moment are both kept.** Forms sent together, from
  two tabs or by a double click, could write over each other while every page
  said it was saved. Saves now go one after another.
- **A double click writes one record.** The same form sent twice, or sent again
  after Back with nothing changed, answers **Already saved, not written twice**
  and leads to the record. It covers a new trade, plan, note, playbook and
  account, their edits, a close of a trade, an update, a review, and money in
  and out. A record deleted since is written again; its screenshots have to be
  pasted once more.
- **A screenshot no longer goes missing after a second save.** A double click
  on the Save of a note, a plan or a playbook could drop a pasted one from the
  record, and so could Back, one more change and Save, on any form, or a form
  left open in a second tab. The double click is now one save; the others are
  refused with the reason when the screenshots of the record have changed since
  the form was opened. In the review of a playbook, a screenshot whose line you deleted
  stays while its thumbnail does.
- **A page opened right after a save shows it.** For half a second a trade just
  opened could be answered with "No such trade" when several saves ran at once.
- **A balance correction leaves the trades of the same day alone.** Corrected
  after a trade was closed, the balance at its entry and its R changed. Today's
  correction now counts from the moment it is made, so a trade entered earlier
  that day with its hour keeps its R; one with no hour still moves. Corrections
  already written are left as they are.
- **Editing a trade no longer picks a setup for it.** A trade tied to a
  playbook later, with no ticks and no setup, or one the playbook has since
  renamed, was given the first setup by any save of its form, and its R went into the row of that setup.
- **Ticks survive a refused save.** Rules ticked for a trade that had none were
  dropped without a word when the save was refused for something else and sent
  again after Back.
- **A picture linked as `shots\name.png` or `./shots/name.png` stays.** The
  first is how Windows wrote it before 1.7; the next save of such a record
  could drop the picture.
- **The import no longer drops trades that look alike.** With no id column, two
  trades of one pair, day and PnL in one table, such as two stops of the same
  size, came in as one in 1.15.0. Only a row equal in everything is a repeat
  now, and the numbers of the rows left out are printed. If you imported a table
  with 1.15.0, run the same import again: it writes the rows that were dropped.
- **`--decimal-comma` refuses what it cannot be sure of.** `1.234` alone, which
  such a table may mean as a thousand, and `1,234.50` were read a thousand times
  too small without a word.
- **A trailing floor is right when the deposit and the first trade share a
  day.** A deposit with an hour could leave the floor lower than your firm has
  it, by the loss of that first trade.
- **The days of a prop firm are counted right across a clock change.** Where the
  firm's day starts near the midday or the midnight of your journal, two days
  could count as one, and a loss written with no hour stood in the daily limit
  of two days. A date with no hour now belongs to the firm's day that holds its
  noon.
- **An account whose rules have nothing to be measured from says so.** Opened at
  0 with its deposit dated after the first trade, it lost its percent limit
  without a word and showed a floor of 0.
- **A card or a week copied by hand opens and can be saved**, with the notice on
  top; it answered "This record could not be read".
- **A typed `![](http://...)` stays in every text.** Conclusions, updates, plans
  and reviews lost such a line on the next save.
- **A playbook with a rule that ends in `*` saves.** The form refused it as a
  change of the rules, or dropped the star.
- **A year typed as 0026 or 9999 is refused by the forms**, which name the
  field: such a date took Reports and Statistics down. A file that holds a
  mistyped early year is still read, and Reports opens beside it.
- **A risk of hundreds of digits is refused.** It was saved as a trade that no
  page could read again.
- **Every unreadable original of a report is kept.** A second one is saved as
  `.md.bak-2` beside the first; it used to be lost on the rebuild.
- **Clearer words.** `check_journal.py` says LOOK AT about a trade closed with
  no exit date, where it said NO R. A new account whose id differs from an
  existing one only in capitals is told that it already exists.
- **The downloaded files carry Python 3.14**, where Windows and macOS had
  stayed on an old 3.12 that no longer got every security fix. With it the
  Windows file needs Windows 10 or newer and the macOS files need macOS 10.15
  or newer; on an older system, run the journal from the source with Python
  3.10 to 3.12. The Linux file needs glibc 2.35, as before.
- **README and INSTALL say it as it is**: how to update each kind of install,
  which Python a Mac needs, how a weekly card counts its trades and what other
  journals offer for free.
- **The page on PyPI no longer opens with a dead link.**
- **Saving a trade keeps every digit of its prices.** A price of more than
  ten digits came back rounded from a save that changed nothing, and the CSV
  and the closing form carried it rounded too.
- **A new daily card offers the PnL of the day to the cent**, where a day of
  0.1 and 0.2 was offered, and saved, as 0.30000000000000004.
- **A playbook limit typed with its unit works.** A loss per week typed as
  `3R` used to switch the line off without a word; it now counts as 3, and so
  does `-3R`. A new value that is no number is refused for the limits on trades
  per week and month, loss per week and positions open; words a playbook
  already holds stay and are shown as written.
- **`10,000` in a field of money is refused by name.** It was saved as 10. A
  comma before exactly three digits can be read two ways, so the form asks for
  the digits alone; `12,5`, `0,125` and the prices of yen pairs are read as
  before.
- **A bare risk above 100 is refused.** `150` meant as money and typed without
  its sign was a risk of 150%. Type `150$`, or `150%` if you mean it.
- **A screenshot taken off a record goes to the trash folder**, as a file you
  can add back. It was deleted at once.
- **Pictures left aside by a crash are put back.** When the program was killed
  in the middle of a save, the next save of that record could lose them all.
- **On Windows a save waits for a file that is being read.** A page drawn or an
  antivirus looking at the record at that very moment stopped the save with an
  error.
- **On Windows a picture marked read-only no longer stands in the way** of the
  second save of its record.
- **The form of a new trade says when a limit of the firm is reached** on the
  account picked. It refuses nothing.
- **A max loss that only the open stops would reach says so**: **reached at
  the stops**, as the daily limit does.
- **Back after a refused save shows the figures of the account you picked.**
  The line under the risk and the accounts offered for a copy were those of the
  first account of the list.
- **A new journal starts with plain words**: the styles swing, intraday and
  scalp, and the execution formats market, limit and stop. Lists you have
  edited stay as they are, and a word your trades use is still offered.
- **The guide says how a payout and a deposit move a trailing floor.**
- **Another program on the port is no longer taken for your journal.** A start
  that finds the port held by something that is not Plainbook says so and
  stops with an error; a backup file opened with the journal is never sent to
  it.
- **`--help` and `--version`** print and leave, where they started the server.
  The address and the records folder are printed at once when the output goes
  to a file.
- **Back after a refused save keeps the pair**, on the forms of a trade and of
  a plan, and the Prices fold opens on what you typed into it.
- **A new trade asks for an account first** when there is none, before you
  have typed anything, and **an empty plan is not saved**.
- **The forms say a little more.** The risk field reads *risk, % or money as
  150$*, the stop is the *stop, as planned*, with a line on what to do when
  you move it, and the undo of Breakeven is called **Undo breakeven**.
- **On the Accounts tab only the rule near or at its limit is coloured**, not
  every line under it.
- **The charts read.** The marks of the trade timeline no longer print over
  each other, the equity axis no longer repeats a figure, a very large R gets
  a coarser scale, and the curve of a single account keeps readable figures on
  a narrow window.
- **The weekly square of the Cards tab is not cut** on a narrow window.
- A shared trade prints its risk as the journal keeps it, and a selection of
  one trade says *trade*.

## v1.15.0, 10.11.2026

- **The daily loss limit counts what your firm counts.** Two boxes in the
  Rules of an account choose whether the limit counts the closed result of
  the day, the risk of open trades, or both; an account set up before keeps
  both and reads as it did. A day whose limit is reached only by the open
  risk now says **reached at the stops**, and that line never stands beside
  "every rule met".
- **A daily loss limit can be a percent that stays a percent.** Typed as
  `5%`, it is kept as typed and worked out again on every look, so it follows
  the base of the account when that moves.
- **A prop account funded by a deposit is measured from that deposit.** An
  account opened at 0 and funded afterwards has its floor, the cap of
  *trailing to start* and its percents taken from the start balance plus the
  deposits dated up to its first trade. Money moved later changes none of
  them.
- **A day that lost exactly the limit reads as reached.** Sums are taken to
  the cent before they are held against the daily limit and the floor, where
  a hair of rounding used to keep the day just short of it.
- **A risk typed in money is kept to the cent.** 25 $ on 100 000 is now
  0.025%, where it used to become 0.03% and so 30 $, and R was off by a
  sixth. Every page prints the percent as it is kept; records written before
  keep their two decimals.
- **Amounts typed with both a comma and a point are refused**, as in 1,234.56
  or 1.234,56, with a line that says to type the digits without separators of
  thousands. A lone comma is still the decimal point, and a risk in money
  follows the same rule. An amount above 10^15 is refused too, since two such
  deposits could make a balance infinite.
- **These pages no longer fail.** A closed trade with no exit date opens
  without its time line, and is named at the top of every page with its file,
  so the missing `exit:` can be added. Statistics opens when no win has a
  measured R, and its payoff tile says why there is nothing to weigh. A
  report file that is not UTF-8, or one dated in the year 0001, no longer
  takes down Reports: the first opens with its unreadable characters replaced
  and is named on the page, and the original is kept beside it as `.md.bak`
  when the report is rebuilt. A playbook whose version label holds a
  superscript digit opens.
- **A refused copy on a second account no longer leaves the trade half
  saved.** Every copy is checked before anything is written, so the trade is
  not saved twice when you send the form again.
- **A card or a week copied by hand no longer writes over the original.** A
  file in Cards is read under the day or the week in its file name, and named
  at the top of the page when its header says another; saving it writes the
  header right. A file not named for a day or a week is named and left alone.
- **A new account cannot be made over a file that does not read.** The
  unreadable file, with its rules, is left as it was.
- **A backup survives a file that cannot be read halfway.** The file is named
  as left out and everything else is saved and restores. A backup holding two
  names that differ only in the form of an accent is refused at restore, as
  one differing in capitals already was.
- **Text and digits you type are kept as typed.** A line like
  `![](http://...)` typed into an idea, analysis, exit or note stays in the
  text, a price of more than ten significant digits keeps its last digit, and
  a playbook rule whose few words end with `*` keeps them. The name of a
  playbook limit takes no colon, and the form says why.
- **A form sent with no token is answered as saved.** It was saved and then
  answered "Not saved".
- **Smaller fixes on the pages.** The risk hint follows the **hour not
  known** box. Delete and Reopen ask first for an id with an apostrophe in
  it. The year switch of Cards no longer fills with links after a mistyped
  year. Remove takes off a pair written in lower case by hand. Chart labels
  use the monospace font again. A shared file says what its EV is worked out
  over, the trades with a measured R, and prints 0.00 for a result that
  rounds to nothing, where it printed -0.00; the chart of one trade colours
  such a result neutral.
- **Hidden pages and downloads are shut tighter.** The pages Lite hides stay
  hidden at an address written with an encoded slash, and another site can no
  longer start a download of the CSV or of a shared file, as it could not for
  the backup.
- **The importer no longer swaps day and month.** One order is settled for
  the whole column, by a date with a part above 12 or by `--date-order
  dmy|mdy`, and a column that stays ambiguous is refused. A PnL with a comma
  is refused unless `--decimal-comma` says the comma is the decimal point, so
  "0,250" is a quarter and not 250, and a row repeated inside one table is
  written once.
- **The tools are safer to run.** `tools/demo_journal.py` refuses a folder
  whose `journal/` already holds records unless `--force`.
  `tools/check_journal.py` reads every frozen version of a playbook and names
  a trade whose account is not among the accounts. `tools/pypi_readme.py`
  takes only a tag like `v1.2.3` and prints its usage otherwise.
- **The guard before a push reads what is being pushed.** `check_public.py`
  looks through the commits of a push and their messages, finds records in a
  folder named `journal` at any depth, and refuses a `.plainbook` backup and
  any file it cannot read as text. The pre-push hook no longer lets a commit
  that only a private remote holds count as published.
- **The window toggle on Omarchy** follows `PLAINBOOK_PORT` and no longer
  catches other apps on a `.localhost` name. INSTALL.md names the two files
  to edit for another port and makes the autostart folders before copying
  into them.
- **The source download on PyPI carries `tools/`** and the test helper, so
  its tests run from it. A release waits for the tests on every system before
  it goes to PyPI.

## v1.14.0, 08.11.2026

- **A page on another site can no longer slip a request past the journal's
  check.** The journal already refused a form sent from another site, but it
  left the connection open, and what such a page had packed into the body of
  that form was then read as a request of its own, which could delete a trade.
  A refused form now closes the connection, and so does a form with a body
  that is not read.
- **A trade can be shared as a picture.** **Card** on the page of a closed
  trade, next to Share, draws it the way an exchange draws a position, with
  one big candle in the colour of the result: the pair with its coins, Long
  or Short, the R in big figures, the day of the entry, an Entry row when you
  wrote the price, and in the candle a QR code to the project. **Copy image**
  and **Download** (a PNG) sit above it. There is no money on it and no
  account name, losses get a card too, and an open trade has none. Share, the
  one file, stays as it was.
- **The Card has a background of your choice.** A card stands on a rocket going
  up for a long and down for a short, in the colour of the result. A row on
  the card page picks **Plain** (the ruled page) or a picture of your own,
  added with **Add picture** (PNG, JPEG, GIF or WEBP up to 8 MB) and taken off
  with its cross. Add as many as you like, the row scrolls. A picture is shown
  whole, with the text on the left over a dark fade. A photo straight from a
  phone is taken as it is, whatever the phone wrote after the picture, and a
  file cut short is refused with a word on why. Your pictures live in
  `journal/card-pictures` in your own data, never in the program, and a
  backup carries them.

## v1.13.0, 02.11.2026

- **A written card opens to be read.** The daily and the weekly card show
  their figures at the top, each section as you typed it with its line
  breaks, empty sections left out and the trades assessment as a table.
  **Edit** at the top right opens the form, Save and Cancel bring you back
  to the card. A day or a week with no card yet still opens straight as the
  form, so one click from the calendar starts a new one.
- **Screenshots in a form are put in order by dragging.** Drag a thumbnail
  to another place in its frame and the saved order follows what you see,
  pictures just pasted among the saved ones too. The pictures of updates and
  of a playbook review stand under their lines in the text and keep the
  order of the text.
- **The cross on a screenshot can be undone.** For eight seconds the frame
  says `Screenshot removed · Undo`, and Undo puts the picture back where it
  was. Taking a picture out now counts as a change, so leaving the form asks
  first, and Undo with nothing else changed takes that back too.
- **Screenshots on the pages are previews.** On the trade, plan, note and
  playbook pages a picture is at most half the card and 480 pixels wide, the
  pictures of one block stand side by side, and a click opens the chart
  whole, as before. A narrow window still gives them the full width.
- **A weekly card follows its trades.** Its PnL and trade count come from
  the trades entered that week and are worked out again on every look, so a
  swing still open when the card was written brings its result in when it
  closes, the week after included, and the card agrees with its own
  assessment. A figure typed in the form, or one an earlier card was saved
  with before its trades closed, is kept and shown under the journal's as
  "written on the card", without taking its place. Reports and Statistics
  still count a trade in the week it closed.
- Fixed: on the edit page of a playbook the screenshots of the review could
  not be taken out or pasted in. The cross and Ctrl+V work there now.

## v1.12.0, 02.11.2026

- **Backup** on the Accounts tab. **Download backup** gives one file,
  `Plainbook-2026-10-31.plainbook`, with the whole journal in it: the
  trades and their screenshots, the accounts and the money moved, the
  playbooks, plans, notes, cards and reports, the lists of pairs and words,
  the settings and the records of the trash. It is a ZIP under a name of its
  own, so renamed to `.zip` any archiver opens it and the records inside are
  the same plain files. The pictures are stored as they are and not packed
  again, so a journal with many screenshots saves in seconds. A file put in
  by hand under a name another system could not keep (a colon, a
  backslash, a twin differing only in capitals) is left out and named on
  the restore page, so every backup made restores.
- **Restore** takes such a file back. Choose it on the Backup card and press
  **Restore**: nothing changes yet. A page puts the journal now beside the
  backup, trades, accounts, money records, playbooks, plans, notes, cards,
  screenshots and the trash, and says when the file was made and by which
  Plainbook. It warns when the file comes from a newer Plainbook, when it
  holds fewer trades than the journal does now, and when some of its files
  do not read; those are restored as they are and named on every page, the
  way the journal names such a file. A file that is not a whole backup, or
  one that was damaged on the way, is refused with the reason, and the
  journal stays as it was.
- **Nothing is written over.** The journal you had, and the records of its
  trash, go to `.trash` whole, as `journal-<date and time>.before-restore`,
  and the Backup card lists it under **Replaced by a restore** with a **Put
  back** button, which swaps the two again and keeps the journal it replaces
  the same way. A restore started and never taken is cleared once it is a
  day old, at the next start of the journal or the next restore.
- **A double click on a `.plainbook` file** opens its restore page: the
  journal that is running is handed the file, and a journal that is not
  running is started with it. The file stays where it is. On Windows
  `desktop/plainbook-startup.ps1` ties the file type to the journal for the
  current user (no administrator, and `-Remove` takes it out with the
  shortcut); on Linux `desktop/plainbook-backup.xml` and
  `desktop/plainbook-backup.desktop` do it, the commands are in INSTALL.md.
  macOS has no double click, since the download there is a bare program and
  not an application; the **Restore** button works the same.
- On Windows a second copy of the journal no longer starts on the port the
  first one holds; it opens the running one, as on the other systems.
- The Backup card is in Plainbook Lite too. The download is refused when
  another site asks for it, and the upload goes through the same check of
  its origin as every form.
- **Add from the catalogue** under Trading pairs on the Accounts tab: 125
  instruments in groups (forex majors, minors and exotics, metals, energy,
  commodities, indices, crypto), each with its icon and a tick box; the
  ticked ones join the list at one press, and the ones the list holds stand
  ticked and grey. Typing a pair into the field suggests the same names.
- **Typing in the pair field narrows its list again.** The filter marked
  the pairs that did not fit as hidden, but a style rule of the list showed
  them anyway, so since 1.5.1 the whole list stayed open whatever was typed.
  Enter with the list open now picks the marked pair, or the only one left,
  and otherwise closes the list; it no longer saves the trade with half a
  pair typed.
- **The pair field of a trade or a plan suggests the catalogue too.** It
  offered only the pairs of your list and the ones you had traded, so the
  first trade on a fresh journal got no suggestion at all. From the first
  letter it now also offers the catalogue instruments whose names start with
  it, after your own pairs; a click on the empty field still shows only
  yours.
- **A grey winrate says why** when you point at it in a table: how many
  trades it stands on, that fewer than five are too few to read as a rate,
  and that break-even trades are not counted.
- **Many more icons.** Flags for 28 more currencies (SAR, AED, QAR, KWD, RON,
  BGN, UAH, KZT, TWD, IDR, MYR, PHP, CLP, COP, ARS, EGP, NGN, KES, MAD and
  others) and for Austria, Belgium and Portugal, coins for 27 more crypto
  coins (SOL, XRP, BNB, DOGE, ADA, TON, LTC and others), natural gas, coffee,
  cocoa, sugar, wheat, corn, soybeans and cotton, and the index names brokers
  use for them (VIX, NIFTY50, KOSPI, SA40, IBOV and others). The letters of a
  coin standing behind another are moved into the half that shows, so `Au`
  in front of a dollar no longer reads as `A`. `BRENTUSD` gets its oil drop.

## v1.11.0, 31.10.2026

The report cards at a glance. The Cards tab is a calendar of a quarter on
one screen, with every day's card on its square and the days you traded
without one marked, and a card's trade lists say how each trade ended.

- The **pick a trade** list over the best trade of a daily or weekly card
  says how each trade ended, `USDCHF short, 29.10 · Win +2.76 R`, and
  colours the line by it: green won, red lost, amber break-even, blue still
  open. The text it puts into the field is the name alone, as before.
- The **trades assessment** of a card opens with three lines, or one for
  every trade of the period when there were more, and **+ line** adds
  another, **×** takes one away. It had five fixed lines, and a week with a
  sixth trade could not grade it.
- The **Cards** tab is a calendar of a quarter instead of two long tables,
  one screen in any window. A day with a card shows its PnL, trades, grade
  and the start of the overview, and the whole card under the pointer; a
  dashed square is a day you entered a trade and wrote no card for; the
  weekly card ends the row of its week. A click opens a card or starts one,
  and the year and four quarter buttons above choose the quarter.

## v1.10.0, 30.10.2026

Notes and plans you can read without opening them. A note tile shows its
scheme and the line you wrote on what to remember, and the past plans show
how they went right in the list.

- The **Notes** tab says what each note is about at a glance. A note has a
  **takeaway**, a line or two of your own on what to remember, written under
  the title in the form and shown as the lead of the note page. The list is
  now tiles instead of a table: the first screenshot of the note whole, so a
  scheme stays readable, then the title, the takeaway (the first line of the
  text for an older note without one), a line with the date and the flags
  of the pairs of its examples, and a line that says what the examples did,
  `2 examples: 1 won, 1 lost · Σ R +0.50`, the Σ R being only the total of
  the trades tied to the note. Search finds a takeaway and shows it first.
- A note can be **pinned**, which puts its tile first in the list, and
  **marked outdated**, which folds it into an Outdated section below, dimmed, still
  found by Search; **Still true** brings it back. The note page shows a line
  of facts under the title (date, pairs, examples and their Σ R), a contents
  line when the note has three or more headings, and since when a note is
  outdated. Older note files read as they were; the three new keys are in the
  head of the file only when set.
- The **Plans** tab keeps the plans in force apart from the past ones. The
  **Current** table on top lists the plans that cover today and the ones that
  start later, with the time left. **Past** below lists the plans that have
  run their course and the voided ones, newest first, and shows their
  figures without opening the plan: trades with their won, lost and
  break-even in words (`5 · 3 won, 2 lost`), winrate, Σ R, PnL, how many trades went with the narrative and
  how many against, and a line under the table with the total of all past
  plans. The latest 20 are drawn, **Show all** lists the rest. A narrow
  window drops the winrate, the PnL and the narrative column.
- The plan menu of the trade form offers only the plans that cover the day
  of the entry, not every plan in the journal. Change the date and the menu
  follows, so a trade written in for last Tuesday sees Tuesday's plans. A
  voided plan is no longer offered; a trade you edit keeps its own plan in
  the menu whatever its days, and a day no plan covers says so.
- The slider on **Past the stop** no longer throws the Statistics page back
  to the top: on release the page comes back on the card. The card also
  keeps its column while the slider moves; it used to jump to the other one
  when the number of losses it listed changed.
- The Accounts tab calls the lists of the trade form by what they hold,
  styles, timeframes and execution formats, where it used to say "words".

## v1.9.2, 25.10.2026

Small things a user asked for. A break-even is amber wherever the journal
shows it, the lists on Accounts let you remove several at once and the
page stays where you were, archived accounts fold away, and a fresh form no
longer looks filled in.

- A break-even in the list of trades and on the page of a trade is amber,
  the word and its money, the way the winrate tiles and the charts draw it;
  it used to be grey there.
- The lists of the trade form on Accounts (styles, timeframes, execution
  formats) let you remove several at once: tick them and press **Remove
  selected**. The styles still keep at least one.
- A button on the Accounts tab no longer throws the page back to the top
  with every fold shut: it comes back on the card, list or fold the button
  was in, open, so the next timeframe or the next record is right there. A
  refusal or a longer answer is still said at the top of the page, with the
  fold open below it.
- Archived accounts fold away under the active ones, in **Archived** with
  their count, instead of standing among them in the table.
- An empty field no longer looks filled in: the example in it is drawn darker
  than before and the name of the field above it lighter, so a new trade or
  playbook shows at a glance what is still to be typed.

## v1.9.1, 21.10.2026

A new licence that says plainly what the old one left open: the journal is
free for your own trading, prop firm accounts included. A journal of a few
thousand trades opens and saves fast, and the pictures of a long one keep
their shape.

- **The licence is PolyForm Shield 1.0.0 from this version on.** The journal
  is free for any purpose, your own trading on personal and prop firm
  accounts included, which the noncommercial licence did not say plainly.
  Selling it, selling it under another name, or building a competing journal
  from it stays forbidden. Versions 1.5.1 to 1.9.0 keep PolyForm
  Noncommercial, and use for your own trading, including prop firm accounts,
  is permitted for them too. Versions up to 1.5.0 stay MIT.
- Editing a trade keeps its execution formats in the order the trade had
  them, and a format ticked anew goes after them; a save used to put them
  all back in the order of your list.
- A journal of a few thousand trades opens fast. When the list on the front
  page holds more than 300 trades, it draws the newest periods, each whole, up
  to 300 rows (the newest period always), and **Show all** under the list
  draws the rest; a shorter list looks as it did. A
  save no longer reads every trade off the disk again, only the ones that
  changed, and the Reports tab no longer slows down faster than the journal
  grows.
- The R distribution on Statistics keeps its height on a journal of
  thousands of trades: a crowded column packs its dots closer instead of
  growing the card, and every trade still has its dot.
- The curve of an account of nine digits or more keeps the first digits of
  its balance labels; they used to run off the left edge.
- On the page of a trade, the curve of the account no longer draws the entry
  after the exit when the exit was written without its hour, and the words
  of an entry and an exit at the end of the line no longer cover the balance
  printed there.

## v1.9.0, 10.10.2026

The journal comes in two editions now. Plainbook Lite keeps the trades, the
statistics and the accounts, and puts the rest away until it is wanted. The
window can be cut to half a screen. Before the release the whole journal was
walked page by page, and what that walk turned up is fixed here.

### Plainbook Lite

- **One switch, two journals.** Plainbook Lite is for a trader who only
  wants the trades. The playbooks, plans, notes, cards and reports are
  hidden, and so are the plan, playbook and checklist fields of the trade
  form, By playbook and What a rule costs on Statistics, and the same rows
  in Share. The switch is the small **lite** beside the name in the header,
  and again on Accounts under the journal's clock. A new journal opens as
  the full Plainbook.
- **Lite hides, it never deletes.** What was written stays in its files and
  comes back when the switch is turned off. A trade edited or closed in Lite
  keeps the plan, playbook and ticks it already had. The Trash card in Lite
  shows trades, accounts and adjustments, and says how many records of the
  full Plainbook wait there. A hidden page opened from an old tab says it is
  turned off and links to the switch.

### New

- **Half a screen, whole journal.** Snap Plainbook to half your monitor and
  it folds instead of spilling: tables close ranks, each account stacks into
  its own block with its prop rules spelled out in full, and anything too
  wide scrolls inside its card while the page stays put. A window wider than
  1150 pixels looks as it did.
- **Reopen.** A closed trade has **Reopen** on its page. The result, the PnL
  and the exit are cleared and the trade is open again under the same id,
  with its idea, updates, screenshots and conclusions kept.
- **An error of a report opens its card.** The whole line under *Errors
  written on the cards* is a link, and the card it opens has a button back
  to the report, which stays after the card is saved.
- **What was written can be put right.** The entries of a playbook review,
  with their pictures, are in the playbook's Edit form. The one-line note of
  an imported trade is in its Edit form. The name and currency of an account
  are on its Rules page; the id and the start balance stay, and a new
  currency only relabels the sums, it converts nothing.
- **Search reads the reports.** The conclusions written into a report are
  found along with everything else.

### What the audit found

- A trade opened from a report, a note or a cut of Statistics lost its way
  back after Edit, Close or Share. It keeps it now, through the save.
- The dots of the R distribution opened a bare trade. They carry the way
  back like the bars beside them.
- A missing plan, note, playbook or report sent Back to the Journal. It goes
  to its own list.
- Close from Open positions landed on the trade. It returns to the front
  page.
- A prop account that closed +600 for the day with 503 still at the stops
  read "daily loss limit reached". The closed result now counts.
- On a journal whose clock is not the computer's, + DRC, the period tile,
  the running month of Reports and the dates on updates and deposits
  followed the computer. They follow the journal.
- The tile of this month dropped a trade entered last month when the list
  was filtered by month. It counts what closed in it.
- A new trade could take the id of a trade in the trash, and the notes that
  named the deleted one moved to it. Ids in the trash are kept.
- A trade whose account was gone moved quietly to the first account on
  save. The save is refused and says why.
- A shared selection cut to one account printed the account's name, which
  usually carries its size. It says "one prop account".

### Under the hood

Accounts used to read the whole journal on every look and now opens in a
hundredth of a second. A link from another site can no longer write its own
words into the journal's banner or load a screenshot to learn which days were
traded. The guard that keeps records out of the repository reads every commit
of a push, so a record added and removed again is caught too.

## v1.8.4, 09.10.2026

The journal installs from PyPI with one pipx command, and comes up with
the computer on Windows and macOS from a ready sample.

- **On PyPI.** `pipx install plainbook-journal` installs the journal, and
  `pipx upgrade plainbook-journal` brings the next version. Every release is
  published there by GitHub itself, with no token kept anywhere.
- **Autostart on Windows and macOS, ready made.** `desktop/plainbook.plist` is
  the LaunchAgent for a Mac, and `desktop/plainbook-startup.ps1` makes the
  startup shortcut on Windows, for the downloaded file or the source alike,
  and takes it out again with `-Remove`.
- **`--background`.** The start an autostart uses: it opens no browser, and
  on Windows the downloaded file leaves no console window on the screen. The
  journal started so is stopped in the Task Manager.

## v1.8.3, 07.10.2026

What you write is kept as written: no figure is rounded on a save, a file
from Windows reads right, and hand-written text in the files survives the
forms. The times the journal fills in follow its own clock.

- **Copper has a coin of its own.** COPPER, COPPER-C and XCUUSD get a
  copper coin marked Cu next to gold and silver, in place of a plain coin
  with the letters COP.
- **Broker suffixes.** USDTRYm, BTCUSDTm and the like get the coins of both
  currencies.
- **R is not guessed.** When the balance at entry is not above zero, R shows
  a dash with a notice instead of a made-up number.
- **A deposit or withdrawal with the wrong sign in its file is caught.** A
  file under adjustments/ edited by hand so that a deposit holds a minus or a
  withdrawal a plus is not read and is named at the top of every page, so it
  cannot move the balance the wrong way. The form sets the sign itself, as
  before.
- **Empty journal.** The list says "No trades yet" instead of "Nothing
  matches the filter", and the total R tile shows a dash instead of +0.00.
- **Renaming a daily or weekly card keeps everything.** The text written
  above its sections and the fields added by hand move with it to the new
  date.
- **An id that does not match its folder** is named: a trade, an account or
  a money record on every page, a plan, playbook or note on its own tab. The
  folder's name is taken as the id.
- **Focus rings and short transitions** on buttons and links.
- **Bad card or week addresses** show an error page.
- **Names Windows reserves** (con, aux, nul, com1 and the like) and the
  colon are refused or renamed where ids are made, so a saved record always
  opens.
- **Figures are saved to the last digit.** A risk or a sum with more than
  four decimals was rounded on save, so 0.00004 turned into 0; it is kept
  as written now.
- **Files written on Windows read right.** CRLF line ends, a lone CR and a
  byte order mark no longer double the lines or empty your lists.
- **Text that looks like a heading is kept.** A line starting with ### inside
  an idea, an analysis or a note, and a heading written twice in a file, keep
  every part on save.
- **Saving keeps what you wrote.** Prose under a playbook's filters, a plan's
  opening text and an open trade's exit are kept, a pipe sign inside an
  assessment is written as a slash so the cells stay in place, and playbook
  versions sort as numbers.
- **Your own notes in the owner's files stay.** Keys and text added by hand
  to pairs.md, vocabulary.md and settings.md survive a save from the
  interface.
- **New checks on forms.** A new account's currency must be 2 to 6 letters or
  digits, and a setup's description cannot hold a heading or a checkbox,
  which would be read back as another setup or rule.
- **The journal clock is used in more places.** The stop-to-breakeven time,
  the new-trade and close forms, the time an open trade has been held, the
  playbook limits above the checklist and the report periods follow the
  journal timezone, not the computer's.
- **Prop minimum trading days follow the firm's day**, and untimed losses
  and fees count on the right day.
- **Safer server.** A currency or account name cannot inject markup, pages
  cannot be shown inside a frame, bad addresses and broken form bodies get
  a clear error instead of a dropped connection, and an unexpected failure
  shows a page.
- **Faster pages.** The journal is reread only when its files change, saving
  loads it once, and the cards tab and reports scan it once instead of once
  for every period.
- **Ideas statistics.** The By account table keeps the money of each account
  apart, the header shows money only when one account is chosen, the "rest"
  line uses the same figures, and the filter form keeps the count you picked.
- **Figures.** A winrate over only breakeven trades shows a dash, and
  balances in reports round the way the totals do.
- **Account refusals** show as a notice on top of the Accounts tab instead of
  a fading toast.
- **Search** also looks in the reasons written under unticked rules and in
  the exit text, and its snippets show plain text without bold markers.
- **The risk cell follows the playbook** when you pick one in the trade form,
  and a risk typed with a non-breaking space is read.
- **An empty share** keeps its strip, so the stretch or the filter can be
  changed, instead of a bare 404.
- **Shared file prints better.** A hash link no longer hides the report, the
  first trade starts on a new page, and the bar controls show focus.
- **Small polish.** Sticky table heads sit under a wrapped header, card
  buttons and pair names line up, time fields look like the rest, switches
  show hover, ticks in rules sit level, the dim text is a little darker, and
  units stay with their figures on the tiles.
- **Tools.** The CSV import reads 2,500 as 2500, (12.5) and a typographic
  minus as negatives, and refuses a Lose row with a positive PnL.
  check_journal.py names the trades whose R cannot be measured and exits 1
  for them. The demo journal takes options, no longer writes a folder for
  --help and dates nothing after today.

## v1.8.2, 03.10.2026

Share over the list and on Statistics can be a stretch of the journal, and
every trade in the file opens. The screenshots stay unless you leave them out.

- **Share over the list picks its stretch.** The strip over the preview has
  a row of its own: the last 10 or 25 trades, the last week, month, three
  months or year, everything, or two dates of your own. Pressed from the
  front page, Share no longer has to mean the whole journal since its first
  trade.
- **Every trade of a shared file opens from the list, screenshots or not.**
  A long selection or a report sent without its screenshots used to be a
  flat list; now each line opens its trade in text, with the way back to the
  list and to the trades either side, in a file still light enough to send.
  The switch is called *Without screenshots* now.
- **The screenshots go with every shared file unless you leave them out.**
  A selection or a report of more than fifteen trades used to drop them on
  its own; now only *Without screenshots* does, and the strip says the
  weight before the file is built.
- **Share on the Statistics tab.** Next to CSV: the figures of the cut and
  the closed trades they were counted on, as one file, with the same choice
  of stretch. Here the stretch goes by the exit, as the figures of the tab
  do.
- **The latest trade is on top of a shared file.** The list of a selection
  and of a report goes from the last exit back, and next leads down it.

## v1.8.1, 02.10.2026

Bug fixes and speed after a check of everything 1.8.0 added: no number is
rounded by a save any more, a hand edit and a heading typed into a text
survive the next save, a file that does not read is named instead of taking
pages down, and the Reports tab opens at once on a journal of several years.

- **The Reports tab is fast on a long journal.** Every month and quarter on
  the shelf read every daily card from the disk again, so five years of cards
  took seven seconds to open; the cards are read once now and the shelf opens
  in a fraction of a second, with the same figures.
- **A save no longer rounds a number.** The PnL of a trade, of a daily and a
  weekly card, the risk, and the rules of a prop account went back into their
  forms with six digits, so saving a form for a word in the idea turned
  12 345.67 into 12 345.7 and a million into exponent notation. The forms and
  the CSV export carry the figure exactly as the file holds it.
- **A line typed as `## ` stays where it was typed.** A heading inside the
  conclusions, an update or a plan's review was read back as a section of its
  own, and the text under it was lost or put in the place of another section
  on the next save. A trade file edited by hand also keeps the text above its
  idea, under its exit and under a heading of your own when it is saved from
  the interface.
- **A settings, vocabulary or pairs file that does not read is named** at the
  top of every page, and the journal goes on with its defaults until the file
  is fixed, refusing to save over it; it used to leave every page blank. `tools/check_journal.py`
  reports those files too. One plan that does not read no longer keeps the
  New trade and Edit trade forms from opening, and a plan or a report whose
  files do not all read can still be shared.
- **Changing the date or the pair of a trade** carries its new address into
  the notes that hold it as an example and the daily and weekly cards that
  graded it, so they keep showing it.
- **Removing one update picture** in the edit form of a trade or a plan no
  longer moves the next picture under the wrong update.
- **The fall of an account in money** on the Statistics tab is no longer
  hidden by a deposit made during it, and its percent is of the real balance
  at the high. The figure at the end of the equity curve counts the fees, so
  it agrees with the result of the account.
- **Trades | Ideas pairs copies one to one.** A re-entry on one account on
  the day a copy was taken on another used to be folded into that copy and
  disappear from the winrate and the EV.
- **The Prices card** no longer counts a target as missed when the trade has
  neither a best price nor an exit price to judge it by.
- **Management rules ticked only at the close** hold the version of the
  playbook, so the trade counts in what a rule costs and the rules cannot be
  reordered under it.
- A risk typed with a minus is refused instead of being saved as a tiny
  percent. A save the journal refuses offers the way back to the form and
  says that pasted pictures have to be pasted again. A form saved while a
  screenshot is still uploading stays guarded if the upload fails.
- The payoff tile leaves out the profit factor when the selection spans
  accounts in different currencies. A weekday whose EV is zero is drawn amber.
  The list of trades in a shared document scrolls inside its card on a phone.
- An account name or a word of your lists with a quote, an apostrophe or
  `</script>` in it no longer breaks the charts or the note form.

## v1.8.0, 23.09.2026

A trade now says more about itself, a prop account is held against the
rules of its own firm, and the statistics and the reports draw what used to
be read off tables. Under it, a round of fixes to how money, risk and time
are counted, and a journal that is safer with your files.

### Pictures

- **The trade page has a passport** beside its fields. The result against
  the risk the trade was sized for, with the other trades of the account as
  ticks and its place among them by R. The time in the market, with the
  stretch at risk and the stretch after the stop went to the entry. The
  curve of the account with the scale of the balance and the dates, the
  entry and the exit marked on it.
- **The R distribution is one line.** Every closed trade is a dot at its R,
  the trades of one R stacked, so a loss and a win of the same size stand
  the same distance from zero and a loss past the stop is seen where it
  lies. Point at a dot for the trade, click it to open it. The Losses and
  Wins tables under the line count the buckets the two rings used to.
- **Day by day in the reports.** A month lies as a calendar on its back, a
  column on every day that closed a trade, as tall as the R the day made or
  lost. A quarter shows its three months side by side on one scale.
- **The Reports tab draws the path of R** of every month and quarter, and
  every year day by day under the shelf.
- **By weekday** on the Statistics tab: the EV of the trades by the day of
  the week they were entered on.
- Every picture says its figures under the pointer at once, and the tiles
  of a strip have depth without a shadow.

### Prop firms

- **An account is a broker account or a prop account**, and a prop account
  holds the rules of its firm: the daily loss limit, the max loss (static,
  trailing, or trailing to the start balance), the profit target, the
  minimum trading days, and the hour and the clock the firm's day begins
  on. A sum is typed as money or as a percent of the start. Every firm
  writes its own rules, so the journal carries none of them; they are
  copied from the firm's page.
- The row of a prop account on the Accounts tab says where it stands
  against each rule, the open trades at their stops included, in amber near
  a limit and in red once one is reached. The front page keeps the balance
  alone.
- **The journal's clock**: the clock the times of the trades are written
  in, so the day of a firm on another clock is cut in the right place.
- Fees count in the daily loss limit, as a firm counts them.

### Prices and statistics

- **Prices on a trade**, all optional: the entry, the stop and the target
  when it is opened, the exit and the best and worst price when it is
  closed. The stop is 1 R by price, so they read in R whatever the pair:
  the RR planned, the exit, how far the trade went for you (MFE) and
  against you (MAE), what a winner gave back from its best. A Prices card on
  the Statistics tab sums them up, and the least RR of a playbook is checked
  against the target typed.
- **Trades or ideas.** A position taken on two accounts at once is two
  trades and one decision. A switch on the Statistics tab counts it once,
  with the mean R of its copies, so the winrate, the EV and the deepest fall
  describe your decisions and not the number of accounts you ran them on.
- **Profit factor** in money beside the payoff, and the deepest fall of the
  balance in money and percent when one account is chosen.

### Forms

- **Screenshots** open over the page on a click and zoom to their own size
  on a second. They can be dragged in from a folder or picked with Choose a
  file as well as pasted, and Save pressed while one is still on its way
  waits for it.
- **Hour not known**: a box under the entry and the exit. Midnight is a
  time like any other; the box is what says the hour is unknown.
- A deposit, a withdrawal or a fee can carry its hour, and then stays out
  of the balance of a trade opened earlier that day.
- A form with text or screenshots in it asks before the page is left.
- The fields of money take a figure the way a terminal prints it, with a
  space between the thousands, and refuse `nan` and `inf` with the name of
  the field.

### Fixes

- A risk typed in money is measured against the balance of the entry date,
  so a trade written in a week late keeps the R it had.
- The journal refuses a request made under a foreign host name, which
  closes the way a web page could read it through DNS rebinding.
- Saving screenshots is safe against a crash and against a file held open
  on Windows, a record is on the disk before it replaces the old file, and
  two pictures pasted at once no longer take one name.
- Long journals open faster: the balances are replayed in one pass, and a
  screenshot the browser already holds is not sent again.
- A month under a quarter on the Reports tab keeps the colour of its Σ R.

### Downloads

- A file for Macs with an Intel processor joins the Apple silicon one, and
  the Linux file is built on Ubuntu 22.04 so it starts there and on every
  newer system. The files know the clocks of every prop firm by name.

## v1.7.2, 23.09.2026

Bug fixes and tidying after an audit of the whole journal: a record that does
not read is named wherever it is looked at, a few pages that could fail
quietly no longer can, the interface agrees with itself, and the tools that
check the journal are checked themselves.

- **A card that does not read no longer takes the Reports tab down.** One
  daily card with a mistyped date used to leave every report and the shelf
  with a traceback; now the card is named at the top of those pages and left
  out of the figures, the way every other page treats such a file. The same
  for a plan, a note, a playbook, a daily or weekly card opened by its own
  address: the page says which file and why, with the way back, instead of
  failing.
- **An address with nothing under it gets a page of the journal**, with the
  navigation and a way back, instead of two words on a white page: a trade
  moved to the trash and reopened from the browser's history, a mistyped id.
- **Closing a trade whose screenshot is gone from the disk works.** A picture
  the record named and the folder no longer held stopped Close, Edit and the
  duplicate with an error; the missing picture is let go and the rest saved.
- **The equity curve by date keeps its order** when several exits of one day
  carry their hour: two afternoon exits used to be pushed past midnight and
  the curve ran backwards to the next morning's trade.
- **A closed trade cannot be closed again.** A close form left open in a tab
  and sent later rewrote the result and ticked the management rules afresh;
  it is refused now, and the close address of a closed trade opens its edit
  form.
- **Symbols written apart or with a broker's suffix get their flags:**
  `EUR_USD`, `XAU/USD`, `EURUSDm`.
- **A trade tied to a playbook by `tools/attach_playbook.py` carries no
  version** until its rules are ticked, the way the interface does it.
- **The shared document of a trade no longer names the account.** Traders
  name accounts by their size, and the footer promises the size stays home.
- The word the last page said no longer rides onto the error page of the
  next form; after a form on the Accounts tab the message stands once, as a
  toast when it is short and as a card when it is a sentence.
- Words of the interface, in one voice: the daily and weekly cards say PnL
  like the rest of the journal; the table of rule costs is headed *What a
  rule costs* on the Statistics tab and in a report as on the playbook's
  page; the search lists a *daily card* and a *weekly card*; a week with one
  trade reads *1 trade*; the page of a plan is headed by its dates, pair and
  title, so two weekly plans no longer share the title *weekly*; `+ DRC` and
  `+ WRC` say what they open when hovered; the edit and close forms are
  titled *Edit trade*, *Close trade*, *Edit plan*, *Edit note*; a limit's
  unit stands in brackets; the delete confirmation of an account says the
  account moves to the trash; an empty day's card says no trade closed
  instead of *+0 $*; the shared document says *break-even* and *winrate*.
- **The equity curve and the reports share one calendar**, and the report
  helpers that had grown copies of their own are folded back; the tools that
  guard the repository and check a journal, the draft pictures of a form, the
  daily loss limit and the documents of a period are covered by tests of their
  own, and the browser check of the forms passes on a fresh demo journal.

## v1.7.1, 21.09.2026

A trading plan leaves the journal the way a trade does: as one file, with
its screenshots inside and no money in it, to be read by another trader.

- **Share on a plan.** The page of a trading plan has the same Share button
  a trade has: one HTML file with the analysis and its screenshots, what was
  to be done, the updates, the review, and the trades tied to the plan with
  their result in R. No money in it, and the preview with the weight of the
  file before anything leaves.
- In a document, the bold date of an update stayed alone on its line and the
  words after it began with a colon; the line reads whole now.

## v1.7.0, 18.09.2026

The journal packed into one file per system, so that it runs on a machine
with no Python and no agent, and a package for pipx, next to the source it
always was. The interface and the records are unchanged; a Windows bug in
the records is fixed.

### What is inside the file

`Plainbook-1.7.0-windows.exe`, `Plainbook-1.7.0-macos-arm64.zip` and
`Plainbook-1.7.0-linux-x86_64` are not installers. Each is the source of this
very release, unchanged, packed together with a Python interpreter by
PyInstaller into a single file, which unpacks itself into a temporary folder
when started and is gone from there when stopped. It installs nothing, writes
nothing into the system, registers no service, and talks to no network: the
server binds 127.0.0.1 as it always did. What it writes is your records, in a
`Plainbook` folder in your home, as the same markdown and PNG files that
every other way of running the journal reads. Removing it is deleting the
file.

GitHub builds the files from this tag on its own machines, by
`.github/workflows/release.yml`; the log of the build is public on the
Actions tab, and each file is attested: `gh attestation verify <file>
--owner stop-loss-enjoyer` proves that a file came out of that build and was
not touched since. Windows and macOS warn about an unsigned file on the
first run; the README says what to click and why.

### Added

- **The file per system on every release**, described above. Started, it
  prints the address and the records folder in a small console window,
  opens the journal in the browser, as a window of its own when Chrome, Edge
  or Brave is installed, and stops when the console window is closed. A
  second start while the journal runs opens the browser on the running one
  instead of failing.
- **A package**: `pipx install git+https://github.com/stop-loss-enjoyer/plainbook`
  gives the `plainbook` command, the same server with the browser opened on
  it and the records in `~/Plainbook`. `pyproject.toml` describes it and is
  needed for nothing else: the source runs as before.
- `python3 -m plainbook` alongside `python3 -m plainbook.server`.
- `PLAINBOOK_OPEN`: `0` keeps a start from opening a browser, `1` makes the
  module entry open one. The autostart units and the tests open nothing, as
  before.
- README: an **Install** section with the four ways in (the file, an agent
  with the source zip, pipx, git) and **Checking a downloaded file**, on the
  public build, the attestation and the warnings of Windows and macOS about
  an unsigned file. INSTALL.md: getting the code without git, and autostart
  with the file.
- The tests run on Windows and macOS as well as Linux on every push, and the
  release build runs them on the machine that builds the file before packing
  it.

### Fixed

- **A screenshot pasted on Windows was written into the record as
  `shots\\idea-01-01.png`**, with the backslash of the system instead of the
  slash of markdown. The browser hid it, since it reads a backslash in an
  address as a slash, but the record was wrong, and a journal folder copied
  from Windows to a Mac or to Linux lost its pictures. Records are written
  with the slash now, and a record that carries a backslash is read as the
  same picture and comes right on its next save. The first run of the tests
  on Windows found it.
- A record that does not read is named with a slash in its path on Windows
  too.

## v1.6.2, 16.09.2026

A map of everything the journal already does, for the agent that is asked to
add something. No change to the interface or the records.

### Added

- `FEATURES.md`: what exists, on which tab, and which requests it answers,
  in the words a trader uses. A person who shared the journal with a
  friend saw the friend's agent build a **Trading System** tab, because the
  words were on no tab of the navigation: the trading system is the
  Playbooks tab, and it had been holding the same rules all along, with
  the checklist, the limits and the cost of every rule that the copy did
  not have. The map names the home of every such thing, from a trading
  system to a watchlist, and `AGENTS.md` now sends an agent there before
  any code is written. If you keep the journal with an agent, this file is
  the update: the code is the same as 1.6.1.

## v1.6.1, 11.09.2026

A plan the market went against is voided rather than deleted, the stop edge
is a slider of your own, the Statistics cut steps back one click at a time
and lists the trades of any cut, an open trade takes dated updates, and the
risk of a trade can be written as money.

### Added

- A plan can be voided: the **Void** button on the plan page asks for the
  reason and calls the plan off. It stops being current and is marked
  **voided** in the list and on its page, and everything else stays: the
  analysis, the trades tied to it, the reason under Updates with the date,
  so the mistake can be read back later. **Restore** undoes it.
- The list of plans marks the state of each one with a coloured pill:
  green for the current plan, blue for one whose days have not come, red
  for a voided one.
- The stop edge is set by a slider in the head of **Past the stop** on the
  Statistics tab: from 1 to 2 R by tenths, 1.2 until moved. It is how much
  a stop with the fees on it may cost before the loss is an overrun, and
  the rings, the Past the stop table and the mistakes of every report are
  recut by it, the old months included. The card now stands even when no
  loss went past the edge, so the slider is always there.
- **← Back** in the head of the Statistics tab takes one step back in the
  cut: a pair, then a month, then Back leaves the month and keeps the pair.
  The trades of any cut, not only of a period, are listed at the foot of
  the page as **Trades of this cut**, and **The trades** jumps down to them.
- Updates of an open trade: the **Update** button on the trade page leads to
  a form that writes a dated line under the trade, with a screenshot if one
  is pasted, and touches nothing else. The updates stay after the close, go
  into the Share file, are found by the search and are edited from the
  trade's form.

### Changed

- The risk field of the trade form takes a sum of money as well as a
  percent: `150$`, `$150` or `150 usd` is turned into the percent of the
  account's balance, to two decimals, and the line under the field says what the other
  figure is either way. The rows of a duplicate take money the same way,
  each against its own account.

## v1.6.0, 09.09.2026

Market notes with the trades that show them, a stop moved to breakeven that
frees its risk, the Statistics tab and the reports read at a glance, a trade
or a report as one file to show another trader, and a front page filter that
survives a trade being opened.

### Added

- **A copy forgotten at the entry.** The **Duplicate on other accounts**
  block of the new trade form now stands in the form of an open trade too:
  tick the account, set the risk, and **Save** writes the copy there with the
  idea and the screenshots as they are now. An account that already holds
  the position says so in place of the box. A closed trade is not copied.
- **Market notes.** A **Notes** tab, for what is about the market rather than
  about one trade: a level a pair keeps respecting, a pattern that comes back,
  a lesson wider than a day. A note is a title, a date and blocks, each a
  heading of its own, text and screenshots pasted the way they are
  everywhere else; **+ block** adds another. The form ends with its
  **examples**: trades of the journal picked from a list of every trade, and
  the note page ties one more without opening the form. A row of the note
  opens the trade as it was written, and the trade page offers the way back
  to the note and says which notes it is an example in. Notes live in `journal/notes/`, a folder
  each with its shots, they go to the trash like a plan, and Search looks
  through them.
- **A trade moved to breakeven frees its risk.** A position whose stop stands
  at the entry cannot lose what it was sized for, but the journal kept
  counting it: three trades moved to breakeven and two fresh ones read as 5%
  at risk against the daily loss limit, when 2% was the truth. The open
  positions block on the front page now has a **Breakeven** button on every
  row, and the trade page has it beside Close trade. Pressed, the row shows
  a green BE chip instead of its money at risk, the title of the block counts
  the trades held that way, the tile of the account says how many, and the
  daily loss limit counts only the trades that can still lose. The trade
  says since when; **Risk back** on its page undoes a press by mistake. R is
  still measured against the risk the trade was opened with, and the CSV
  carries the moment in a column of its own.
- **What moving the stop is worth.** The Statistics tab grew a card, **Stop
  at breakeven**: the moved trades against the ones whose stop stayed, with
  the four figures every table shares, then how the moved ones ended, won,
  stopped at the entry or lost after the move, and how soon after the entry
  the stop went in the middle case. The report of a month says the same in
  one sentence under Process, in the file as on the page. The card and the
  sentence stand only when a moved trade is in the cut.
- **A trade, a selection or a report leaves the journal as one file you can
  show another trader.** Share, on a trade beside Edit, over the list beside
  CSV, and on a report, builds a document of it: one HTML file with the
  screenshots carried inside it, so it opens on any computer with no journal
  running and nothing fetched from the network. A trade goes whole, with the plan it
  followed, the idea by timeframe, the checklist and what each broken rule
  cost you in words, and the conclusions. A selection and a report go as their figures,
  their breakdowns and the list of trades, with the trades in full under them
  when you want the screenshots too, or without them when the file has to stay
  small. A file of forty trades with their screenshots would be a long
  scroll with no way to tell one trade from the next, so it reads as pages
  instead: it opens on the report, a line of the list opens its trade alone,
  and the head of the trade leads back to the list or on to the trades either
  side of it. Printed, every page goes to paper. What never travels is money: no PnL, no risk in money, no balance and
  no account size, only R and the percent the risk was written as. Share opens
  the document first, with a strip on top saying what the file will weigh, so
  nothing is sent unseen. Download builds the file in the page and counts
  itself up while it does, since a browser handed a plain link shows nothing
  at all until the file has arrived. Printing the file, `Ctrl+P`, turns it
  into ink on paper and gives you a PDF that reads like the journal.
- **The trades of a period stand on the page that counted them.** Picking a
  month on the Statistics tab and pressing The trades used to hand you to the
  journal, with no way back and, worse, with a different set of trades: the
  journal picks by the day you opened and the statistics count by the day you
  closed, so the same August held 38 trades on one page and 40 on the other.
  The list now stands at the foot of the Statistics page itself, and it is the
  very set every figure above was worked out on. It leads with two dates, the
  exit and the entry, so a trade that ran across the edge of the month is seen
  for what it is; the newest thirty stand open and the rest fold. Without a
  period chosen the button still opens the journal, where the two pages hold
  the same trades.
- **A report ends with the trades of its month.** The same card the Statistics
  tab grew, on the page that has always been a period: every trade the month
  closed, newest exit first, the exit and the entry side by side, thirty open
  and the rest folded. The tape at the top of a report says the shape of the
  month, one bar per trade; this says which trades those bars were. The trades
  in the header jumps down to it, and a row opens its trade with the button
  back to the report. It is read off the journal on every look like the rest
  of the page, so the saved file still keeps the figures and your conclusions
  and not a copy of the list.
- **A cut on the Statistics tab has a visible way out of itself.** Clicking a
  month narrowed the page and left no obvious way back: the words of the cut
  in the title do drop themselves, but they read as a heading, and the Reset
  of the filter form is behind the funnel. **Reset** now stands in the header
  beside it, whenever there is something to drop, and puts every closed trade
  back. It stands on a cut that matched nothing as well, which is the one
  screen with no rows to click your way out of.
- **A trade opened from the Statistics tab has a way back to the cut.** From a
  row of that list, from a bar of the trade by trade picture, from the best
  and worst tile: the whole cut travels and comes back, the pair and the
  account with the month, so August on EURUSD returns to August on EURUSD and
  not to a different page under the same title.
- **A loss past the stop is priced by what it ran past, not by the whole of
  it.** The stop is the attempt and the attempt was allowed: -1 R is the plan
  working, and commission and swap carry it to -1.2 R, which the trade was
  still sized for. The Past the stop table now carries an **over** column
  saying what each loss cost beyond that edge, with the total in the head of
  the card, and the Mistakes tile says it too. Five losses back at -1.35, -1.31,
  -1.26, -1.25 and -1.21 R are -6.38 R of losses and 0.38 R of overrun, and it
  is the second figure that says what the discipline cost.

- **The name of an account leads to its statistics.** On the front page the
  name over the balance is a link: it opens the Statistics tab with that
  account chosen, its own equity curve and its own figures, instead of the
  filter having to be set by hand.
- **The trades of a card are counted by colour.** The Cards tab said `3` for
  a week that had four positions in it, because the count of a week is what it
  closed. Both tables now say it the way the front page says a winrate: green
  won, red lost, amber break-even, blue still in the market when the period
  ended, no labels, the words in the tooltip. The daily table gained the
  column; the weekly card carries the same figures under its trades field, so
  the number and what stands behind it are read together. A card with no
  trades behind it in the journal keeps the count written on it.
- **The progress of a focus runs to 10, and every number says what it means.**
  The weekly card had a bare 1 to 5 under the focus, a scale that drifts
  because nobody wrote it down. It is now 1 to 10, each with its word, from
  `1 · not moved` to `10 · done, take a new focus`, and a line under the field
  saying that a 10 is a focus to retire and replace. Cards written on the old
  five read unchanged; their number stood for a fifth of the way, so it is
  worth revisiting by hand.
- **A position still in the market is graded on the card of the week it was
  run.** Both cards offer the trades the period held and did not close, as
  `USDJPY long, open since 01.09`, next to the ones it closed. A line picked
  from that list remembers which trade it names, so its result is the
  journal's answer and not a frozen word: `open` while the position is open,
  `Win +2.40 R, 18.09` once it closes, a fortnight later if that is how long
  the swing ran. The money of the card does not move, a period is still
  measured by the exits it had, and a result you type yourself is kept as
  typed. The row keeps the trade in a fourth cell of the file; a card written
  before it has three cells and reads exactly as it did.
- **The best trade of a card is picked, not only typed.** Over the best trade
  field, on both report cards, stands **pick a trade**, a drop-down of the
  trades of the day or of the week, the open ones among them, spelled as the
  assessment table spells them. What you pick is put into the text where the
  cursor stands; the list goes back to empty and saves nothing of its own, so
  the field stays the text it was. It is not drawn when the period held no
  trade at all.

### Changed

- **The Playbooks list says how its trades went, by colour.** Beside the count
  of trades a playbook has taken stand the same four figures the front page
  and the reports shelf show: won in green, lost in red, break-even in amber
  and the positions still open in blue. A count of eleven said nothing about
  whether the system was working; now the row does.

- **The process figure counts the days you traded, not the days something
  closed.** A card is written on the evening you took the trades, so `cards /
  days` on the reports shelf, in the process tile and on the process card of a
  report now counts a day by its entries. A swing that ran for a week and
  closed by itself while you were away used to bring a day of its own into the
  count, and a quiet day with one take profit filled looked like a day whose
  card you had skipped. The money of a period is still measured by the exit,
  as it was.

- **The sign of the journal is three lines of text and one candle.** The
  sheet with the folded corner read as a document icon from any office suite,
  and the candle on it was lost at the size of a browser tab. The new sign is
  the record beside what the record is about: three lines of plain text and a
  candle standing where the cursor would be, on the same two colours as
  before. It is a little larger in the header, and so is the name beside it.

- **The Statistics tab reads like a report.** It used to open on seven
  drop-downs, then a table, a chart, two more tables and the same three
  sentences printed under each of them, with no figure anywhere saying what
  the selection had actually done. It now has the zones of a report, in the
  report's order. The cut is written out as the title, `XAUUSD · swing ·
  Broker · August 2026`, every part of it a link that drops that part, with
  the funnel beside it and, under the title, how many trades closed, how
  many are still open and out of the figures, the money when every trade sits
  on one account, and how many closed trades the filter left out. Those left
  out are what the grey figures in the strip are read against. The strip is
  six figures: the EV per trade, the one number that stays comparable when
  the filter changes; the winrate, and beside it the winrate these trades
  would need to come out at zero; the payoff; the deepest fall from a high,
  between which dates and whether it has been made back; the mistakes, as a
  report counts them; and the best and worst trade, each a way in. Under the
  strip the trades stand one bar each in the order of the exits while there
  are thirty or fewer, and past that the weeks, months or quarters, each bar
  named while the picture has room for a name, a period that closed nothing
  keeping its place; the two rings of R beside it. A bar narrows the page to its period, counted by the exit the
  way the bar was counted, and the curve then starts at the balance the
  period began with, as a report draws it. Under the pictures the equity of
  every account across the page, drawn side by side, the account switch in
  the frame every other choice uses. Then the playbooks beside the rules,
  which are rule by rule as in a report, and the tables: the losses past the
  stop, the periods (the newest twelve open and the rest folded), pair,
  style, account, direction, entry timeframe, execution and time in the
  market. A row of the pair, style, account, direction or period table
  narrows the page to itself and the title drops it again, and a table whose
  value the page is already cut to is not drawn. The tables are dealt into
  the two columns by their height, so the columns end together whatever the
  journal put in them; the tables of a report are dealt the same way. A
  selection with no closed trade in it says so in one line instead of
  drawing a curve out of deposits alone. The CSV button now carries a period
  cut as it is, so the file holds the trades the page counted and not the
  entries of the months around them.
- **The deepest fall is worked out in the order the tape draws.** Two trades
  closed at the same stamp, which is what an exit written without an hour
  gives, used to be taken loss first; they are now taken in the order of
  their ids, the order the picture and the streaks already used. A report
  rebuilt after this update can show a different figure for a period that
  has such a pair in it, without a trade having changed.
- **A winrate worked out from a handful of trades stands in grey**, on the
  statistics, in the reports and on a playbook page. A row of one trade said
  `100.0%` in the same ink as a row of twenty, and there was nothing to tell
  them apart. Under five decided trades the figure is greyed, and a selection
  with nothing decided in it gets a hyphen instead of `0.0%`, which read as a
  run of losses.
- **The two rings of R are one size now**, the compact one, since both pages
  that draw them stand them beside another picture, and they read shorter:
  one line under them instead of five, the R written once in the middle of
  the ring instead of on every row of the list. What a stop costs and when a
  loss ran past it is said under Past the stop, and at length in the guide.
- **Streaks lost their card.** The longest run of losses is a clause under
  the deepest fall from a high, where it belongs: both say how bad it got.
  The longest run of wins and the run going on now are gone, the second of
  them being the first rows of the journal.
- **A report opens on a strip of figures.** A monthly or quarterly report
  used to be a summary table and a wall of tables under it, every number the
  same size, the profit and the mistakes to be looked for. It now opens on a
  strip of tiles, one figure each: the result in R and money, the winrate with
  the EV and the trades won, lost, break-even by colour, and the deepest fall
  from a high, each with the period before in grey under it; then the
  mistakes, the cards written against the days traded, and the best and the
  worst trade. Under the strip every closed trade of the period stands as one
  bar, in the order of the exits, against a dashed line at -1 R, the stop: a
  bar past it lost more than the risk allowed, and it shows without a label;
  a line marks every new week, or month in a quarter, and a bar opens its
  trade. The rings of the period stand beside it. Then **By playbook** with
  **Rules** next to it, every rule not met with what the trades that broke
  it brought, costliest first, against the trades that kept every rule, and
  the losses past the stop listed under it; **Process** with the errors you
  wrote on the cards of the period; and your **Conclusions**, in one place
  whether written or not, read as text with an Edit fold once they are. The
  tables come after, Σ R the one coloured column. Nothing is graded and no
  surface is coloured. A trade opened from a report carries a button back to
  it, so a bar of the tape can be followed and the report picked up again.
- **Mistakes are what the journal itself recorded.** A rule ticked as not met,
  at the entry or at the close, or a loss of -1.2 R and worse. A trade that did
  both counts once; a trade never ticked counts neither way, and the tile says
  how many trades under a playbook were never ticked. The count is plain
  ink; only the R of those trades carries colour. The losses past the stop
  are listed in the Rules card with a caption saying what such a loss is:
  more lost than the risk written on the trade, by size, a moved stop or
  slippage, which the journal does not tell apart.
- **A report is drawn from the journal as it is now.** The page no longer
  reads its figures back from the file, so there is nothing to recalculate
  and the Recalculate button is gone. Building a report, and saving its
  conclusions, writes the figures with the text into
  `journal/reports/<period>.md`, the archive and the home of the
  conclusions, which a rebuild still never overwrites. A report page needs
  the file to exist, as before; *rebuild* on the Reports tab refreshes it.
- **The Reports tab is a shelf.** Instead of two select boxes and a list of
  period ids, every quarter and month since the first closed trade stands in
  one table, newest first, the months under their quarter, with the figures
  the journal holds for it now whether a report was built or not: trades and
  their colours, WR, Σ R, EV, money, and the daily cards written against the
  days traded. A period with trades and no report has a Build button in its
  row, blue on the one that is due; a period with one is a link to it, with
  the day the file was built and a dot once conclusions are written. The
  running month and quarter are marked, and only there the positions open
  now stand in blue beside the closed trades.

### Fixed

- **The filter of the front page was lost the moment a trade was opened.**
  A list filtered to one account, a trade opened from it, and the Journal tab
  brought back the whole journal. The selection now travels with the trade:
  the row carries it, the trade page has a **← Journal** button that names the
  filter, the Journal tab and the sign lead to the same list, and Edit,
  Close, Breakeven and Delete land back on it. A trade opened from an
  unfiltered list, from a plan or from a report carries nothing.
- **Reset on the Statistics tab threw you onto the Journal.** The form of the
  filters was written for the front page and carried its address wherever it
  was drawn, so Reset changed the tab as well as the filter. It now belongs to
  the page it stands on, and Show keeps the reading of the page it was pressed
  on: the axis of the curve and the grain of the picture no longer fall back
  to the default when a filter changes.
- **A management rule ticked as not held counts even when the entry checklist
  was never ticked.** A trade tied to its playbook later and ticked only at
  the close was left out of the rules figures, on the playbook page and in
  the reports, while the *held* column counted it as a break. Every place now
  reads the same way: a trade is ticked when either list was recorded, and a
  break is any rule marked as not met.
- **A stray file in `journal/reports` no longer takes the Reports tab down.**
  A note or a copy left in the folder is passed over, a header edited by hand
  into something the journal cannot read leaves the report readable, and an
  address that is not a period answers 404. The file writes a dash for the
  winrate of a period with no decided trade, as the page does.

## v1.5.1, 09.09.2026

The licence changes. Nothing else does.

### Changed

- **The licence is PolyForm Noncommercial 1.0.0 from this version on.** The
  journal stays open and readable: you can run it, change it for yourself and
  pass it on, for any purpose that is not commercial. What you cannot do is
  sell it, sell it under another name, or build it into a product that is
  sold. Every version up to 1.5.0 was released under MIT, and MIT is not
  withdrawn from them.

## v1.5.0, 05.09.2026

Playbooks: the rules of a way of trading as a record, a checklist before
every trade and at its close, and the price of every rule in R. The
server starts on Python 3.10 again.

### Added

- **A Playbooks tab.** A playbook is one way of trading written down as
  rules: what has to be true before a trade is opened. **+ Playbook** writes
  one: the header, the setups with their rules a line each, the filters, the
  limits and notes. The page shows the rules numbered, the limits and how far
  the current block has come. Until a trade is ticked against a version its
  rules are a draft and change freely; after that, rules revised under a new
  number keep the old ones under *Earlier versions*, and the form refuses
  rules rewritten under the same number. The tab is drawn amber while the journal has no
  playbook. The page lists the trades opened under the playbook
  and counts them against the block. `tools/attach_playbook.py` ties the
  trades a playbook was already being traded by to it: the ones of its
  styles from its *counts from* date.
- **A trade is opened under a playbook.** The form has a *playbook* field
  next to *plan*; picking one sets the style and opens the checklist: the
  setup, its rules and the filters, a box each with the few words of the
  rule and the whole rule behind a question mark. The trade opens with any
  boxes ticked, and the rules left unticked are recorded with it. Its page
  shows the rules with a tick or a cross, in the version it was ticked
  against. The page of a playbook ends with *Review*: a dated entry each
  time, with screenshots, where a block is taken apart.
- **The figures of a playbook.** Statistics opens with *By playbook*, a
  row per playbook with its setups beneath it and a *clean* column, the
  share of ticked trades that met every rule; the reports carry the same
  table. The page of a playbook shows the figures by setup and *What a rule
  costs*: the trades that broke each rule and what they brought, against
  the trades that kept every rule, over the ticked trades of the current
  version.
- **Management rules, ticked at the close.** A playbook has a third list
  of rules, how the position is held: the stop not moved, held to the
  target, closed by Friday. The form that closes a trade shows them under
  the outcome, and the rules left unticked are recorded apart from the ones
  of the entry. The page of a trade shows both lists; the tables get a
  *held* column next to *clean*, and *What a rule costs* holds the
  management rules too.
- **A why under every rule not met.** A box left empty, at the entry or at
  the close, opens a line for the reason: the fact, not the verdict. It
  stands under the cross on the page of the trade, and the page of the
  playbook folds out the reasons given for each rule, a line per trade.
- **The frame.** Above the checklist of a new trade the limits of the
  playbook stand against the journal: trades this week and month, the R of
  the week against the loss limit, positions open, the risk typed against
  its cap, red where the trade would go past a limit. Nothing is refused.
- **A block asks for its review.** When a playbook's trades make a full
  block with no review written for it, the Playbooks tab turns amber and
  the page says which block is complete. A dated entry in *Review* settles
  it.

- **The Trash card on the Accounts tab is folded.** It grows with every
  deleted record and is wanted rarely; the card shows the count and
  opens on a click.

### Fixed

- **The server did not start on Python 3.10 and 3.11.** Three f-strings
  held a backslash inside their expression part, which those versions
  refuse; 1.4.8 had the same three. The README promises 3.10, and the suite
  now runs on it.
- **The CSV export had six empty-headed columns** and its figures shifted
  under the wrong headings once a trade carried a playbook. The rows carry
  the playbook columns now, in line with the header.
- **A deleted playbook could not be put back where it came from:** the
  Trash card took it for a trade. It is restored to the playbooks.

## v1.4.8, 04.09.2026

A sign for the journal, an equity curve that says which side of its start it
is on, a trade duplicated on any number of accounts, and old trades brought in
from a table.

### Changed

- **The journal has a sign**: a sheet of plain text with one candle on it,
  in the header and on the browser tab. The name next to it is set in the
  same monospaced face as the figures, in lower case. The tab you are on is
  underlined in the accent instead of sitting in a grey box.
- **The streak tile is gone from the front page.** It stood alone on a
  second row of the summary, with a grey strip beside it, and it said what
  the first rows of the list already show. The Statistics tab keeps the
  streaks card as it was.
- **A place in the summary grid with no tile in it is plain surface**, not a
  grey block: the grid used to show its own background through the gaps.
- **The equity curve says which side of the start it is on.** A dashed line
  marks the balance the curve starts from, and the wash under the curve is
  green above that line and red below it. The scale is in round numbers
  (10 000, 10 500) instead of the edges of the data, the dates are Mondays or
  the first of the month instead of four arbitrary days, and the end of the
  line carries the balance and its distance from the start instead of the
  name that already stands above the picture.
- **Money that moved outside a trade is marked on the curve** with a hollow
  dot, and the dashed line steps with it, so a deposit is not read as a big
  win and a withdrawal does not paint the account red; the tip says what it
  was.
- **The curve can be read by trade.** A switch above the picture puts one
  step per closed trade instead of the calendar, so a quiet month no longer
  stretches the line and a busy day no longer squeezes it.
- **A trade is duplicated on as many accounts as you like.** The block on
  the new trade form used to offer one other account; it lists every live
  account now, each with a tick and a risk of its own, and the risk starts
  at that of your last trade on the account. The account the trade itself
  is on is not offered.
- **Old trades can be brought in from a table.** `tools/import_csv.py`
  reads the CSV that Notion or a spreadsheet exports, takes the names of the
  columns as options, checks every row before writing anything and writes
  the trades the way the interface would, with their screenshots when the
  table names the files. A second run skips what is already there. The
  summary prints counts and sums only, and a column can go into the
  conclusions of a trade. INSTALL.md gained the step where the person is
  asked whether there is a history to bring in, and the order of an import
  through a Notion connection, which brings the page texts and the pictures
  tied to the right trade.
- **The page says which version this is**, in small print beside the name
  in the header.

## v1.4.7, 03.09.2026

The trash reads the same on every disk, and two tests that failed on some
computers and not on others.

### Fixed

- **Two records deleted within one second stood in the trash in the order the
  disk gave them.** The stamp on a deleted record counts seconds, and two
  records with the same stamp were listed the way the file system happened to
  list the folder: one way on one computer, the other way on the next. Within
  one second the trash now lists by name. A record deleted, written again and
  deleted within the same second used to land on its earlier copy; it takes
  the stamp of the next second instead.
- **Two tests of the trash failed on some computers.** They took the first
  record of their kind in the trash and expected their own, which held only
  where the folder is listed newest first. On another file system the record
  of an earlier test came first, and `test_58` or `test_66` failed with a
  record that was not theirs. Reported from an installation where the tests
  failed three runs in a row. The tests look their record up by its id now.

## v1.4.6, 03.09.2026

The third column of the paper's trades assessment, filled in by the journal,
periods counted by the exit, and a round of fixes from a reading of the whole
code.

### Fixed

- **A trade with a risk off the 0.05 step could not be saved again.** The risk
  field accepted 0.05, 0.10 and so on, and a trade recorded at 0.81% was
  refused by the browser the moment its form was opened for any other change.
  The field takes any figure now and refuses only an empty one, with a word
  instead of a traceback.
- **A refused edit no longer renames the folder first.** The folder of a trade
  follows its day and its pair, and it was renamed before the record was
  checked: an entry moved past the exit was refused, but the folder had already
  moved, leaving a file that named one id inside a folder named by another. The
  check comes first now; nothing on the disk moves for a record that is not
  saved.
- **A trade closed within the minute it was opened counted its own result in
  the balance it was opened on.** Only possible with both hours recorded and
  equal, but the R of such a trade was wrong. A trade's own close is left out
  of its own balance now.
- **The tip over an equity curve said $ whatever the account's currency.** It
  names the currency of the account.
- **A day or a week that netted exactly zero opened its card with an empty
  P&L.** Zero is a figure too, and it is offered like any other.
- The form refuses a trade on an account the journal does not have, which the
  interface never sends but a hand-made request could.

### Changed

- **A period is the trades that closed in it.** A monthly or quarterly report
  and the current-period tile on the front page used to count the trades by
  their entry, while the cards, the equity curve and the balance change of the
  same report counted by the exit. In one report the result in money and the
  balance change disagreed by every trade that ran across the edge of the
  month. Both now count by the exit, the way a broker states a month; the
  Reports tab offers the months and quarters trades closed in, and the tile
  says how many closed. The list of trades still groups by entry, because a
  journal is read by the decisions in it, and a row of a report opens that
  list, so the two can differ by a trade that ran across the boundary.

### New

- **The risk of a new trade follows the account.** The field starts at the risk
  of your last trade on the account picked, and changes with the account until
  you type a figure yourself; the duplicate's risk follows its own account the
  same way. A prop account and your own are run at different sizes, and the
  form asked for the figure every time.
- **A result that disagrees with the money is pointed out.** A Win with a
  negative PnL, or a Lose with a positive one, is saved as written and marked
  on the trade page, right where the closing form lands: nearly always one of
  the two is a slip, and Edit puts it right. It is a word, not a refusal, since
  a win eaten by commission is a real thing.

- **The result column of the trades assessment.** The paper Daily Report Card
  grades a trade in three columns, trade, grade and result, and the journal had
  two. The third is there now, on the daily card and on the weekly one, and it
  fills itself in: pick a trade from the suggestions, or type its pair, and the
  result stands there as the journal knows it, `Win +1.20 R`, to be kept or
  overwritten. A card graded before this shows the results of the trades it
  named the next time it is opened, and keeps them when saved. Files written
  before still read; a line with two cells is a line with an empty result.
- **The daily card laid out as the paper is.** The best trade of the day stands
  beside the trades assessment, and the overview runs under both across the
  width, the order the paper has; on a narrow window the two columns become one.

## v1.4.5, 03.09.2026

The expectancy next to every winrate on the front page, and by that name in
the Statistics tab and in the reports.

### New

- **EV beside the winrate.** Every winrate on the journal page, in the overall
  tile, in the tile of each style, in the current period and in the total row
  of every week, month or quarter, now carries its EV to the right: what a
  trade brought on average, in R, Σ R over the closed trades. Unlike the
  winrate it counts the break-evens, because a trade closed at zero still paid
  its commission and swap and never comes back at exactly zero R. Hovering over
  it in a tile shows how the sum splits between wins, losses and break-evens.
  The line under the total R tile, which used to say average, says EV as well,
  since it is the same number.
- **EV in the Statistics tab and in the reports.** The column that stood there
  as "average R" is that same figure, and now carries the same name in every
  table: by style, by pair and by account on the Statistics tab, and by
  direction, entry timeframe and execution in a report too; the summary row of
  a report says so. A pair gets its row, and its EV, from its first closed
  trade, so there is nothing to add anywhere for a new one. A report built
  before this keeps the old heading until it is rebuilt.

## v1.4.4, 03.09.2026

A weekly report card next to the daily one, a table of trades graded on both,
screenshots that reach into a plan and its updates, and a word from the
journal after every form that saves something.

### Fixed

- **A trade suggested on one card no longer follows you to another.** The
  trade and grade fields of the assessment table share one name across five
  rows and both cards, and without a word against it a browser kept its own
  memory of what had been typed there and offered it back anywhere the field
  reappeared, a trade from last week turning up as a suggestion on today's
  card. The field now says not to remember, the way the pair field already did.

### New

- **The daily card carries a trades assessment too.** The same numbered table
  the weekly card has, on the daily one now: the trades of the day and the
  mark each one earned, the field suggesting the pairs closed that day. It is
  the same code and the same file section on both cards, so a search for a
  trade by name finds it whichever card it was graded on.
- **The weekly card.** The paper Weekly Report Card as it is, opened by the
  **+ WRC** button next to **+ DRC**: process grade, opportunity quality, the
  progress of the current focus from 1 to 5, the weekly process, what you
  learned, errors, the best trade of the week and the ones you missed, the key
  lesson, and the trades assessment where the week's trades get their marks on
  five numbered lines. The P&L and the number of trades are filled in from the
  week you traded and stay editable, the assessment field suggests the pairs
  you closed that week, and an empty line of it is not saved. A card belongs to
  the calendar week the journal already groups the trades by, is found by
  search along with everything else, and goes to the trash rather than away.
- **The Cards tab holds both.** The daily cards in the upper table, the weekly
  ones under them, and a click anywhere on a row opens that card for editing
  with its Delete button inside. Both kinds are one record kept in two rhythms,
  so both live in `journal/cards`: `2026-08-30.md` for a day, `2026-W36.md`
  for a week.
- **The buttons say which card they open.** **+ Card** in the header is now
  **+ DRC**, and **+ WRC** stands next to it.
- **The journal answers a form.** A trade opened or closed, a card saved, a
  plan written, an update added: the journal says so in the middle of the
  screen for about a second and takes the message away itself. Until now a form
  simply landed you on a page and left you to work out whether it had saved.
- **The name in the corner leads home.** Plainbook in the top left is a link to
  the journal.
- **Screenshots in the plan and in its updates.** The **plan** field has a drop
  zone under it, so the position you set up stands with the plan you wrote, and
  the update form on the plan page has one as well: paste before pressing Add
  and the picture stays under that dated line. Adding an update leaves every
  other picture of the plan where it was.

## v1.4.3, 02.09.2026

A journal that survives a broken file, a search across everything written, the
selection as a spreadsheet, and a limit for the day on a prop account.

### Fixed

- **One broken file no longer takes the whole journal down.** A date typed the
  wrong way round or a letter in a number used to leave every page blank, with
  the reason only in the server log. The record that does not read is now named
  at the top of every page with the file and the reason, and everything else
  loads and counts without it. `tools/check_journal.py` runs the same check
  from the terminal.
- **Winrate overall counts every trade.** It used to count only the styles
  still in the list, so a retired style quietly left the overall figure while
  the selection tile next to it still counted its trades.
- **A pair is one pair whatever the case.** `eurusd` typed into the form used
  to become a second pair next to `EURUSD` in the filters, the tables and the
  reports. The form now writes the pair in capitals.
- **The exit cannot be before the entry.** A close dated earlier than the entry
  was accepted and counted into the balances of trades opened in between.
- **The money of an account is shown in its currency.** The currency field of
  an account was stored and never shown; every sum wore a dollar sign. The sign
  now follows the account ($, €, £ and the like, the code for the rest), and a
  figure that spans accounts carries the currency they share, or none when
  they differ.
- **Deleting an account moves it to the trash**, like every other record. It
  used to be the one thing that was removed outright.
- **The equity curve of a period starts at the balance of that period.** With a
  month filter on, the line used to start at the day the account was opened and
  add up only the chosen trades, so the axis said nothing true. It now begins at
  the balance the account entered the month with; with a filter by style or by
  pair, only the chosen trades move the line from there.
- **The folder of a trade follows its day and its pair.** Editing the entry
  date or the pair used to leave the folder named after the old ones. The trade
  is moved under an id that says what the record says, and the number in the
  day is kept when only the pair changed.
- **A card is not moved onto another.** Changing the date of a card to a day
  that already has one used to overwrite that card without a word. The journal
  now refuses and says which card is in the way.
- **Open positions show the hour only when it is known.** An entry without an
  hour used to read `00:00` in the open positions block.
- **The loss buckets read from zero outwards**, `0…-0.5`, `-0.5…-1`, `-1…-1.2`,
  the way the wins do. The old `-1…-0.5` promised a -1R that in fact belonged
  to the stop bucket next to it.
- Two small things a person would not notice: a screenshot path sent back by a
  form is checked to stay inside the record's own folder, and the origin check
  compares the host and the port exactly instead of by prefix.

### New

- **Search.** A tab of its own: a word or a phrase is looked for in every idea,
  conclusion, note, plan, update, review and card, and every hit is a link to
  the record with the matching words shown around it.
- **The selection as CSV.** A button next to the filters on the front page
  writes the filtered list into a file for a spreadsheet, with every stored
  field and the computed ones: R, the balance at entry, the risk in money.
- **Streaks.** The front page has a tile with the run the selection is on now,
  and the Statistics tab a card with the longest runs of wins and of losses,
  counted in the order the trades closed. A break-even neither extends a run
  nor breaks it.
- **A daily loss limit on an account.** Set on the Accounts tab, it is the prop
  rule of how much a day may lose. The tile of the account on the front page
  then adds up what today has already cost and what the open trades still put
  at risk, turns amber at four fifths of the limit and red when it is reached.
- **The trash is on the Accounts tab.** What was deleted is listed there with a
  Restore button, so a mis-click is undone without a file manager. A record
  written again under the same id is never overwritten by the restored one.
- **A plan against the fact.** The page of a plan says how many of its trades
  went with the narrative and how many against it, with the R of each pile; a
  plan that said "no trade" counts every trade taken under it as against it.

## v1.4.2, 02.09.2026

- **The exit of a trade carries its hour.** A close only had a date, so a trade
  closed at noon was not in the balance of a trade opened at three the same
  afternoon: the balance at entry, the risk in money and R were all measured
  against yesterday's account. The closing form now asks for the moment, and the
  balance counts a close that already happened. An exit left at midnight is an
  exit whose hour is unknown and behaves as before, which is what every trade
  closed so far keeps doing.

## v1.4.1, 02.09.2026

- **The result of a trade is picked, not defaulted.** The menu in the closing
  form had no empty option, so the browser kept Win selected on its own and a
  trade closed without a glance at the field was recorded as a win whatever the
  PnL said. The menu now starts on "pick one" and the trade does not close until
  Win, Lose or BE is chosen.

- **The result, the PnL and the exit date are edited like any other field.** They
  sit in the Edit form of a closed trade, above the exit screenshots and the
  conclusions. Before, a result entered wrong stayed wrong: the only form that
  asked for it was the one that closed the trade.

## v1.4, 01.09.2026

The plan a trade came from, a trade written once for two accounts, three lists
that belong to you, and reports that say more than the numbers of the period.

### Trading plans

- **A plan is a record of its own.** The **Plans** tab and the **+ Plan** button
  in the header write what stood before the trade: the analysis by timeframe
  with its screenshots, what you will do and what you will not, the dates the
  plan covers and the narrative you expect. A plan that covers today is marked
  current.

- **A trade is tied to its plan** by a menu in the trade form, and the plan page
  then lists every trade that came out of it with its result, PnL and R, and
  sums them up. A plan in a document cannot say whether following it was worth
  anything; this one can.

- **Updates are added from the plan page** in one line, stamped with the date,
  so the plan stays as it was written and the week is written under it. The
  review is written later in the form, with screenshots of its own.

### Entering a trade

- **A trade can be opened on two accounts at once.** The new trade form has a
  **Duplicate on another account** block: pick the second account and the risk
  it takes there, and opening the trade writes two, with the same pair,
  direction, style, entry, idea and screenshots. The same position taken on the
  exchange and on a prop account used to mean filling the form twice and pasting
  every screenshot again.

### Your own words

- **The trading styles, the timeframes and the execution formats are your own
  lists.** They used to be written into the program: three styles, four
  timeframes, four formats, and a change meant editing the code. The Accounts
  tab now has a **The trade form** card where each list takes a new word and
  gives one back. A new word goes to the end of its list, so the timeframes stay
  in the order you trade them.

- **Removing a word only stops it being offered.** The trades that carry it keep
  it: it stays in the filters, the statistics and the reports, it is still drawn
  in the form of such a trade, and the list shows it below the others with the
  number of trades holding it and an **Add** button, so a style you retired can
  come back. That is how a legacy style is put aside without touching a record.
  The lists live in `journal/vocabulary.md`, next to the pairs.

- **A winrate tile per style.** The journal page used to have a tile for EMT and
  one for EMT prop, because those were written into the program. Now every style
  in your list gets one as soon as it has trades, and **winrate overall** counts
  the styles the list holds.

### Statistics

- **The losses are cut where a stop actually lands.** The ring used to end with
  "-1R and worse", which put the stop you designed and a position twice too big
  in the same slice. A trade taken to the stop comes back a little worse than
  -1R, because commission and swap are paid on top of it, so **-1…-1.2** is now
  one bucket: the stop as it was meant to be. Everything past -1.2R stands
  apart, and that slice is the answer to whether the risk was overrun. Exactly
  -1R counts as the stop, not as a loss that stopped short of it. The reports
  draw the same rings, so they are cut the same way.

### Reports

- **Building a report moved to the Reports tab.** The header button is gone; the
  form that builds one has always been on the tab, and the header is for what is
  written before the market rather than after it. Its place is taken by
  **+ Plan**.

- **The rings are in the report.** A monthly or quarterly report draws the R
  distribution, the same rings the Statistics tab has, counted on that period
  alone. They stand right under the summary, where the first figures of the
  period are, and before the tables.

- **The period before it, in a second column.** A winrate or a Σ R is seen
  moving rather than standing alone.

- **The deepest fall from a high**, in R: how far the period went below its own
  best point. A month can end in plus and still have been survived rather than
  traded.

- **Three more slices**: by direction, by entry timeframe and by execution
  format, which says which setups paid. A trade counts in every execution format
  it carries, so that table holds more trades than the period has.

- **The best and the worst trade** of the period by R, each a link to the trade
  itself.

- **The process**: how many daily cards were written for the days that had
  trades, and what grades they carry. A report is about the result; the cards
  are about how it was traded.

## v1.3, 01.09.2026

Money that moves outside trades, and charts that can be read.

### Money in and out

- **Deposits, withdrawals and fees are written down in a form**, on the Accounts
  tab, where before it meant writing a file by hand. The amount is typed as a
  plain positive number and the sign belongs to what you picked, so a payout
  cannot be entered as a plus by accident. Every record can be deleted, and goes
  to `.trash` like everything else.

- **Cashouts are counted.** The money taken off an account has a column of its
  own in the accounts table, and the front page tile names it. Without that
  figure a payout reads as a loss: the tile used to show the balance minus the
  start balance, which counts your own money leaving the account against you.
  The tile now shows what the account earned, and says separately what was added
  and what was cashed out. The line adds up: start + earned + added - cashed out
  is the balance.

- **A balance is corrected by typing the real one.** You put in the number the
  broker shows and the journal writes the difference down as a correction with
  your comment. The start balance and the trades are never touched, which is the
  rule this journal has always kept; up to now it just had no button.

- **Both forms are folded away** behind a line you click, and corrections keep a
  list of their own. A correction is a difference you found, not money you
  moved, and the two lists had no business being one.

### The charts

- **The R distribution is two rings**, losses on the left and wins on the right,
  each cut by the size of R, with the count, the share and the R of every bucket
  written out beside the ring. The buckets are coarse at the tails on purpose: a
  ring reads at a glance only up to about six slices, and the difference between
  +3R and +4R matters less than the one between a small win and a big one.
  Break-even trades are in neither ring and are counted above them. A slice and
  its line in the list light each other up when pointed at, and the rest dims:
  five steps of one colour are not meant to be told apart by eye. The histogram
  the rings replace is gone.

- **The equity line is drawn softly.** Straight segments between every close made
  the curve read as a saw, sharper than the data was. It is bent through the
  points now, with a wash underneath instead of a second line. The bend is
  monotone, the one kind that cannot overshoot a point, so no peak is invented.
  There is a test that holds it to that.

- **Closes of one day no longer stack on one point.** A journal records the date
  of a close, not the hour, so several trades closed on the same day stood on the
  same x and the line between them was a vertical wall no curve could be bent
  through. They are laid out across their day now, in the order they were closed.
  The balances and the day are untouched; only the hour, which was never
  recorded, is made up, and a day on the chart is a few pixels wide.

- **Archived accounts are off the statistics charts**, as they are off the front
  page: the account is done with, there is nothing left to watch on its curve.
  Their trades stay in every figure underneath, and picking one by hand in the
  filter still draws it.

### Reports

- **A row of a report opens the trades behind it.** A pair, an account or a style
  in the report tables is a link into the journal, filtered to that value over the
  months of the report. A figure you do not believe is now two clicks from the
  trades it was counted from. The tables also grew a proper head row, which is
  what stopped "account" from being read as the name of an account.

- **The conclusions field opens empty.** A freshly built report used to put
  "(empty, write it in the browser)" into the file, and the form loaded it as text
  you had to delete before writing your own. The section is left empty now, the
  field carries a placeholder instead, and a report built earlier with that line
  inside opens empty as well.

### Entering a trade

- **The pair field has a list of its own**, with the same flags the rest of the
  journal draws. The list the browser drew could not carry them, and it would not
  close on a second click on the field. This one filters as you type, walks on
  the arrow keys, and closes when the field is clicked again. A pair that is not
  in the list is still just typed in.

## v1.2.1, 01.09.2026

- **A trade opens from anywhere on its row.** In the list of trades and in the
  open positions block the whole row is now a link to the trade: its fields, the
  idea written before the entry with its screenshots, the exit moment and the
  conclusions. Before, only the date carried the link, which did not look like
  one, so the page that holds the reasoning was hard to reach.

## v1.2, 31.08.2026

- **Trading pairs carry their flags.** EURUSD is now drawn the way a terminal
  draws it: two round flags, the base currency behind the quote one. They are in
  the journal table, among the open positions, on the trade page, in the
  statistics by pair, in the built reports and in the pair list on the Accounts
  tab. Metals and coins, which have no country, get a lettered face instead (Au,
  Ag, ₿); an index gets the flag of its market; a symbol the journal does not
  know still gets a coin, with its first letters on a colour of its own. The
  flags are drawn in the code rather than downloaded, so the journal stays
  offline.

- **No long dashes anywhere.** Every text in the project now uses a comma, a
  colon or a full stop where a long dash used to stand, and an empty value on a
  page is a plain hyphen. `tools/check_public.py` fires on the character, so the
  rule holds for whatever is written next.

- **An invented journal for screenshots**, `tools/demo_journal.py`: made-up
  accounts, trades and a card, filled into a scratch folder so the pictures in
  README.md can be retaken from the real interface without anyone's records
  going near a screenshot. The three in `docs/` were retaken with it.

## v1.1, 30.08.2026

**The project is named Plainbook.** Plain text, plainly kept: the name says what
the storage is, and the storage is the reason the journal is private, fast and
workable by an agent. The package is `plainbook`, the server runs as
`python3 -m plainbook.server`, and the environment variables are
`PLAINBOOK_PORT` and `PLAINBOOK_ROOT`.

- **A guide for agents**, `AGENTS.md`: the map of the code, the invariants that
  must not be broken and why, recipes for the usual tasks, how to verify a
  change, and the traps that have already bitten this project. `CLAUDE.md`
  points at it.
- **`tools/check_public.py`** refuses to let records, private paths or foreign
  ids into the repository. It runs as a pre-push hook and in CI.

Everything is in English now: the interface, the code, the comments and the
files themselves. The journal used to keep its records under header keys and
folder names in the author's own language; they read `trades/`, `account:` and
`## Idea` now. Two languages in one project were one too many.

- **Records and program live apart.** `PLAINBOOK_ROOT` points the journal at a data
  folder of its own, so the code can go into a public repository while the
  records stay private in a repository that is never pushed anywhere.
- **A one-off migration** converted the journal that was written in the old
  format: folder and file names, header keys, the closed vocabularies (style,
  adjustment kind) and section headings. Everything written by hand (idea
  texts, conclusions, notes, card sections) was left untouched. The script was
  run on a copy first and every computed figure compared before and after; it
  lives with the records it converted, not here.
- Style values are now the words the interface shows: `swing`, `EMT`,
  `EMT prop`, `intraday`. The display-name mapping went away with them.

## v1.0, 30.08.2026

The first whole version. The journal closes the daily round: write the trade
down at entry → close it with a result and conclusions → review the day on a
card → look at the statistics → build a report for the month or the quarter.

### Added

- **The daily card.** The **+ Card** button in the header opens today's card,
  the **Cards** tab lists the earlier ones. The fields and their order follow
  the paper Daily Report Card: date, process grade, P&L, opportunity quality,
  then focus, process, what went well, errors, best trade, overview. The P&L is
  filled in from the trades closed that day, but the field is editable.
- **The list is grouped by trading weeks.** The total row of a week holds the
  number of trades, WR, Σ PnL and Σ R; a plus in green, a minus in red. The
  **Weeks / Months / Quarters** switch changes the grouping without dropping the
  filters. The first tile above shows the total of the current period.
- **Filters behind a funnel button** in the head of the list: the list matters on
  the front page, not the form. The button is lit and carries the number of
  filters that are on, because with the form out of sight it would otherwise be a
  mystery why there are so few trades. It closes on a click away or on Escape,
  and the popover is as wide as the list, so it fits at any window width.
- **Removing screenshots.** A cross on every thumbnail in a form, on one just
  pasted and on one saved long ago.
- **Deleting trades and cards.** The `Delete` button; the trade folder (or the
  card file) moves to `.trash` rather than being shredded, because a mis-click should
  not cost a record.
- **A strict dark theme.** A near-black ground, one blue accent, muted green and
  red for money only, figures in a monospace with tabular digits, a sticky page
  header and table head. The browser's own date picker and drop-downs are dark
  as well.
- **Winrate counts without break-evens**: wins against wins and losses. A trade
  closed at zero was neither won nor lost, and diluting the hit rate with it is
  dishonest. What break-evens cost is visible in the sum and the average R,
  where they count like everything else. Under the winrate stand three numbers:
  wins in green, losses in red, break-evens in yellow.

### Fixed

- **A pasted screenshot went nowhere**: the paste handler read the form token at
  the top of the script, while the token was set by a script further down the
  page. The request carried `token=undefined`, the server answered 400 and the
  browser said "Screenshot was not saved". The token is now read when the
  request is sent.
- **Editing a closed trade wiped its exit screenshots.** The form did not show
  them, and saving rewrote the shots folder from the form, that is, from
  nothing. Editing a closed trade now shows the exit and the conclusions too.
- **Saving a card with an empty P&L crashed the server.** An empty key in the
  header (`pnl $:` with no value) parses into an empty LIST rather than an empty
  string: reading it died on `float('[]')` and the browser showed
  `ERR_EMPTY_RESPONSE`. Empty values are no longer written into a header, and
  reading tolerates them in files already saved. The same guard covers empty
  trade fields, which would have shown up as "[]".
- **The bar button opened a folder instead of the journal.** The toggle looked
  the window up by the title `^Plainbook` as well, and that is the title of
  a file manager window opened on the project folder and of a terminal sitting
  in that directory. The window is now found by the web app's class only.
- **The journal folders are created when the server starts**, not when the first
  record is written. Otherwise a section only appeared on first use and you
  could not see where your records would land.
- **The weekly total broke onto two lines** and stayed grey: the numeric columns
  had no wrapping guard, and the colour class on a cell lost to the group row rule.
- **Abandoned drafts piled up forever**: screenshots pasted into a form that was
  never submitted were never cleaned. Folders older than a day are swept when a
  new form is handed out.
- A size limit on a pasted image (32 MB), a check on the trade id in the `/shot`
  URL, unused imports removed.

### The base (29.08)

- A trade is a folder with `trade.md` and `shots/` beside it; all of it markdown
  with a header readable by eye, no database.
- Two steps: opening a position → closing it with a result, PnL and conclusions.
- Balances are computed: start + Σ PnL of closed trades + Σ adjustments.
  R = PnL / (risk% × the account balance **at the moment of entry**), not
  against a fixed number that made 1% look like the same money forever.
- Screenshots pasted into the form with Ctrl+V.
- Statistics: an equity curve per account, the R distribution, slices by style,
  pair and account.
- Monthly and quarterly reports: the figures are recomputed on a button, the
  owner's conclusions are never overwritten.
- Managing accounts and pairs, archived accounts.
- Desktop: a user systemd unit, a window toggle on a hotkey, a button in the top
  bar carrying the number of open positions.
