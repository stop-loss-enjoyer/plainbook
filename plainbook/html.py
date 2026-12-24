#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Page rendering. Everything is offline: no external file, styles and scripts inline.

A strict dark theme: a near-black ground, one blue accent, muted green and red
for money only. The series colours on the charts come from a palette that has
been checked for colour blindness on a dark surface.
"""
import html as _html
import json
import math
from urllib.parse import quote as _quote
from datetime import datetime, timedelta, time

from . import __version__, flags

# --- palette ---------------------------------------------------------------
GROUND = "#0a0a0b"         # page background
SURFACE = "#121214"        # cards and tables
RAISED = "#191a1d"         # table head, group rows
INK = "#ececee"
INK2 = "#a3a3a9"
DIM = "#7a7a82"
GRID = "#1e1f22"
AXIS = "#2b2c30"
EDGE = "rgba(255,255,255,0.07)"
ACCENT = "#6f9dff"
SERIES = ["#3987e5", "#d95926", "#199e70", "#c98500"]
GOOD = "#48ac7a"
BAD = "#d05c55"
WARN = "#d9a441"
# the example an empty field shows: darker than any label, so a fresh form
# does not look filled in already, and still above 3:1 on the field
HINT = "#626369"
# The buckets of the R distribution. One hue per side with steps that get
# brighter as R grows, so the order of the buckets is visible in the colour
# itself and not only in the legend. Checked against the card surface: every
# step clears 3:1 contrast and stays colourful enough not to read as grey.
LOSS_STEPS = ["#9c4741", "#c56158", "#ef8b81", "#ffb7aa"]
WIN_STEPS = ["#2a7d55", "#37996a", "#4ab882", "#66d29c", "#93e6bd"]

MONO = ('ui-monospace,"JetBrains Mono","CaskaydiaMono Nerd Font",'
        'SFMono-Regular,Menlo,Consolas,monospace')


def mark(size=20, ink=INK, accent=ACCENT):
    """The sign of the journal: three lines of plain text and one candle
    standing where the cursor would be.

    The lines are the record, the candle is what the record is about. The
    body runs from the first line to the last, so the two read as one block.
    Drawn in two colours of the palette and nothing else, so it sits in the
    header without asking for attention."""
    return (f'<svg class="mark" viewBox="0 0 20 20" width="{size}" height="{size}" '
            f'fill="none" stroke-width="1.6" stroke-linejoin="round" '
            f'stroke-linecap="round" aria-hidden="true">'
            f'<path d="M3 5h7M3 10h7M3 15h4" stroke="{ink}"/>'
            f'<path d="M14.6 2.3v2.5M14.6 15.2v2.5" stroke="{accent}" stroke-width="1.3"/>'
            f'<rect x="12.6" y="4.8" width="4" height="10.4" rx=".8" fill="{accent}"/>'
            f'</svg>')


# the tab icon is the same sign on the page ground, inlined as a data URL:
# a favicon fetched from a file would be the one request the page makes
FAVICON = "data:image/svg+xml," + _quote(
    mark(32).replace('class="mark" ', "").replace("<svg ", f'<svg style="background:{GROUND}" ', 1))

CSS = f"""
*{{box-sizing:border-box}}
/* the date picker and the select drop-downs are drawn by the browser itself:
   only color-scheme makes them dark, no stylesheet can reach them */
:root{{color-scheme:dark}}
html{{-webkit-text-size-adjust:100%}}
body{{margin:0;background:{GROUND};color:{INK};
 font:13px/1.5 system-ui,-apple-system,"Segoe UI",sans-serif;
 -webkit-font-smoothing:antialiased}}
a{{color:{ACCENT};text-decoration:none}}
a:hover{{color:#9ab9ff}}
.wrap{{max-width:1460px;margin:0 auto;padding:0 20px 56px}}
/* the header is sticky and 49px tall when it stays on one line (the script
   writes its real height into --head when the tabs wrap), so an address ending
   in an anchor would otherwise land with the heading it names hidden underneath */
html{{scroll-padding-top:calc(var(--head,49px) + 8px)}}

/* header: the sign, the name, the tabs; 49px tall on one line, and the table
   heads below follow its real height through --head */
header{{display:flex;align-items:stretch;gap:18px;flex-wrap:wrap;
 position:sticky;top:0;z-index:8;background:{GROUND};
 border-bottom:1px solid {EDGE};min-height:49px;margin-bottom:18px}}
header .logo{{display:inline-flex;align-items:center;gap:10px;color:{INK};
 font:600 18px/1 {MONO};letter-spacing:-.02em;padding-right:4px}}
header .logo .mark{{display:block}}
/* the version, beside the name and in the way of nobody: a person asking
   for help can say which one they have the moment the page opens */
header .logo .ver{{font:500 10px/1 {MONO};color:{DIM};letter-spacing:0;
 margin-top:5px}}
header .logo:hover{{color:{INK}}}
header .logo:hover .mark path,header .logo:hover .mark rect{{stroke:{ACCENT}}}
header .logo:hover .mark rect{{fill:{ACCENT}}}
header .logo:hover .mark path[stroke="{ACCENT}"]{{stroke:{ACCENT}}}
header .brand{{display:inline-flex;align-items:center;gap:8px}}
header .brand .ver{{font:500 10px/1 {MONO};color:{DIM};margin-top:5px}}
/* the switch of Lite is the second word of the name: a ghost of "lite"
   asking to be tried, lit in the accent when on; the small switch after it
   says the word can be pressed */
.lite-switch{{display:inline-flex;margin:0}}
.lite-switch button{{display:inline-flex;align-items:center;gap:8px;cursor:pointer;
 padding:2px 0;border:0;background:transparent;color:#3a3b40;
 font:600 18px/1 {MONO};letter-spacing:-.02em;transition:color .12s}}
.lite-switch .track{{position:relative;box-sizing:border-box;width:22px;height:12px;
 border-radius:6px;border:1.5px solid currentColor}}
.lite-switch .knob{{position:absolute;top:1.5px;left:1.5px;width:6px;height:6px;
 border-radius:50%;background:currentColor;transition:transform .18s ease-out}}
.lite-switch button:hover{{color:{DIM}}}
.lite-switch button:focus-visible{{outline:2px solid {ACCENT};outline-offset:3px;
 border-radius:4px}}
.lite-switch .on,.lite-switch .on:hover{{color:{ACCENT}}}
.lite-switch .on .knob{{transform:translateX(10px)}}
/* the click moves the knob first, then the form goes */
.lite-switch .going .knob{{transform:translateX(10px)}}
.lite-switch .on.going .knob{{transform:none}}
header nav{{display:flex;gap:2px;align-items:stretch}}
header nav a{{display:inline-flex;align-items:center;color:{DIM};padding:0 10px;
 font-size:12px;letter-spacing:.02em;border-bottom:2px solid transparent;
 margin-bottom:-1px}}
header nav a:hover{{color:{INK2}}}
header nav a.current{{color:{INK};border-bottom-color:{ACCENT}}}
/* A tab that asks for the owner: amber, the colour the journal already
   uses for a warning tile. It is on while there is no playbook and while a
   block waits for its review, and off the rest of the time, so that when it
   is on it is seen. A colour that is always on is not seen after a week. */
header nav a.attention{{color:{WARN}}}
header nav a.attention::after{{content:"";display:inline-block;width:5px;height:5px;
 border-radius:50%;background:{WARN};margin-left:6px;vertical-align:1px}}
header nav a.attention.current{{color:{INK};border-bottom-color:{WARN}}}
header .right{{margin-left:auto;display:flex;gap:7px;align-items:center}}

/* buttons */
.btn{{display:inline-block;background:transparent;border:1px solid {AXIS};
 color:{INK2};padding:5px 11px;border-radius:4px;cursor:pointer;
 font:12px/1.4 system-ui,sans-serif;letter-spacing:.01em;white-space:nowrap}}
.btn:hover{{border-color:{DIM};color:{INK};text-decoration:none}}
.btn.primary{{background:{ACCENT};border-color:{ACCENT};color:#07080c;
 font-weight:600}}
.btn.primary:hover{{background:#8ab0ff;border-color:#8ab0ff;color:#07080c}}
.btn.danger{{border-color:rgba(208,92,85,.45);color:{BAD}}}
.btn.danger:hover{{border-color:{BAD};color:#fff;background:rgba(208,92,85,.16)}}

input[type=file]{{color:{DIM};font:12px/1.4 system-ui,sans-serif;max-width:100%}}
input[type=file]::file-selector-button{{background:transparent;border:1px solid {AXIS};
 color:{INK2};padding:5px 11px;border-radius:4px;cursor:pointer;font:inherit;margin-right:10px}}
input[type=file]::file-selector-button:hover{{border-color:{DIM};color:{INK}}}

/* the catalogue of instruments on Accounts */
fieldset.catalogue{{border:0;margin:0 0 12px;padding:0;min-width:0}}
fieldset.catalogue legend{{font-size:10px;color:{DIM};font-weight:600;padding:0;
 margin-bottom:6px;text-transform:uppercase;letter-spacing:.09em}}
.catalogue .tick{{display:inline-flex;align-items:center;gap:6px;width:148px;
 padding:3px 0;cursor:pointer;font-size:12px;color:{INK2}}}
.catalogue .tick.had{{color:{DIM};cursor:default}}

/* filters behind a funnel button */
.filters-box{{display:inline-block}}
.filters-box > summary{{list-style:none;display:inline-flex;align-items:center;gap:6px}}
.filters-box > summary::-webkit-details-marker{{display:none}}
.filters-box > summary::marker{{content:""}}
.btn.icon{{padding:7px 9px;line-height:0}}
.btn.active,.filters-box[open] > summary{{border-color:{ACCENT};color:{INK}}}
.badge{{font:600 10px/1 {MONO};color:#07080c;background:{ACCENT};
 border-radius:7px;padding:2px 5px}}
/* The popover hangs off the card head, not off the button: measured from the
   button it ran to the right and slid past the left edge of a narrow window.
   From the head it is exactly as wide as the list and always fits. */
.popover{{position:absolute;left:0;right:0;top:calc(100% + 2px);z-index:6;
 background:{RAISED};border:1px solid {AXIS};border-radius:5px;padding:13px 15px;
 box-shadow:0 10px 28px rgba(0,0,0,.5)}}

/* period switch: segments inside one frame */
.switch{{display:inline-flex;border:1px solid {AXIS};border-radius:4px;
 overflow:hidden}}
.switch a{{padding:4px 12px;font-size:12px;color:{DIM};
 border-right:1px solid {AXIS};letter-spacing:.02em}}
.switch a:last-child{{border-right:none}}
.switch a:hover{{color:{INK};background:rgba(255,255,255,.028)}}
.switch a.current{{color:{INK};background:{RAISED};font-weight:600}}

/* tiles. Three surfaces, no shadow: the page, the frame of the strip, and
   each tile a step lighter inside it, with a lit top edge a pixel thick.
   The steps are what tells one figure from the next, where a line between
   them used to; a place in the grid with no tile is the frame showing */
.tiles{{display:grid;grid-template-columns:repeat(auto-fit,minmax(184px,1fr));
 gap:6px;padding:6px;background:{SURFACE};border:1px solid {EDGE};
 border-top-color:rgba(255,255,255,.10);border-radius:5px;margin-bottom:16px}}
/* accounts are not stretched across the screen: there are two of them, and a
   full-width strip would read as an empty table */
.tiles.narrow{{display:flex;flex-wrap:wrap;width:fit-content;max-width:100%}}
.tiles.narrow .tile{{min-width:236px;flex:0 0 auto}}
.tile{{background:{RAISED};padding:12px 15px 13px;border-radius:4px;
 border:1px solid rgba(255,255,255,.035);border-top-color:rgba(255,255,255,.10)}}
.tile .name{{color:{DIM};font-size:10px;text-transform:uppercase;
 letter-spacing:.09em}}
/* the name of an account leads to its statistics: it keeps the quiet look of
   a caption and lights up under the pointer, so the tile stays a tile */
.tile .name a{{color:inherit}}
.tile .name a:hover{{color:{INK};text-decoration:underline;text-underline-offset:3px}}
.tile .value{{font:600 22px/1.15 {MONO};margin-top:5px;
 font-variant-numeric:tabular-nums;letter-spacing:-.01em}}
.tile .sub{{color:{INK2};font-size:11px;margin-top:4px}}
/* a figure and its R move to the next line together, never parted */
.tile .sub .rest{{white-space:nowrap}}
/* the EV shares the line with the winrate, a size down, and says by colour
   which side of zero it is on; if the tile is narrow it drops to its own line,
   flush left */
.tile .value .ev{{font-size:13px;white-space:nowrap}}
.tile .value:has(.ev){{display:flex;flex-wrap:wrap;align-items:baseline;column-gap:10px}}
/* a tile that asks for attention: the daily limit of a prop account is close */
.tile.warn{{box-shadow:inset 3px 0 0 {WARN}}}
.tile.warn .value{{color:{WARN}}}
.tile.over{{box-shadow:inset 3px 0 0 {BAD}}}
.tile.over .value{{color:{BAD}}}

/* records that could not be read: said once, at the top of every page */
.notice{{background:rgba(217,164,65,.08);border:1px solid rgba(217,164,65,.4);
 border-radius:5px;padding:10px 14px;margin-bottom:16px;font-size:12px}}
.notice b{{color:{WARN}}}
.notice ul{{margin:6px 0 0;padding-left:18px}}
.notice code{{font-family:{MONO};font-size:11px;color:{INK2}}}

/* cards */
.card{{background:{SURFACE};border:1px solid {EDGE};border-radius:5px;
 padding:14px 16px;margin-bottom:16px}}
h2{{font-size:10px;margin:0 0 12px;color:{DIM};font-weight:600;
 text-transform:uppercase;letter-spacing:.11em}}
h3{{font-size:10px;margin:16px 0 6px;color:{DIM};font-weight:600;
 text-transform:uppercase;letter-spacing:.09em}}
.card > h3:first-child,.card.twin > div > h3:first-child{{margin-top:0}}
.card-head{{display:flex;align-items:center;gap:14px;flex-wrap:wrap;
 margin-bottom:12px;position:relative}}
.card-head h2{{margin:0}}
.card-head .right{{margin-left:auto;display:flex;gap:7px;align-items:center;flex-wrap:wrap}}

/* tables */
table{{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}}
th{{text-align:left;color:{DIM};font-weight:500;font-size:10px;
 text-transform:uppercase;letter-spacing:.09em;padding:7px 10px;
 background:{SURFACE};border-bottom:1px solid {AXIS};
 position:sticky;top:var(--head,49px);z-index:2}}
td{{padding:6px 10px;border-bottom:1px solid {GRID}}}
/* there are many links in the table, so they are painted as text and the accent
   is kept for hovering */
td a{{color:{INK}}}
td a:hover{{color:{ACCENT}}}
tbody tr:hover td{{background:rgba(255,255,255,.028)}}
/* a row of the journal is one big link: the cell keeps the colour it was given
   and hands its padding to the link, so the whole row answers a click */
td.cell{{padding:0}}
td.cell>a{{display:block;padding:6px 10px;color:inherit}}
td.cell>a:hover{{color:inherit}}
td.num,th.num{{text-align:right;white-space:nowrap}}
td.num{{font-family:{MONO};font-size:12px}}
tr.group td{{background:{RAISED};color:{INK2};
 border-top:1px solid {AXIS};border-bottom:1px solid {AXIS};
 padding:7px 10px;font-size:11px;white-space:nowrap}}
tr.group:hover td{{background:{RAISED}}}
/* colour of the weekly total: the class alone loses to the group row rule */
tr.group td.win{{color:{GOOD}}}
tr.group td.lose{{color:{BAD}}}
tr.group .label{{color:{INK};font-weight:600;letter-spacing:.04em}}
tr.group .dates{{color:{DIM};margin-left:8px}}
.win{{color:{GOOD}}} .lose{{color:{BAD}}}
/* figures that say what they are by colour alone and take no labels: the
   winrate tile, and the trades of a report card. Blue is a position that was
   still in the market when the period ended */
.be{{color:{WARN}}} .live{{color:{ACCENT}}}
.breakdown{{font-family:{MONO};font-size:12px}}
.muted{{color:{DIM}}}

/* forms */
form.filters{{display:flex;gap:9px;flex-wrap:wrap;align-items:flex-end}}
label{{display:block;color:{INK2};font-size:10px;margin-bottom:4px;
 text-transform:uppercase;letter-spacing:.09em}}
::placeholder{{color:{HINT};opacity:1}}
/* the words of the trade form on Accounts: a box to tick each, and the one
   button under the table that takes the ticked ones off */
table.words th.pick,table.words td.pick{{width:18px;padding-right:0}}
form.drop{{margin-top:8px}}
table.accounts + details.fold{{margin-top:12px}}
select,input[type=text],input[type=number],input[type=date],
input[type=week],input[type=datetime-local],input[type=time],textarea{{background:{GROUND};color:{INK};
 border:1px solid {AXIS};border-radius:4px;padding:6px 8px;
 font:13px system-ui,sans-serif}}
input[type=number],input[type=date],input[type=week],
input[type=datetime-local],input[type=time]{{font-family:{MONO};font-size:12px}}
/* one height for every field in a row, so a select, a date and a button
   beside them share a line (textarea keeps its own) */
select,input[type=text],input[type=number],input[type=date],input[type=week],
input[type=datetime-local],input[type=time]{{height:31px}}
form.filters .btn{{height:31px}}
select:hover,input:hover{{border-color:{DIM}}}
input[type=checkbox]{{accent-color:{ACCENT};vertical-align:-2px}}
/* the stop edge slider in the head of Past the stop: the figure beside it is
   the one every number of the card is cut at */
.edge{{display:inline-flex;align-items:center;gap:8px;font-size:12px;color:{INK2}}}
.edge input[type=range]{{accent-color:{ACCENT};width:120px;margin:0}}
.edge output{{font:600 12px/1 {MONO};color:{INK};min-width:44px}}
select:focus,input:focus,textarea:focus{{outline:none;border-color:{ACCENT};
 box-shadow:0 0 0 2px rgba(111,157,255,.18)}}
/* keyboard focus is drawn on what is pressed, not on text fields (they have
   the border above); inside a clipped frame the ring is drawn inward */
a:focus-visible,button:focus-visible,summary:focus-visible,.btn:focus-visible{{
 outline:2px solid {ACCENT};outline-offset:2px}}
.switch a:focus-visible,header nav a:focus-visible,td.cell>a:focus-visible{{outline-offset:-2px}}
.btn.primary:focus-visible{{outline-color:{INK}}}
input[type=checkbox]:focus,input[type=range]:focus{{box-shadow:none}}
input[type=checkbox]:focus-visible,input[type=range]:focus-visible{{
 outline:2px solid {ACCENT};outline-offset:2px}}
/* short colour changes on hover and focus, and the fade of an opened popover
   or fold; all of it is turned off under prefers-reduced-motion */
.btn,.switch a,header nav a,td a,.tile .name a,.fold>summary,.note-tile,select,input[type=text],
input[type=number],input[type=date],textarea{{
 transition:color .12s,border-color .12s,background-color .12s}}
.filters-box[open]>.popover,.fold[open]>summary~*{{animation:pop .12s ease-out}}
@keyframes pop{{from{{opacity:0;transform:translateY(-3px)}}}}
/* the edition switch on Accounts: one of the two knobs that slide (the header
   .lite-switch is the other). A named exception to the flat theme, short and
   off under reduced motion */
.edition-row{{display:flex;gap:14px;align-items:flex-start}}
.edition-row .text{{min-width:0}}
.toggle{{position:relative;flex:none;width:44px;height:24px;margin-top:2px}}
.toggle input{{position:absolute;inset:0;width:100%;height:100%;margin:0;opacity:0;
 cursor:pointer;z-index:1}}
.toggle .track{{position:absolute;inset:0;border-radius:12px;background:{RAISED};
 border:1px solid {AXIS};transition:background-color .18s,border-color .18s}}
.toggle .knob{{position:absolute;top:4px;left:4px;width:16px;height:16px;
 border-radius:50%;background:{DIM};
 transition:transform .18s ease-out,background-color .18s}}
.toggle input:checked~.track{{border-color:{ACCENT}}}
.toggle input:checked~.knob{{transform:translateX(20px);background:{ACCENT}}}
.toggle input:focus-visible~.track{{outline:2px solid {ACCENT};outline-offset:2px}}
textarea{{width:100%;min-height:78px;resize:vertical;line-height:1.55}}
.fields{{display:flex;gap:14px;flex-wrap:wrap}}
/* the paper puts the best trade beside the trades assessment: two columns, the
   text field stretching to the height of the table */
.twin{{display:grid;grid-template-columns:1fr 1fr;gap:22px}}
.twin>div{{display:flex;flex-direction:column;min-width:0}}
.twin textarea{{flex:1}}
@media (max-width:1000px){{.twin{{grid-template-columns:1fr}}}}
.field{{min-width:150px}}
/* a report card opened to be read: the figures of the form as text, and the
   text sections as typed, line breaks kept, nothing made of them */
.fields.read{{gap:6px 40px}}
.fields.read .fig{{font:600 17px/1.2 {MONO};margin-top:4px;
 font-variant-numeric:tabular-nums}}
.fields.read .caption{{margin:4px 0 0}}
.read-text{{white-space:pre-wrap;overflow-wrap:anywhere;font-size:13px;
 line-height:1.55;color:{INK2}}}
.actions{{display:flex;gap:8px;align-items:center;margin:16px 0 0}}
.actions .right{{margin-left:auto}}

/* what the journal answers after a form: in the middle, and gone by itself.
   Pure CSS, because a message that needs a script is a message that can fail */
.toast{{position:fixed;left:50%;top:50%;z-index:40;pointer-events:none;
 background:{RAISED};border:1px solid {AXIS};border-left:2px solid {ACCENT};
 border-radius:6px;padding:13px 22px;color:{INK};font-size:14px;
 letter-spacing:.02em;white-space:nowrap;
 box-shadow:0 18px 46px rgba(0,0,0,.66);
 animation:said 1.15s cubic-bezier(.2,.8,.2,1) forwards}}
@keyframes said{{
 0%{{opacity:0;transform:translate(-50%,calc(-50% + 8px)) scale(.94)}}
 14%{{opacity:1;transform:translate(-50%,-50%) scale(1)}}
 68%{{opacity:1;transform:translate(-50%,-50%) scale(1)}}
 100%{{opacity:0;transform:translate(-50%,calc(-50% - 12px)) scale(.98)}}}}
/* a message that flies is still a message: with motion turned off it simply
   stands and goes */
@media (prefers-reduced-motion: reduce){{
 .btn,.switch a,header nav a,td a,.tile .name a,.fold>summary,.note-tile,select,
 input[type=text],input[type=number],input[type=date],textarea{{transition:none}}
 .popover,.fold[open]>summary~*{{animation:none}}
 .toggle .track,.toggle .knob{{transition:none}}
 .lite-switch .knob,.lite-switch button{{transition:none}}
 .toast{{animation:said-plain 1.15s steps(1) forwards;
  transform:translate(-50%,-50%)}}
 @keyframes said-plain{{0%{{opacity:1}} 92%{{opacity:1}} 100%{{opacity:0}}}}}}

/* screenshot drop zones */
.dropzone{{border:1px dashed {AXIS};border-radius:5px;padding:10px;min-height:62px;
 color:{DIM};font-size:11px;margin-top:8px;
 display:flex;flex-wrap:wrap;gap:8px;align-items:flex-start}}
.dropzone:focus{{outline:none;border-color:{ACCENT};color:{INK2}}}
.dropzone .hint{{flex-basis:100%;order:9;letter-spacing:.02em}}
.shot{{position:relative;display:inline-block;line-height:0}}
.shot img{{max-width:186px;max-height:118px;border:1px solid {AXIS};
 border-radius:4px;display:block}}
.shot .remove{{position:absolute;top:4px;right:4px;width:19px;height:19px;
 border:none;border-radius:3px;background:rgba(10,10,11,.82);color:{INK2};
 font:14px/1 system-ui,sans-serif;cursor:pointer;padding:0;
 display:flex;align-items:center;justify-content:center}}
.shot .remove:hover{{background:{BAD};color:#fff}}
.dropzone:not([data-fixed]) .shot img{{cursor:grab}}
.shot.dragging{{opacity:.45}}
/* where a dragged thumbnail would land: a bar beside the one it goes next to,
   drawn outside the box so nothing in the zone shifts */
.shot.drop-before::before,.shot.drop-after::after{{content:"";position:absolute;
 top:0;bottom:0;width:2px;background:{ACCENT}}}
.shot.drop-before::before{{left:-5px}}
.shot.drop-after::after{{right:-5px}}
.dropzone .undo{{background:none;border:none;padding:0;font:inherit;
 letter-spacing:inherit;color:{ACCENT};text-decoration:underline;cursor:pointer}}

/* trade page: the fields on the left, the passport of the trade beside
   them, one under the other on a narrow screen */
.trade-head{{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:28px;
 align-items:start}}
@media (max-width:1000px){{.trade-head{{grid-template-columns:1fr}}}}
.passport h3{{margin:4px 0 2px}}
.passport h3 .muted{{text-transform:none;letter-spacing:0;margin-left:6px;font-weight:400}}
.passport svg{{display:block}}
.passport .caption{{margin:0 0 8px}}
/* trade page */
.shots img{{max-width:min(50%,480px);border:1px solid {EDGE};border-radius:5px;
 margin:8px 0;display:block;cursor:zoom-in}}
/* the pictures of a block (idea, exit, analysis) sit side by side, as many
   to a row as fit at a preview's width, two at least; a click opens the whole
   chart. A picture that stands in a text keeps its line to itself */
.shots.row{{display:flex;flex-wrap:wrap;align-items:flex-start;gap:0 8px}}
.shots.row img{{max-width:min(calc(50% - 4px),480px)}}
@media (max-width:700px){{.shots img,.shots.row img{{max-width:100%}}}}
/* a screenshot over the page: the ground dimmed, no shadow; the picture
   fits the window, and at its own size the box scrolls */
.viewer{{position:fixed;inset:0;z-index:20;background:rgba(10,10,11,.94);
 overflow:auto;display:flex;outline:none}}
.viewer img{{margin:auto;max-width:96vw;max-height:92vh;cursor:zoom-in;
 border:1px solid {EDGE};border-radius:4px}}
.viewer img.full{{max-width:none;max-height:none;cursor:zoom-out}}
.viewer-count{{position:fixed;left:50%;bottom:14px;transform:translateX(-50%);
 font:11px/1 {MONO};color:{INK2};background:{RAISED};border:1px solid {AXIS};
 border-radius:4px;padding:6px 9px;pointer-events:none}}
.dropzone.over{{border-color:{ACCENT};background:rgba(111,157,255,.06)}}
.dropzone .pick{{order:10;margin:6px 6px 0 0}}
.idea-block{{border-left:2px solid {AXIS};padding-left:12px;margin-bottom:16px}}
.idea-block:last-child{{margin-bottom:0}}
/* the takeaway of a note: the lead of its page, the same flat rule as a block
   but at reading size */
.idea-block{{scroll-margin-top:calc(var(--head,49px) + 12px)}}
.note-takeaway{{border-left:2px solid {AXIS};padding-left:12px;margin:0 0 18px;
 font-size:16px;line-height:1.5;color:{INK};max-width:760px}}
.note-contents{{margin:0 0 16px}}
/* the list of notes: tiles, each one link; the first screenshot is shown whole
   on a dark backing, never cropped, because a scheme is read in its corners */
.note-grid{{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(300px,100%),1fr));
 gap:14px;margin-bottom:16px;align-items:start}}
.note-tile{{display:flex;flex-direction:column;min-width:0;background:{SURFACE};
 border:1px solid {AXIS};border-radius:5px;overflow:hidden;color:{INK}}}
.note-tile:hover{{border-color:{DIM};color:{INK}}}
.note-tile:focus-visible{{outline-offset:-2px}}
.note-tile.outdated{{opacity:.55}}
.note-pic{{aspect-ratio:16/10;background:{GROUND};border-bottom:1px solid {AXIS}}}
.note-pic img{{display:block;width:100%;height:100%;object-fit:contain}}
.note-text{{padding:11px 14px 0}}
.note-title{{font-weight:600;font-size:14px;line-height:1.35;overflow:hidden;
 display:-webkit-box;-webkit-box-orient:vertical;-webkit-line-clamp:2;line-clamp:2}}
.note-lead{{margin-top:6px;font-size:13px;line-height:1.5;color:{INK2};overflow:hidden;
 display:-webkit-box;-webkit-box-orient:vertical;-webkit-line-clamp:3;line-clamp:3}}
.note-lead.muted{{color:{DIM}}}
.note-facts{{margin-top:auto;padding:12px 14px 11px;font-size:12px;color:{INK2}}}
.note-when{{display:flex;flex-wrap:wrap;align-items:center;gap:4px 12px}}
.note-examples{{margin-top:6px}}
.note-facts .pair{{gap:5px}}
.note-facts .chip{{vertical-align:0}}
.example{{display:flex;align-items:center;gap:10px;margin:4px 0}}
.is-open{{border-left:2px solid {WARN}}}
.is-void{{border-left:2px solid {BAD}}}
.is-void > h2{{color:{DIM}}}
.is-void .badge{{background:{BAD};color:#fff}}
/* the pill of a voided plan in the list of past plans, in the red of a button */
.state{{display:inline-block;font:600 11px/1 {MONO};border-radius:7px;
 padding:4px 8px;color:#fff}}
.state.voided{{background:{BAD}}}
.props{{max-width:660px}}

/* playbooks: the rules on paper, a line each with its number in the margin */
.pb-name{{font:600 20px/1.2 system-ui,sans-serif;color:{INK};margin:0}}
.chip{{display:inline-block;font:600 10px/1 {MONO};text-transform:uppercase;
 letter-spacing:.07em;padding:4px 6px;border-radius:3px;border:1px solid {AXIS};
 color:{INK2};vertical-align:2px}}
.chip.experiment{{color:{WARN};border-color:rgba(217,164,65,.45)}}
.chip.active{{color:{GOOD};border-color:rgba(72,172,122,.45)}}
.chip.retired{{color:{DIM}}}
.chip.breakeven{{color:{GOOD};border-color:rgba(72,172,122,.45)}}
.pb-meta{{color:{DIM};font-size:12px;margin:6px 0 0}}
.pb-meta b{{color:{INK2};font-weight:500}}
.pb-intro{{max-width:760px;color:{INK2};font-size:13px;line-height:1.55;margin:12px 0 0}}
.pb-intro p{{margin:0 0 8px}}
.setup{{margin-top:20px}}
.setup:first-child{{margin-top:0}}
.setup h3{{margin:0 0 4px}}
.setup .about{{max-width:760px;color:{INK2};font-size:13px;line-height:1.5;margin:0 0 4px}}
.rules{{list-style:none;margin:6px 0 0;padding:0;max-width:760px}}
.rules li{{display:flex;gap:12px;align-items:baseline;padding:8px 0;
 border-top:1px solid {GRID};font-size:13px;line-height:1.5}}
.rules li:first-child{{border-top:0}}
.rules .n{{flex:0 0 40px;font:600 11px/1.6 {MONO};color:{DIM};text-align:right;
 white-space:nowrap;display:inline-grid;grid-template-columns:9px 2ch;
 column-gap:7px;justify-content:end;align-items:baseline}}
.rules .n::before{{content:"";display:inline-block;width:9px;height:9px;
 border:1px solid {AXIS};border-radius:2px;vertical-align:-1px}}
.block-bar{{height:4px;background:{GRID};border-radius:2px;max-width:320px;margin-top:8px}}
.block-bar i{{display:block;height:100%;background:{ACCENT};border-radius:2px}}
.limits{{display:flex;flex-wrap:wrap;gap:10px 26px;margin:0}}
.limits div{{font-size:12px;color:{DIM}}}
.limits b{{font:600 13px/1 {MONO};color:{INK};margin-left:7px}}
.pb-text{{max-width:760px;font-size:13px;line-height:1.55;color:{INK2}}}
.pb-text p{{margin:0 0 8px}}
.pb-text ul{{margin:0 0 8px;padding-left:20px}}
.pb-text li{{margin:2px 0}}
.pb-text h3{{margin-top:12px}}
.setup-form{{border-left:2px solid {AXIS};padding-left:12px;margin-bottom:16px}}
.setup-form .fields{{margin-bottom:8px}}
textarea.lines{{font-family:{MONO};font-size:12px}}
.rules-edit{{max-width:860px}}
.rule-row{{display:flex;gap:10px;align-items:flex-start;padding:3px 0}}
.rule-row .n{{flex:0 0 26px;font:600 11px/1 {MONO};color:{DIM};text-align:right;
 padding-top:9px}}
.rule-row textarea{{flex:1;width:auto;min-height:0;height:auto;resize:none;
 overflow:hidden;line-height:1.45;padding:6px 9px}}
.rule-row textarea.short{{flex:0 0 300px;color:{INK};font-weight:500}}
.rules .detail{{display:block;color:{DIM};font-size:12px;line-height:1.45;margin-top:2px}}
.rule-row .x,table.assessment .x{{background:transparent;border:0;color:{DIM};cursor:pointer;
 font-size:17px;line-height:1;padding:6px 6px}}
.rule-row .x:hover,table.assessment .x:hover{{color:{BAD}}}
.btn.small{{padding:3px 9px;font-size:11px;margin-top:4px}}
/* the checklist in the trade form: a row per rule, the whole rule behind ? */
.checklist h3{{margin-top:0}}
.checklist .setups{{display:flex;gap:16px;flex-wrap:wrap;margin:0 0 10px}}
.checklist .radio{{display:inline-flex;align-items:center;gap:6px;margin:0;
 text-transform:none;letter-spacing:0;font-size:13px;color:{INK}}}
.checklist .filter-rules h3{{margin-top:14px}}
.check{{display:flex;align-items:baseline;gap:8px;padding:6px 0;
 border-top:1px solid {GRID};max-width:760px}}
.check:first-child,.setups + .setup-rules .check:first-child{{border-top:0}}
.check input[type=checkbox]{{flex:0 0 auto;margin:0;vertical-align:0}}
.check label{{display:inline;margin:0;text-transform:none;letter-spacing:0;
 font-size:13px;color:{INK};cursor:pointer}}
.check label .n{{font:600 11px/1 {MONO};color:{DIM};margin-right:8px}}
.check .why{{background:transparent;border:1px solid {AXIS};color:{DIM};
 border-radius:50%;width:18px;height:18px;line-height:1;font-size:11px;
 cursor:pointer;padding:0;flex:0 0 auto}}
.check .why:hover{{color:{INK};border-color:{DIM}}}
.check .detail{{flex-basis:100%;color:{DIM};font-size:12px;line-height:1.45;
 padding-left:26px}}
.check{{flex-wrap:wrap}}
.check .why-in{{flex-basis:100%;margin-left:26px;width:auto;font-size:12px;
 padding:4px 8px;border-color:rgba(217,164,65,.45)}}
.rules .reason{{display:block;color:{WARN};font-size:12px;line-height:1.45;margin-top:2px}}
.reasons{{font-size:12px;margin-top:8px}}
.reasons b{{font:600 11px/1 {MONO};color:{DIM};margin-right:6px}}
.reasons ul{{margin:4px 0 0;padding-left:26px;color:{INK2}}}
.reasons li{{margin:2px 0}}
.reasons li a{{font-family:{MONO};font-size:11px;margin-right:6px}}
.tally{{margin:10px 0 0}}
.frame{{display:flex;gap:6px 22px;flex-wrap:wrap;margin:0 0 12px;font-size:12px;color:{DIM}}}
.frame b{{font:600 12px/1 {MONO};color:{INK}}}
.frame .over,.frame .over b{{color:{BAD}}}
.pb-meta.over,.pb-meta.over b{{color:{WARN}}}
.over{{color:{BAD}}}
/* the same rules on the page of a trade, met or not */
.rules.ticked li.ok .n::before{{content:"✓";color:{GOOD};border-color:transparent;
 width:auto;height:auto;font-size:12px}}
.rules.ticked li.no .n::before{{content:"✗";color:{BAD};border-color:transparent;
 width:auto;height:auto;font-size:12px}}
.rules.ticked li.no > span:last-child{{color:{BAD}}}
tr.total td{{border-top:1px solid {AXIS};color:{INK};font-weight:500}}
tr.sub td:first-child{{padding-left:28px;color:{INK2}}}
tr.sub td{{color:{INK2}}}
/* a row under another is quieter, but a sum keeps the colour of its sign */
tr.sub td.win{{color:{GOOD}}}
tr.sub td.lose{{color:{BAD}}}
.limit-row{{display:flex;gap:8px;align-items:center;padding:3px 0}}
.limit-row input[name="limit_name"]{{width:240px}}
.limit-row .x{{background:transparent;border:0;color:{DIM};cursor:pointer;
 font-size:17px;line-height:1;padding:4px 6px}}
.limit-row .x:hover{{color:{BAD}}}
.versions{{list-style:none;margin:0;padding:0;font-size:12px}}
.versions li{{padding:4px 0}}
.props td:first-child{{width:190px;color:{DIM}}}
.caption{{color:{DIM};font-size:11px}}
mark{{background:rgba(111,157,255,.28);color:inherit;border-radius:2px}}
.caption a{{color:{INK2}}}

/* trading pairs: two round flags before the name, as a terminal draws them */
.sprite{{position:absolute;width:0;height:0;overflow:hidden}}
.pair{{display:inline-flex;align-items:center;gap:7px;white-space:nowrap}}
.pair .pi{{flex:none;display:block}}
td .pair{{vertical-align:middle}}

/* charts */
.legend{{display:flex;gap:16px;flex-wrap:wrap;margin:8px 0 0;font-size:11px;
 color:{INK2}}}
.legend i{{display:inline-block;width:8px;height:8px;border-radius:2px;
 margin-right:6px}}

/* a field with its own list of options: the flags cannot live in the list the
   browser draws */
.picker{{position:relative}}
.picker .options{{position:absolute;z-index:7;top:calc(100% + 3px);left:0;
 min-width:100%;max-height:280px;overflow-y:auto;background:{RAISED};
 border:1px solid {AXIS};border-radius:5px;padding:3px;
 box-shadow:0 10px 26px rgba(0,0,0,.5)}}
.picker .option{{display:block;width:100%;text-align:left;background:none;
 border:none;color:{INK};padding:5px 8px;border-radius:4px;cursor:pointer;
 font:13px/1.4 system-ui,sans-serif;white-space:nowrap}}
.picker .option:hover,.picker .option.at{{background:{SURFACE};color:{INK}}}
/* the rule above sets display, which outweighs the hidden attribute: without
   this the filter hid nothing and typing never narrowed the list */
.picker .option[hidden]{{display:none}}

/* a block that opens on a click: the forms are needed rarely, the page is
   read often */
.fold{{margin-bottom:12px}}
.fold:last-of-type{{margin-bottom:0}}
.fold>summary{{display:flex;align-items:center;gap:10px;cursor:pointer;
 list-style:none;border:1px solid {AXIS};border-radius:4px;padding:7px 12px;
 color:{INK2};font-size:12px;user-select:none}}
.fold>summary:hover{{border-color:{DIM};color:{INK}}}
.fold[open]>summary{{border-color:{DIM};color:{INK};margin-bottom:12px}}
.fold>summary::-webkit-details-marker{{display:none}}
.fold>summary::before{{content:"+";color:{DIM};font-size:14px;line-height:1}}
.fold[open]>summary::before{{content:"−"}}
.fold>summary .caption{{margin-left:auto}}

/* reports: the period at reading size, the strip of tiles under it, two
   pictures side by side, the tables after the story */
/* the head of a page that is not a card: what is being looked at on the left,
   what changes it on the right. Relative, because the filter popover hangs
   off it the way it hangs off the head of a card */
.page-head{{display:flex;align-items:flex-end;gap:14px;flex-wrap:wrap;
 margin:0 0 14px;position:relative}}
.page-head h2{{margin:0 0 4px}}
.page-head .pb-meta{{margin:0 0 2px}}
.page-head .right{{margin-left:auto;display:flex;gap:7px;align-items:center}}
/* the cut is written out in the title and every part of it drops itself:
   text, lit under the pointer, like the name of an account over a balance */
.page-head h1 a{{color:{INK}}}
.page-head h1 a:hover{{color:{ACCENT}}}
.page-head .pb-meta a{{color:{INK2}}}
.page-head .pb-meta a:hover{{color:{ACCENT}}}
.tile.lead .value{{font-size:28px;white-space:nowrap}}
.tile .value .ev{{font-weight:500}}
/* a trade named in a tile is a way in, drawn as quietly as the name of an
   account over a balance: text, lit under the pointer */
.tile .sub a{{color:{INK2}}}
.tile .sub a:hover{{color:{ACCENT}}}
.pictures{{display:grid;grid-template-columns:minmax(0,5fr) minmax(0,3fr);gap:16px;
 margin-bottom:16px}}
.pictures>.card{{margin-bottom:0;min-width:0}}
@media (max-width:1100px){{.pictures{{grid-template-columns:1fr}}}}
/* the curves of the accounts in one row, each drawn at the width of its
   cell; the count of columns is written on the element by the page, since
   it is the number of accounts and not a property of the theme */
.charts{{display:grid;gap:4px 16px}}
.charts>div{{min-width:0}}
.charts h3{{margin-top:0}}
.chart-narrow{{display:none}}
@media (max-width:1000px){{.chart-wide{{display:none}}.chart-narrow{{display:block}}}}
@media (max-width:900px){{.charts{{grid-template-columns:1fr !important}}}}
.twin>.card{{margin-bottom:16px}}
/* six figures in one row; on a narrower screen two rows of three, so the
   strip never leaves an empty corner and the names stay on one line. Two
   names for one strip: a test pins the report's, and "report" is not what
   the strip of the statistics is */
.tiles.report,.tiles.strip{{grid-template-columns:repeat(6,1fr)}}
@media (max-width:1250px){{.tiles.report,.tiles.strip{{
 grid-template-columns:repeat(3,1fr)}}}}
@media (max-width:700px){{.tiles.report,.tiles.strip{{
 grid-template-columns:repeat(2,1fr)}}}}
.twin .tiles.narrow .tile{{flex:1 0 236px}}
/* the playbook table is eight columns wide and does not fit half a page */
@media (max-width:1150px){{.twin.books{{grid-template-columns:1fr}}}}
.tape a rect:hover{{fill-opacity:1}}
.piles .pile{{flex:1 1 200px;min-width:0;padding:10px 12px}}
.piles .buckets{{flex:none;width:100%}}
/* the name of a bucket wraps rather than pushing its figures out of the box:
   the legend stands in half a column here and the window can be narrower */
.piles .buckets td:first-child{{white-space:normal}}
.grades{{margin:8px 0 0;display:flex;gap:6px;flex-wrap:wrap}}
.grades .chip b{{color:{INK};font-weight:600;margin-left:4px}}
ul.errors{{margin:6px 0 0;padding-left:0;list-style:none;max-width:760px}}
ul.errors li{{padding:6px 0;border-top:1px solid {GRID};font-size:13px;line-height:1.5;
 color:{INK2}}}
ul.errors li a{{display:block;color:inherit;text-decoration:none}}
ul.errors li .when{{font-family:{MONO};font-size:11px;color:{DIM};margin-right:8px}}
ul.errors li a:hover{{color:{INK}}}
ul.errors li a:hover .when{{color:{ACCENT}}}
.days a{{color:{INK2}}}
form.inline{{display:inline-block;margin:0}}
.row-actions{{display:inline-flex;gap:7px;align-items:center}}
table.shelf td.report{{white-space:nowrap}}
/* the cards tab: a calendar of a quarter, thirteen low rows of a week, a
   square a day with its card written on it and the weekly card at the end
   of the row; the whole text of a card is in its tip */
.cal-nav{{display:flex;align-items:center;gap:10px;margin-bottom:10px}}
.cal-nav .switch a,.cal-nav .switch .off{{padding:4px 14px;border-bottom:2px solid transparent}}
.cal-nav .switch .off{{font-size:12px;color:{HINT};border-right:1px solid {AXIS}}}
.cal-nav .switch .off:last-child{{border-right:none}}
.cal-nav .switch a.now{{border-bottom-color:{ACCENT}}}
.cal-nav .caption{{margin:0 0 0 auto;display:flex;align-items:center;gap:6px}}
.cal-how{{display:inline-flex;align-items:center;justify-content:center;width:16px;height:16px;
 border:1px solid {AXIS};border-radius:50%;font-size:10px;color:{DIM};cursor:help}}
/* the calendar takes the height of the window, whatever the window: the
   page is a column as tall as the screen, and the rows share what the
   header, a notice and the switches leave, so no window scrolls it */
body:has(.cal-card) .wrap{{height:100vh;height:100dvh;display:flex;flex-direction:column;
 padding-bottom:12px}}
body:has(.cal-card) header{{flex:none}}
.cal-card{{flex:1;min-height:0;display:flex;flex-direction:column;margin-bottom:0}}
.cal-card .cal-nav{{flex:none;flex-wrap:wrap}}
.cal-card>.scroll{{flex:1;min-height:0;overflow:hidden}}
.cal-card .calendar{{height:100%}}
.calendar{{display:grid;gap:4px}}
.cal-head{{font-size:10px;font-weight:500;text-transform:uppercase;letter-spacing:.07em;
 color:{DIM};padding:0 2px 1px}}
.cal-side{{font-size:10px;font-weight:600;text-transform:uppercase;letter-spacing:.07em;
 color:{INK2};padding-top:8px}}
.cal-day,.cal-week{{display:flex;flex-direction:column;gap:2px;min-height:0;min-width:0;
 overflow:hidden;padding:3px 8px;container-type:size;border:1px solid {GRID};border-radius:4px;color:{INK2}}}
a.cal-day:hover,a.cal-week:hover{{border-color:{DIM};color:{INK2}}}
.cal-day.written,.cal-week{{background:{RAISED};border-color:{AXIS}}}
.cal-day.other{{opacity:.45}}
.cal-day.missing,.cal-week.unwritten{{background:none;border:1px dashed {AXIS}}}
.cal-day.later,.cal-week.later{{opacity:.35}}
.cal-day.today{{border-color:{ACCENT}}}
.cal-top{{display:flex;align-items:baseline;gap:8px;white-space:nowrap}}
.cal-num{{font:600 12px/14px {MONO};color:{DIM}}}
.written .cal-num,.cal-week .cal-num{{color:{INK}}}
.cal-figs{{display:flex;gap:8px;font:12px/14px {MONO};overflow:hidden}}
.cal-grade{{margin-left:auto;font:600 13px/14px {MONO};color:{INK}}}
.cal-text{{font-size:12px;line-height:15px;color:{INK2};overflow:hidden;
 display:-webkit-box;-webkit-box-orient:vertical;-webkit-line-clamp:1;line-clamp:1}}
/* the overview takes as many whole lines as its square has room for, and
   none in a square too low for one: the tip has all of it */
@container (max-height:30px){{.cal-text{{display:none}}}}
@container (min-height:46px){{.cal-text{{-webkit-line-clamp:2;line-clamp:2}}}}
@container (min-height:61px){{.cal-text{{-webkit-line-clamp:3;line-clamp:3}}}}
@container (min-height:91px){{.cal-text{{-webkit-line-clamp:5;line-clamp:5}}}}
.missing .cal-text,.unwritten .cal-text{{color:{DIM}}}
/* a narrow week cell cannot hold its number, its figures and its grade on
   one line: the won and lost go under, and a cell too low for a second line
   leaves them to the tip, as a cell too low for the lesson leaves that */
@container (max-width:130px){{
 .cal-week .cal-figs{{display:contents}}
}}
@container (max-width:130px) and (min-height:30px){{
 .cal-week .cal-top{{flex-wrap:wrap;column-gap:4px;row-gap:0}}
 .cal-week .breakdown{{order:1;flex-basis:100%}}
}}
@container (max-width:130px) and (max-height:29.9px){{
 .cal-week .cal-top{{column-gap:4px}}
 .cal-week .breakdown{{display:none}}
}}
@container (max-width:130px) and (max-height:62px){{.cal-week:not(.unwritten) .cal-text{{display:none}}}}
table.shelf td.report .caption{{margin-right:8px}}
table.shelf .btn.small{{margin-top:0}}
table.shelf tr.quarter td:first-child{{font-weight:600}}
table.shelf tr.quarter td:first-child .muted{{font-weight:400}}
/* rebuilding a file that already stands is the rare action, so it is a word */
form.inline .quiet{{background:none;border:0;padding:0;color:{DIM};cursor:pointer;
 font:11px/1.4 system-ui,sans-serif}}
form.inline .quiet:hover{{color:{INK};text-decoration:underline;text-underline-offset:3px}}
.dot{{display:inline-block;width:6px;height:6px;border-radius:50%;background:{ACCENT};
 vertical-align:1px;margin-right:5px}}
.card.conclusions .pb-text{{color:{INK}}}

/* the days of a period side by side; one under the other on a narrow screen */
.days-row{{display:grid;gap:18px;align-items:end;justify-content:center}}
.days-row h3{{margin:0 0 4px;text-align:center}}
@media (max-width:1100px){{.days-row{{grid-template-columns:1fr !important}}}}
svg.weekdays{{display:block;margin:4px 0 14px}}
.rules-state .sub{{font-size:11px;color:{INK2}}}
.rules-state .sub.rule-warn{{color:{WARN}}}
.rules-state .sub.rule-over{{color:{BAD}}}
.hour-unknown,.field label.hour-unknown{{display:flex;align-items:center;gap:5px;margin-top:4px;
 cursor:pointer;text-transform:none;letter-spacing:0;font-size:11px}}
.hour-unknown input{{margin:0}}
label.opt{{display:inline-flex;align-items:center;gap:5px;margin:0 10px 4px 0;vertical-align:middle;
 text-transform:none;letter-spacing:0;cursor:pointer}}
.opt input{{margin:0}}
table.shelf td.path{{padding-top:2px;padding-bottom:2px}}
table.shelf .spark{{display:block}}
/* the R distribution: the dots on one line, the two legends under it */
.piles{{display:flex;flex-wrap:wrap;gap:14px}}
.pile{{flex:1 1 380px;min-width:300px;background:{GROUND};
 border:1px solid {EDGE};border-radius:8px;padding:14px 16px}}
.pile h3 .muted{{text-transform:none;letter-spacing:0;margin-left:6px;font-weight:400}}
.rline{{display:block;margin:6px 0 12px}}
.pile h3{{margin:0 0 10px;color:{DIM};font-size:10px;font-weight:500;
 text-transform:uppercase;letter-spacing:.09em}}
.buckets{{flex:1 1 190px;width:auto;font-size:12px}}
.buckets td{{border-bottom:none;padding:3px 0 3px 10px}}
.buckets td:first-child{{padding-left:0;white-space:nowrap;color:{INK2}}}
.buckets i{{display:inline-block;width:9px;height:9px;border-radius:2px;
 margin-right:7px;vertical-align:baseline}}
.buckets tr{{cursor:default}}
.tip{{position:fixed;pointer-events:none;background:{RAISED};
 border:1px solid {AXIS};border-radius:4px;padding:6px 9px;font-size:11px;
 color:{INK};display:none;z-index:9;white-space:pre;
 font-family:{MONO};font-variant-numeric:tabular-nums}}
/* narrow windows: a journal kept in half a screen. Nothing here reaches a
   window wider than 1150px; below it the cells close up, a figure and a pair
   of buttons stay whole, and below 900px a table too wide for its card
   scrolls inside its own frame (.scroll) instead of pushing the page
   sideways. A head cannot stick to the top inside a frame that scrolls, so
   there it stays put */
@media (max-width:1150px){{
 th{{padding:7px 7px}}
 td{{padding:6px 7px}}
 td.cell{{padding:0}}
 td.cell>a{{padding:6px 7px}}
 tr.group td{{padding:7px 7px;white-space:normal}}
 tr.group .label,tr.group .dates{{display:inline-block;white-space:nowrap}}
 .breakdown{{white-space:nowrap}}
 th.hide-narrow,td.hide-narrow{{display:none}}
 .row-actions{{flex-wrap:wrap;justify-content:flex-end}}
 .setup-form .field input{{max-width:100%}}
}}
@media (max-width:900px){{
 .setup-form .fields>.field+.field{{flex-basis:100% !important}}
 table.shelf .spark{{width:96px;height:auto}}
 table.shelf td.report{{white-space:normal}}
 .scroll{{overflow-x:auto}}
 .scroll th{{position:static}}
}}
@media (max-width:800px){{
 th{{padding:7px 5px}}
 td{{padding:6px 5px}}
 td.cell{{padding:0}}
 td.cell>a{{padding:6px 5px}}
 tr.group td{{padding:7px 5px}}
}}
@media (max-width:760px){{
 .wrap{{padding:0 12px 48px}}
 .card{{padding:14px 12px}}
 table.shelf .spark{{width:60px}}
}}
/* the accounts below 1000px: a block per account instead of nine columns.
   The figures in a row under their names, the kind and the state of its
   rules across the whole width, the buttons under them */
@media (max-width:1000px){{
 table.accounts,table.accounts tbody{{display:block}}
 table.accounts thead{{display:none}}
 table.accounts tr{{display:grid;grid-template-columns:minmax(0,1.5fr) repeat(4,minmax(0,1fr));
  gap:10px 14px;padding:12px 0;border-bottom:1px solid {GRID};align-items:start}}
 table.accounts td{{padding:0;border:0;text-align:left;background:none !important}}
 table.accounts td[data-label]::before{{content:attr(data-label);display:block;color:{DIM};
  font:500 10px/1.6 system-ui,sans-serif;text-transform:uppercase;letter-spacing:.09em;
  margin-bottom:2px}}
 table.accounts td.kind{{grid-column:1/-1}}
 table.accounts td.act{{align-self:center}}
 table.accounts td.act:last-child{{grid-column:3/-1}}
}}
"""


class Safe(str):
    """Markup that is already built and must not be escaped again.

    It exists so that a value carrying an icon can travel through the same
    table-building code as a plain string."""


def esc(s):
    if isinstance(s, Safe):
        return s
    return _html.escape("" if s is None else str(s), quote=True)


def pair(name):
    """A trading pair with its coins: the icon plus the name."""
    icon = flags.icon(name)
    if not icon:
        return Safe(f'<span class="pair">{esc(name)}</span>')
    return Safe(f'<span class="pair">{icon}{esc(name)}</span>')


# the currencies that have a sign of their own; any other is written by its code
SIGNS = {"USD": "$", "EUR": "€", "GBP": "£", "JPY": "¥", "CHF": "₣", "RUB": "₽",
         "USDT": "$", "USDC": "$"}


def sign(currency):
    c = currency or ""
    # an unknown code is written as typed, so it is escaped on the way out
    return SIGNS.get(c.upper()) or esc(c)


def money(x, signed=False):
    if x is None or not math.isfinite(x):
        return "-"
    x = round(x)    # so -0.4 prints 0, not -0
    text = f"{x:+,.0f}" if signed else f"{x:,.0f}"
    return text.replace(",", " ")


def page(title, body, tab="journal", header_right="", notice="", said="",
         attention=(), home="/", hidden=(), lite=False):
    """`attention` names the tabs that ask for the owner, see the CSS. `home`
    is where the Journal tab leads: a trade opened from a filtered list sends
    the reader back to the same list. `hidden` names the tabs left out of the
    nav, and `lite` puts the name of the reduced edition in the header."""
    links = [("journal", home, "Journal"), ("playbooks", "/playbooks", "Playbooks"),
             ("plans", "/plans", "Plans"), ("notes", "/notes", "Notes"),
             ("cards", "/cards", "Cards"), ("stats", "/stats", "Statistics"),
             ("reports", "/reports", "Reports"), ("accounts", "/accounts", "Accounts"),
             ("search", "/search", "Search")]
    nav = "".join(
        f'<a href="{href}" class="{" ".join(["current"] * (code == tab) + ["attention"] * (code in attention))}">{name}</a>'
        for code, href, name in links if code not in hidden)
    app = "Plainbook Lite" if lite else "Plainbook"
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<title>{app if title == "Journal"
          else app + ": " + esc(title)}</title>
<link rel="icon" href="{FAVICON}"><style>{CSS}</style>
<script>{HOVER}{PAGE_SCRIPT}</script></head><body>
{flags.SPRITE}{said}
<div class="wrap">
<header><div class="brand"><a href="{home}" class="logo" title="the journal">{mark(26)}plainbook</a>{lite_switch(lite)}<span class="ver">{__version__}</span></div><nav>{nav}</nav>
<span class="right">{header_right}</span></header>
{notice}{body}
</div>
<div class="tip" id="tip"></div>
</body></html>"""


def lite_switch(on):
    """The switch of Plainbook Lite, beside the name it completes: lit, the
    header reads "plainbook lite". A form of one button, so it works without
    the script; the script only lets the knob travel before the page goes and
    sends the reader back to the page they were on."""
    return (f'<form method="post" action="/settings/edition" class="lite-switch">'
            f'<input type="hidden" name="back" value="/">'
            f'<button name="lite" value="{"" if on else "1"}" role="switch" '
            f'aria-checked="{"true" if on else "false"}" aria-label="Plainbook Lite" '
            f'class="{"on" if on else ""}">'
            f'lite<span class="track"><span class="knob"></span></span></button></form>')


# Small things shared by every page. The script sits in the head and hooks
# listeners onto document, before the markup, but document is already there.
PAGE_SCRIPT = """
// The switch of Lite in the header: back to the page it was clicked on, and
// the knob travels before the page goes.
document.addEventListener('click', e => {
  const b = e.target.closest && e.target.closest('.lite-switch button');
  if (!b || b.classList.contains('going')) return;
  e.preventDefault();
  const form = b.form;
  form.back.value = location.pathname + location.search;
  b.classList.add('going');
  const still = matchMedia('(prefers-reduced-motion: reduce)').matches;
  const go = () => {
    const field = document.createElement('input');
    field.type = 'hidden'; field.name = b.name; field.value = b.value;
    form.appendChild(field); form.submit();
  };
  setTimeout(go, still ? 0 : 200);
});
// The header wraps on a narrow window and grows taller; the sticky table heads
// and the anchor offset follow its real height.
// The script sits in the head, so the header exists only after parsing.
document.addEventListener('DOMContentLoaded', () => {
  const bar = document.querySelector('header');
  if (bar && window.ResizeObserver)
    new ResizeObserver(e => document.documentElement.style.setProperty(
      '--head', e[0].target.offsetHeight + 'px')).observe(bar);
  // an address with an anchor was scrolled to before the header was measured:
  // a wrapped header would cover what it names, so it is scrolled to again,
  // on a fresh visit only (a reload or Back keeps where the reader was)
  const nav = performance.getEntriesByType && performance.getEntriesByType('navigation')[0];
  let mark = null;
  try { mark = location.hash && document.getElementById(decodeURIComponent(location.hash.slice(1))); }
  catch (e) {}                       // a hash typed by hand need not decode
  if (bar && mark && (!nav || nav.type === 'navigate')) {
    document.documentElement.style.setProperty('--head', bar.offsetHeight + 'px');
    mark.scrollIntoView();
  }
});
function close_popovers(except){
  document.querySelectorAll('details.filters-box[open]').forEach(box => {
    if (!except || !box.contains(except)) box.open = false;
  });
}
// A field with our own list under it. The browser's own list cannot show the
// flags and will not close on a second click on the field, which is the whole
// reason this exists.
function close_pickers(except){
  document.querySelectorAll('.picker').forEach(picker => {
    if (picker !== except) picker.querySelector('.options').hidden = true;
  });
}
function filter_picker(picker){
  const typed = picker.querySelector('input').value.trim().toUpperCase();
  let shown = 0;
  picker.querySelectorAll('.option').forEach(option => {
    // the catalogue waits for a letter and then goes by the start of the
    // name: "U" would otherwise bring every pair with USD in it
    const fits = 'more' in option.dataset
      ? !!typed && option.dataset.value.startsWith(typed)
      : !typed || option.dataset.value.includes(typed);
    option.hidden = !fits;
    // a hidden option keeps no mark, or Enter would take what is not shown
    if (!fits) option.classList.remove('at');
    if (fits) shown++;
  });
  return shown;
}
function open_picker(picker, open){
  const list = picker.querySelector('.options');
  list.hidden = !open || !filter_picker(picker);
  if (!list.hidden) { close_pickers(picker); list.scrollTop = 0; }
}
document.addEventListener('mousedown', e => {
  if (!e.target.closest) return;
  const picker = e.target.closest('.picker');
  close_pickers(picker);
  if (!picker) return;
  // a second click on the field shuts the list; the click itself is left
  // alone, so the caret still lands where it was aimed
  if (e.target.closest('input'))
    open_picker(picker, picker.querySelector('.options').hidden);
});
document.addEventListener('click', e => {
  if (!e.target.closest) return;
  const option = e.target.closest('.picker .option');
  if (!option) return;
  const picker = option.closest('.picker');
  picker.querySelector('input').value = option.dataset.value;
  open_picker(picker, false);
});
document.addEventListener('input', e => {
  const picker = e.target.closest && e.target.closest('.picker');
  if (picker) open_picker(picker, true);
});
document.addEventListener('keydown', e => {
  const picker = e.target.closest && e.target.closest('.picker');
  if (!picker) return;
  if (e.key === 'Escape') { open_picker(picker, false); return; }
  const shown = [...picker.querySelectorAll('.option')].filter(o => !o.hidden);
  const here = shown.indexOf(picker.querySelector('.option.at'));
  if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
    e.preventDefault();
    open_picker(picker, true);
    const next = shown[Math.max(0, Math.min(shown.length - 1,
                                here + (e.key === 'ArrowDown' ? 1 : -1)))];
    shown.forEach(o => o.classList.toggle('at', o === next));
    if (next) next.scrollIntoView({block: 'nearest'});
  } else if (e.key === 'Enter' && !picker.querySelector('.options').hidden) {
    // with the list open Enter answers the list and never sends the form
    // with a half-typed pair: the marked option, the only one left, or
    // nothing but closing the list
    e.preventDefault();
    const pick = here >= 0 ? shown[here] : shown.length === 1 ? shown[0] : null;
    if (pick) picker.querySelector('input').value = pick.dataset.value;
    open_picker(picker, false);
  }
});
// A figure under the pointer: any element of a picture that carries
// data-tip says it in the tip box at once, where a <title> waits a second
// and a half and is easy to miss. The equity curves keep their own tip.
document.addEventListener('mousemove', e => {
  const t = document.getElementById('tip');
  if (!t) return;
  const el = e.target.closest && e.target.closest('[data-tip]');
  if (!el) {
    if (t.dataset.own) { t.style.display = 'none'; delete t.dataset.own; }
    return;
  }
  t.textContent = el.dataset.tip;
  t.dataset.own = '1';
  t.style.display = 'block';
  t.style.left = Math.min(e.clientX + 14, innerWidth - t.offsetWidth - 8) + 'px';
  t.style.top = Math.min(e.clientY + 14, innerHeight - t.offsetHeight - 8) + 'px';
});
// A screenshot opened over the page: the picture at the size of the window,
// a click shows it at its own size to be read closely, and the arrows go to
// the next picture of the page. Esc or a click beside it closes it.
function open_viewer(img){
  const all = [...document.querySelectorAll('.shots img')];
  let at = all.indexOf(img);
  const box = document.createElement('div');
  box.className = 'viewer';
  box.tabIndex = -1;
  const pic = document.createElement('img');
  const count = document.createElement('div');
  count.className = 'viewer-count';
  box.append(pic, count);
  const show = () => {
    pic.src = all[at].src;
    pic.classList.remove('full');
    count.textContent = all.length > 1 ? (at + 1) + ' / ' + all.length +
      ' · arrows for the next · click to zoom · Esc' : 'click to zoom · Esc';
  };
  const close = () => { box.remove(); document.removeEventListener('keydown', keys); };
  const keys = e => {
    if (e.key === 'Escape') close();
    else if (e.key === 'ArrowRight' && all.length > 1) { at = (at + 1) % all.length; show(); }
    else if (e.key === 'ArrowLeft' && all.length > 1) { at = (at - 1 + all.length) % all.length; show(); }
  };
  pic.addEventListener('click', e => {
    e.stopPropagation();
    const r = pic.getBoundingClientRect();
    const fx = (e.clientX - r.left) / r.width, fy = (e.clientY - r.top) / r.height;
    pic.classList.toggle('full');
    // the point clicked stays under the pointer
    if (pic.classList.contains('full'))
      box.scrollTo(fx * pic.naturalWidth - e.clientX, fy * pic.naturalHeight - e.clientY);
  });
  box.addEventListener('click', close);
  document.addEventListener('keydown', keys);
  document.body.appendChild(box);
  show();
  box.focus();
}
document.addEventListener('click', e => {
  const img = e.target.closest && e.target.closest('.shots img');
  if (img && !img.closest('a')) open_viewer(img);
});
// A form with words or pictures in it is not left by accident: a click on a
// tab asks first. Saving, and the forms that hold a line or two, do not ask.
let unsaved = null;
// every change counted, so a change taken back (Undo) can tell whether
// anything else happened since
let form_edits = 0;
window.form_changed = el => {
  form_edits++;
  const form = el.closest && el.closest('form');
  if (form && form.method === 'post' && form.querySelector('textarea, .dropzone'))
    unsaved = form;
};
document.addEventListener('input', e => window.form_changed(e.target));
document.addEventListener('submit', e => { if (e.target === unsaved) unsaved = null; }, true);
window.addEventListener('beforeunload', e => {
  if (unsaved && document.body.contains(unsaved)) { e.preventDefault(); e.returnValue = ''; }
});
document.addEventListener('click', e => close_popovers(e.target));
document.addEventListener('keydown', e => {
  if (e.key === 'Escape') close_popovers(null);
});
"""


# --- charts ----------------------------------------------------------------

def smooth_path(points):
    """A soft line through the points, without inventing a high or a low.

    Straight segments between every close make an equity curve read as a saw:
    the corners are sharper than the data is. The curve here is a monotone
    cubic (Fritsch and Carlson), which is the one kind of smoothing that never
    overshoots a point, so a peak on the picture is a peak that happened. Two
    closes on the same day keep their vertical step: there is nothing to
    interpolate across an x of zero width.
    """
    if len(points) < 2:
        return ""
    n = len(points)
    slope = []                                   # secant of every segment
    for i in range(n - 1):
        dx = points[i + 1][0] - points[i][0]
        slope.append((points[i + 1][1] - points[i][1]) / dx if dx > 1e-9 else None)
    tangent = []
    for i in range(n):
        before = slope[i - 1] if i > 0 else None
        after = slope[i] if i < n - 1 else None
        if before is None or after is None:
            tangent.append(after if before is None else before)
        elif before * after <= 0:                # a turning point stays a corner
            tangent.append(0.0)
        else:                                    # harmonic mean keeps it monotone
            tangent.append(2 * before * after / (before + after))
        if tangent[-1] is None:
            tangent[-1] = 0.0

    d = [f"M{points[0][0]:.1f},{points[0][1]:.1f}"]
    for i in range(n - 1):
        (x0, y0), (x1, y1) = points[i], points[i + 1]
        dx = x1 - x0
        if dx <= 1e-9 or slope[i] is None:
            d.append(f"L{x1:.1f},{y1:.1f}")
            continue
        c1 = (x0 + dx / 3.0, y0 + tangent[i] * dx / 3.0)
        c2 = (x1 - dx / 3.0, y1 - tangent[i + 1] * dx / 3.0)
        d.append(f"C{c1[0]:.1f},{c1[1]:.1f} {c2[0]:.1f},{c2[1]:.1f} "
                 f"{x1:.1f},{y1:.1f}")
    return " ".join(d)


def spread_days(points):
    """Points that share a date get their own place inside that day.

    Two exits written without an hour land on the same x, and the line
    between them is a vertical wall that no curve can be bent through. They
    are laid out evenly across their day instead, in the order they were
    closed: the balances are untouched and the day is unchanged, only the
    hour, which was never recorded, is made up, and a day is a few pixels
    wide. An exit that carries its hour keeps it, and one that shares its
    very moment with the exit before it is moved a minute on, so that the
    x of the curve never runs backwards."""
    out, i = [], 0
    while i < len(points):
        j = i
        while j + 1 < len(points) and points[j + 1][0].date() == points[i][0].date():
            j += 1
        run = points[i:j + 1]
        if len(run) > 1 and all(d.time() == time(0) for d, _ in run):
            out += [(d + timedelta(days=(k + 1) / (len(run) + 1)), v)
                    for k, (d, v) in enumerate(run)]
        else:
            last = None
            for d, v in run:
                if last is not None and d <= last:
                    d = last + timedelta(minutes=1)
                out.append((d, v))
                last = d
        i = j + 1
    return out


def nice_step(span, target=5):
    """A round step for the ticks of an axis: 1, 2, 2.5 or 5 times a power
    of ten, the largest that gives about `target` steps over the span."""
    if span <= 0:
        return 1.0
    raw = span / target
    mag = 10 ** math.floor(math.log10(raw))
    for m in (1, 2, 2.5, 5, 10):
        if m * mag >= raw:
            return m * mag
    return 10 * mag


def count_step(n, target=6):
    """The same for a count of trades, where 2.5 makes no sense."""
    if n <= 0:
        return 1
    raw = n / target
    mag = 10 ** math.floor(math.log10(raw))
    for m in (1, 2, 5, 10):
        if m * mag >= raw:
            return max(1, int(m * mag))
    return max(1, int(10 * mag))


def _next_month(d):
    return (d.replace(day=1) + timedelta(days=32)).replace(day=1)


def date_ticks(x0, x1):
    """Where the calendar puts the ticks of a time axis: every day over a few
    days, Mondays over a few weeks, the first of the month otherwise, and no
    more than eight of them.

    Returns [(datetime, label)]. The labels are dates with no year while the
    ticks are days, and month and year once they are months."""
    days = (x1 - x0).days
    midnight = x0.replace(hour=0, minute=0, second=0, microsecond=0)
    if days <= 10:
        d = midnight if midnight >= x0 else midnight + timedelta(days=1)
        step = timedelta(days=1)
    elif days <= 70:
        d = midnight + timedelta(days=(7 - midnight.weekday()) % 7)
        step = timedelta(days=7)
    else:
        d = midnight.replace(day=1)
        if d < x0:
            d = _next_month(d)
        months = []
        while d <= x1:
            months.append(d)
            d = _next_month(d)
        k = max(1, math.ceil(len(months) / 8))
        return [(m, m.strftime("%m.%Y")) for i, m in enumerate(months) if i % k == 0]
    ticks = []
    while d <= x1:
        ticks.append((d, d.strftime("%d.%m")))
        d += step
    if len(ticks) > 8:
        k = math.ceil(len(ticks) / 8)
        ticks = [t for i, t in enumerate(ticks) if i % k == 0]
    return ticks


def _what(tag):
    """The words for a point that is not a trade: what moved the money."""
    if tag in (None, "start", "since"):
        return ""
    amount = getattr(tag, "amount", 0.0)
    return f"{getattr(tag, 'kind', 'adjustment')} {money(amount, signed=True)}"


def equity_svg(series, width=980, height=260, cid="equity", sign="$",
               base=None, base_word="from start", axis="date", marks=()):
    """An equity line with hovering. series: [(name, colour, points)], a point
    being (date, value) or (date, value, what) as `stats.equity_events` gives
    them. `sign` is the currency the tip names next to a balance.

    `base` is the balance the account started from (or entered the period
    with): a dashed line across the picture, and the wash under the curve is
    green above it and red below it, so which side of the start the account
    is on is read before a single number is. Money that moved outside a
    trade moves the line with it: a deposit steps it up, a withdrawal steps
    it down, so the wash and the figure at the end of the curve are what the
    trading did and a withdrawal does not paint the account red. Without a
    base the first point serves as one.

    `axis` is "date" or "trade": on the calendar, or one step per closed
    trade, which is how an equity curve is usually read. Money that moved
    outside a trade takes no step of its own there and stands as a vertical
    edge, marked with a hollow dot in both modes.

    Only like quantities share a picture: accounts go on one chart, the total
    on its own. There are never two scales in one image.

    `marks` are moments to point at on a date axis, [(moment, word, colour)]
    or with a fourth True for a dot where the first curve stands then, when a
    point of it falls on that moment: a thin line across the picture with its
    word on top. The page of a trade marks its entry and its exit this way.
    """
    drawn = []
    for name, colour, pts in series:
        pts = [(p[0], p[1], p[2] if len(p) > 2 else None) for p in pts]
        if len(pts) < 2:
            continue
        if axis == "trade":
            # an adjustment moves the balance, not the count: it shares the x
            # of the trade before it, and the step is upright
            xs, n = [], 0
            for day, value, what in pts:
                if what is None:
                    n += 1
                xs.append(n)
        else:
            spread = spread_days([(d, v) for d, v, _ in pts])
            xs = [d for d, _ in spread]
        drawn.append((name, colour, pts, xs))
    if not drawn:
        return '<p class="muted">Nothing to plot yet.</p>'
    if base is None:
        base = drawn[0][2][0][1]

    # the base of every point: the start, plus what was put in or taken out
    # by then, so that the distance from it is what the trading did. A fee
    # or a reconciliation is earned or lost like the account result has it,
    # so only deposits and withdrawals move the base
    bases = []
    for _, _, pts, _ in drawn:
        b, per_point = base, []
        for _, _, what in pts:
            moved = getattr(what, "kind", "") in ("deposit", "withdrawal")
            b += what.amount if moved else 0.0
            per_point.append(b)
        bases.append(per_point)

    # the labels at the end of the line decide how much room the right keeps
    last_value = drawn[-1][2][-1][1]
    end_labels = [money(last_value), money(last_value - bases[-1][-1], signed=True)]
    pad_right = max(60, int(max(len(t) for t in end_labels) * 6.4) + 16)
    every = ([v for _, _, pts, _ in drawn for _, v, _ in pts]
             + [b for per_point in bases for b in per_point])
    y0, y1 = min(every), max(every)
    if y1 == y0:
        y1 = y0 + 1
    gap = (y1 - y0) * 0.06
    y0, y1 = y0 - gap, y1 + gap
    # and the labels of the grid how much the left keeps: an account of nine
    # digits lost its first ones off the edge
    step = nice_step(y1 - y0)
    grid = [money(n * step) for n in range(math.ceil(y0 / step), math.floor(y1 / step) + 1)]
    pad_left = max(56, math.ceil(max((len(t) for t in grid), default=0) * 5.6) + 6)
    pad = (pad_left, 14, 26, pad_right)           # left, top, bottom, right
    all_x = [x for _, _, _, xs in drawn for x in xs]
    x0, x1 = min(all_x), max(all_x)
    pw, ph = width - pad[0] - pad[3], height - pad[1] - pad[2]

    if axis == "trade":
        span = max(x1 - x0, 1)

        def X(x):
            return pad[0] + pw * (x - x0) / span
    else:
        span = max((x1 - x0).total_seconds(), 1)

        def X(d):
            return pad[0] + pw * (d - x0).total_seconds() / span

    def Y(v):
        return pad[1] + ph * (1 - (v - y0) / (y1 - y0))

    top, bottom = pad[1], pad[1] + ph
    parts = [f'<rect width="{width}" height="{height}" fill="{SURFACE}"/>']
    # the grid stays in the back, on round numbers
    step = nice_step(y1 - y0)
    v = math.ceil(y0 / step) * step
    said = None
    while v <= y1:
        y = Y(v)
        parts.append(f'<line x1="{pad[0]}" y1="{y:.1f}" x2="{width-pad[3]}" '
                     f'y2="{y:.1f}" stroke="{GRID}" stroke-width="1"/>')
        # money is printed in whole units, so a step under one names two lines
        # with the same figure: the second goes without
        if money(v) != said:
            said = money(v)
            parts.append(f'<text x="{pad[0]-6}" y="{y+3:.1f}" fill="{DIM}" '
                         f'font-size="10" text-anchor="end">{said}</text>')
        v += step
    if axis == "trade":
        step = count_step(x1 - x0)
        ticks = [(n, str(n)) for n in range(math.ceil(x0 / step) * step,
                                            int(x1) + 1, step)]
    else:
        ticks = date_ticks(x0, x1)
    for at, label in ticks:
        x = X(at)
        parts.append(f'<line x1="{x:.1f}" y1="{top}" x2="{x:.1f}" y2="{bottom}" '
                     f'stroke="{GRID}" stroke-width="1"/>')
        parts.append(f'<text x="{x:.1f}" y="{height-8}" fill="{DIM}" '
                     f'font-size="10" text-anchor="middle">{label}</text>')

    data = []
    left, right = pad[0], width - pad[3]
    for k, (name, colour, pts, xs) in enumerate(drawn):
        screen = [(X(x), Y(v)) for x, (_, v, _) in zip(xs, pts)]
        d = smooth_path(screen)
        # the base line, stepping where money moved: the steps as (x, from, to)
        steps = [(screen[i][0], Y(bases[k][i - 1]), Y(bases[k][i]))
                 for i in range(1, len(pts)) if bases[k][i] != bases[k][i - 1]]
        by_first, by_last = Y(bases[k][0]), Y(bases[k][-1])
        back = "".join(f"L{x:.1f},{to:.1f} L{x:.1f},{frm:.1f} "
                       for x, frm, to in reversed(steps))
        # The wash between the curve and the base line, in the colour of the
        # side it is on. The same area is painted twice and each coat is
        # clipped to its half of the picture, above the base or below it; the
        # coat fades towards the base, so the further the account has gone
        # from where it started, the more of the colour there is.
        area = (f"{d} L{screen[-1][0]:.1f},{by_last:.1f} {back}"
                f"L{screen[0][0]:.1f},{by_first:.1f} Z")
        above = (f"M{left},{top} L{right},{top} L{right},{by_last:.1f} {back}"
                 f"L{left},{by_first:.1f} Z")
        below = (f"M{left},{bottom} L{right},{bottom} L{right},{by_last:.1f} {back}"
                 f"L{left},{by_first:.1f} Z")
        parts.append(
            f'<defs>'
            f'<linearGradient id="{cid}-up-{k}" gradientUnits="userSpaceOnUse" '
            f'x1="0" y1="{top}" x2="0" y2="{by_last:.1f}">'
            f'<stop offset="0" stop-color="{GOOD}" stop-opacity="0.26"/>'
            f'<stop offset="1" stop-color="{GOOD}" stop-opacity="0.04"/>'
            f'</linearGradient>'
            f'<linearGradient id="{cid}-down-{k}" gradientUnits="userSpaceOnUse" '
            f'x1="0" y1="{by_last:.1f}" x2="0" y2="{bottom}">'
            f'<stop offset="0" stop-color="{BAD}" stop-opacity="0.04"/>'
            f'<stop offset="1" stop-color="{BAD}" stop-opacity="0.26"/>'
            f'</linearGradient>'
            f'<clipPath id="{cid}-above-{k}"><path d="{above}"/></clipPath>'
            f'<clipPath id="{cid}-below-{k}"><path d="{below}"/></clipPath>'
            f'</defs>')
        parts.append(f'<path d="{area}" fill="url(#{cid}-up-{k})" stroke="none" '
                     f'clip-path="url(#{cid}-above-{k})"/>')
        parts.append(f'<path d="{area}" fill="url(#{cid}-down-{k})" stroke="none" '
                     f'clip-path="url(#{cid}-below-{k})"/>')
        # the base line goes over the wash and under the curve
        forward = "".join(f"L{x:.1f},{frm:.1f} L{x:.1f},{to:.1f} "
                          for x, frm, to in steps)
        parts.append(f'<path d="M{left},{by_first:.1f} {forward}L{right},{by_last:.1f}" '
                     f'fill="none" stroke="{DIM}" stroke-width="1" '
                     f'stroke-dasharray="3 4"/>')
        parts.append(f'<path d="{d}" fill="none" stroke="{colour}" stroke-width="2" '
                     f'stroke-linejoin="round" stroke-linecap="round" '
                     f'shape-rendering="geometricPrecision"/>')
        # money that moved outside a trade: a hollow dot, so a deposit is not
        # read as a big win
        for (sx, sy), (_, _, what) in zip(screen, pts):
            if _what(what):
                parts.append(f'<circle cx="{sx:.1f}" cy="{sy:.1f}" r="3.5" '
                             f'fill="{SURFACE}" stroke="{INK2}" stroke-width="1.5">'
                             f'<title>{esc(_what(what))}</title></circle>')
        ex, ey = screen[-1]
        parts.append(f'<circle cx="{ex:.1f}" cy="{ey:.1f}" r="3" fill="{colour}"/>')
        delta = pts[-1][1] - bases[k][-1]
        parts.append(f'<text x="{ex+8:.1f}" y="{ey+3:.1f}" fill="{INK2}" '
                     f'font-size="10" font-family="{esc(MONO)}">{money(pts[-1][1])}</text>')
        parts.append(f'<text x="{ex+8:.1f}" y="{ey+15:.1f}" '
                     f'fill="{GOOD if delta > 0 else BAD if delta < 0 else INK2}" '
                     f'font-size="10" font-family="{esc(MONO)}">'
                     f'{money(delta, signed=True)}</text>')
        data.append({"name": name, "colour": colour, "sign": sign,
                     "base_word": base_word,
                     "points": [[round(sx, 1), round(sy, 1),
                                 (f"trade {x} · " if axis == "trade" and what is None
                                  else "") + day.strftime("%d.%m.%Y"),
                                 round(v), _what(what), round(v - b)]
                                for (sx, sy), x, (day, v, what), b
                                in zip(screen, xs, pts, bases[k])]})

    if axis == "date" and drawn:
        _, _, first_pts, _ = drawn[0]
        first_screen = [(X(x), Y(v)) for x, (_, v, _) in zip(drawn[0][3], first_pts)]
        placed = []
        for moment, word, colour, *dot in marks:
            # a moment the curve has a point on is drawn at that point; one
            # between points only while it lies inside the picture. Only a
            # mark that asks for it gets a dot: an entry that falls on the
            # close of another trade is not that close
            at = next((pt for pt, (day, _, what) in zip(first_screen, first_pts)
                       if day == moment and what != "start"), None)
            if at is None and not x0 <= moment <= x1:
                continue
            placed.append((at[0] if at else X(moment), at if dot and dot[0] else None,
                           word, colour))
        placed.sort(key=lambda m: m[0])
        before = None
        for i, (x, at, word, colour) in enumerate(placed):
            anchor = "start" if x < left + 30 else "end" if x > right - 30 else "middle"
            x_text, y_text = x, top + 10
            # two marks close together say their words away from each other;
            # at an edge there is one side only, so the second word goes
            # under the first instead of over the axis or the end of the line
            if i + 1 < len(placed) and placed[i + 1][0] - x < 44:
                anchor = "start" if x < left + 30 else "end"
            elif i > 0 and x - placed[i - 1][0] < 44:
                anchor = "end" if x > right - 30 else "start"
                if anchor == before:
                    y_text += 12
            if anchor != "middle":
                x_text = x + 3 if anchor == "start" else x - 3
            before = anchor
            parts.append(f'<line x1="{x:.1f}" y1="{top}" x2="{x:.1f}" y2="{bottom}" '
                         f'stroke="{colour}" stroke-opacity=".55" stroke-dasharray="3 3"/>'
                         f'<text x="{x_text:.1f}" y="{y_text}" fill="{colour}" font-size="10" '
                         f'text-anchor="{anchor}">{esc(word)}</text>')
            if at:
                parts.append(f'<circle cx="{at[0]:.1f}" cy="{at[1]:.1f}" r="5" '
                             f'fill="{colour}" stroke="{SURFACE}" stroke-width="2"/>')
    parts.append(f'<line id="{cid}-ray" x1="0" y1="{top}" x2="0" '
                 f'y2="{bottom}" stroke="{AXIS}" stroke-width="1" '
                 f'visibility="hidden"/>')
    parts.append(f'<g id="{cid}-dots"></g>')
    parts.append(f'<rect id="{cid}-catcher" x="{pad[0]}" y="{top}" '
                 f'width="{pw}" height="{ph}" fill="transparent"/>')
    svg = (f'<svg id="{cid}" viewBox="0 0 {width} {height}" width="100%" '
           f'preserveAspectRatio="xMidYMid meet" role="img" '
           f'data-series="{esc(json.dumps(data, ensure_ascii=False))}">'
           + "".join(parts) + "</svg>")
    return svg + f'<script>hover_chart("{cid}");</script>'


def tape_svg(bars, marks, width=980, height=230, stop=1.0, bar_max=18.0,
             labels=()):
    """The trades of a period one bar each, in the order they closed.

    bars: [(r, result, href, words)], words being the title of the bar. marks:
    [(index, label)] where a new week or month begins, drawn as a thin line
    before that bar with the label under it. labels: one short name per bar,
    written under it when a slot is wide enough to carry three letters;
    fifteen months read as months only if each bar says which one it is.
    A bar whose href is empty is drawn without a link.

    An r of None keeps its place in the row and draws nothing: a period that
    closed no trade is part of the picture, and a chart with the gaps squeezed
    out would draw a year of trading as if it had been continuous.

    `stop=None` draws no stop line and lets the axis follow the data: -1 R is
    the stop of one trade and means nothing under a sum of them, where the
    forced floor would flatten a good year. `bar_max` lets a dozen bars stand
    as columns instead of sticks; the width of a slot still governs when there
    are many.

    A win stands up from zero in green, a loss hangs down in red, a break-even
    is an amber tick on the line: the same three colours the front page counts
    a week in. The dashed line at -1 R is the stop as designed; a bar that
    reaches past it lost more than the risk allowed, and it shows without a
    word. Every bar
    opens its trade."""
    values = [r for r, _, _, _ in bars if r is not None]
    if not values:
        return '<p class="muted">No closed trades in this period.</p>'
    low = min(-1.5 if stop else 0.0, math.floor(min(values) * 2) / 2)
    high = max(1.0 if stop else 0.0, math.ceil(max(values) * 2) / 2)
    if high - low < 1e-9:              # one flat bar carries no scale of its own
        high = low + 1.0
    # the right margin held the word "stop" and is not needed without it;
    # the bottom one holds a second row when every bar carries its name
    slot = (width - 44 - (44 if stop else 16)) / len(bars)
    named = bool(labels) and slot >= 30
    pad = (44, 12, 44 if named else 30, 44 if stop else 16)  # left, top, bottom, right
    pw, ph = width - pad[0] - pad[3], height - pad[1] - pad[2]
    left, right = pad[0], width - pad[3]
    top, bottom = pad[1], pad[1] + ph
    bar_w = max(2.0, min(slot * 0.62, bar_max))

    def Y(v):
        return top + ph * (high - v) / (high - low)

    parts = [f'<rect width="{width}" height="{height}" fill="{SURFACE}"/>']
    step = nice_step(high - low, target=5)
    v = math.ceil(low / step) * step
    while v <= high + 1e-9:
        y = Y(v)
        parts.append(f'<line x1="{left}" y1="{y:.1f}" x2="{right}" y2="{y:.1f}" '
                     f'stroke="{GRID}" stroke-width="1"/>')
        parts.append(f'<text x="{left - 6}" y="{y + 3:.1f}" fill="{DIM}" '
                     f'font-size="10" font-family="{esc(MONO)}" text-anchor="end">'
                     f'{r_label(v, step)}</text>')
        v += step
    # where a week or a month begins: a line before the bar, a word under it
    edges = [i for i, _ in marks] + [len(bars)]
    for k, (i, label) in enumerate(marks):
        x = left + slot * i
        if i:
            parts.append(f'<line x1="{x:.1f}" y1="{top}" x2="{x:.1f}" y2="{bottom}" '
                         f'stroke="{AXIS}" stroke-width="1"/>')
        span = slot * (edges[k + 1] - i)
        if span >= 26:
            parts.append(f'<text x="{x + span / 2:.1f}" y="{height - 9}" fill="{DIM}" '
                         f'font-size="10" letter-spacing=".08em" text-anchor="middle">'
                         f'{esc(label)}</text>')
    if named:
        for i, label in enumerate(labels):
            parts.append(f'<text x="{left + slot * (i + 0.5):.1f}" y="{height - 24}" '
                         f'fill="{DIM}" font-size="10" letter-spacing=".04em" '
                         f'text-anchor="middle">{esc(label)}</text>')
    zero = Y(0.0)
    if stop:
        stop_y = Y(-stop)
        parts.append(f'<line x1="{left}" y1="{stop_y:.1f}" x2="{right}" '
                     f'y2="{stop_y:.1f}" stroke="{DIM}" stroke-width="1" '
                     f'stroke-dasharray="3 4"/>')
        parts.append(f'<text x="{right + 6}" y="{stop_y + 3:.1f}" fill="{DIM}" '
                     f'font-size="10">stop</text>')
    parts.append(f'<line x1="{left}" y1="{zero:.1f}" x2="{right}" y2="{zero:.1f}" '
                 f'stroke="{AXIS}" stroke-width="1"/>')
    for i, (r, result, href, words) in enumerate(bars):
        if r is None:
            continue
        x = left + slot * (i + 0.5) - bar_w / 2
        title = f"<title>{esc(words)}</title>"
        if result == "BE":
            rect = (f'<rect x="{x:.1f}" y="{zero - 1.5:.1f}" width="{bar_w:.1f}" '
                    f'height="3" fill="{WARN}">{title}</rect>')
        else:
            y = Y(r)
            colour = GOOD if result == "Win" else BAD
            y0, y1 = min(y, zero), max(y, zero)
            rect = (f'<rect x="{x:.1f}" y="{y0:.1f}" width="{bar_w:.1f}" '
                    f'height="{max(y1 - y0, 1.0):.1f}" fill="{colour}" '
                    f'fill-opacity=".82">{title}</rect>')
        parts.append(f'<a href="{esc(href)}">{rect}</a>' if href else rect)
    return (f'<svg class="tape" viewBox="0 0 {width} {height}" width="100%" '
            f'preserveAspectRatio="xMidYMid meet" role="img">' + "".join(parts) + "</svg>")


def r_label(v, step):
    """A figure on an R axis: whole numbers while the step is whole, the
    decimals of the step otherwise, so +2.5 is not written as +2."""
    decimals = 0
    while decimals < 2 and abs(step * 10 ** decimals - round(step * 10 ** decimals)) > 1e-9:
        decimals += 1
    return f"{v:+.{decimals}f}" if abs(v) > 1e-9 else "0"


def r_step(lo, hi, room):
    """Every how many R an axis of `room` pixels writes its figures: each one
    while they fit, then every 2nd, 5th, 10th, so that zero stays."""
    # the widest figure in the small mono of the axis, and a gap after it
    need = len(f"{int(max(abs(lo), abs(hi))):+d}") * 6 + 4
    for tens in (10 ** n for n in range(12)):
        for step in (tens, 2 * tens, 5 * tens):
            if step * room / (hi - lo) >= need:
                return step
    return step


HOVER = """
function hover_chart(cid){
  const svg = document.getElementById(cid);
  if (!svg) return;
  const series = JSON.parse(svg.dataset.series);
  const ray = document.getElementById(cid + '-ray');
  const dots = document.getElementById(cid + '-dots');
  const catcher = document.getElementById(cid + '-catcher');
  // the tip lives at the end of body, so look it up while hovering, not at build
  const tip = () => document.getElementById('tip');
  const NS = 'http://www.w3.org/2000/svg';
  catcher.addEventListener('mousemove', e => {
    const box = svg.getBoundingClientRect();
    const vb = svg.viewBox.baseVal;
    const x = (e.clientX - box.left) * vb.width / box.width;
    let lines = [], at = null;
    dots.replaceChildren();
    for (const s of series) {
      // An account is shown only while the cursor is inside its own stretch of
      // time: before its first trade and after its last one it is not on the
      // chart. Cutting by distance will not do: with sparse points the gaps
      // are large.
      const first = s.points[0], last = s.points[s.points.length - 1];
      if (!first || x < first[0] - 6 || x > last[0] + 6) continue;
      let best = null, d = 1e9;
      for (const p of s.points) { const dd = Math.abs(p[0] - x);
        if (dd < d) { d = dd; best = p; } }
      if (!best) continue;
      const fmt = n => String(n).replace(/\\B(?=(\\d{3})+(?!\\d))/g, ' ');
      lines.push(s.name + ': ' + fmt(best[3]) + ' ' + s.sign);
      const away = best[5];
      lines.push((away < 0 ? '-' : '+') + fmt(Math.abs(away)) + ' ' + s.sign +
                 ' ' + s.base_word);
      if (best[4]) lines.push(best[4]);
      at = best;
      const c = document.createElementNS(NS, 'circle');
      c.setAttribute('cx', best[0]); c.setAttribute('cy', best[1]);
      c.setAttribute('r', 4); c.setAttribute('fill', s.colour);
      c.setAttribute('stroke', '#121214'); c.setAttribute('stroke-width', '2');
      dots.appendChild(c);
    }
    if (!at) return;
    ray.setAttribute('x1', at[0]); ray.setAttribute('x2', at[0]);
    ray.setAttribute('visibility', 'visible');
    const t = tip();
    if (!t) return;
    t.textContent = at[2] + '\\n' + lines.join('\\n');
    t.style.display = 'block';
    t.style.left = Math.min(e.clientX + 14, innerWidth - 190) + 'px';
    t.style.top = (e.clientY + 14) + 'px';
  });
  catcher.addEventListener('mouseleave', () => {
    ray.setAttribute('visibility', 'hidden');
    dots.replaceChildren();
    const t = tip();
    if (t) t.style.display = 'none';
  });
}
"""


def tip(text):
    """The data-tip attribute of an element of a picture: lines joined the
    way the tip box breaks them."""
    return f' data-tip="{esc(text)}"'


# --- the R distribution on one line ---------------------------------------------

def r_line_svg(dots, loss_tops, win_tops, width=560):
    """Every closed trade a dot at its R, the dots of one R stacked, and under
    them a strip of the buckets the legend counts.

    dots: [(r, pile, bucket, href, words)], pile "Lose", "Win" or "BE" and
    bucket the index into the buckets of the pile (stats.r_line). A loss is
    drawn in the step of its bucket, the same colours the legend uses, and a
    break-even in amber at its own R, which is near zero and never exactly
    it. The dashed line is the stop, -1 R; what lies left of the stop edge
    lost more than the trade was sized for. Each dot opens its trade.

    loss_tops and win_tops are the far edges of the buckets in R, the last
    one None (stats.loss_buckets and stats.WIN_BUCKETS): the strip is cut
    where the legend cuts."""
    edge = next((t for t in reversed(loss_tops) if t is not None), 1.0)
    if not dots:
        return '<p class="muted">Nothing to plot yet.</p>'
    rs = [d[0] for d in dots]
    lo = min(-(edge + 0.5), math.floor(min(rs) * 2) / 2 - 0.25)
    hi = max(3.5, math.ceil(max(rs) * 2) / 2 + 0.25)
    pad = 16
    X = lambda v: pad + (v - lo) / (hi - lo) * (width - 2 * pad)
    # one column of dots per step of the axis; with many trades in one
    # column the dots get smaller rather than the picture taller
    step, columns = 7.5, {}
    for r, *_ in dots:
        key = round((X(r) - pad) / step)
        columns[key] = columns.get(key, 0) + 1
    tallest = max(columns.values())
    size = max(3.0, min(6.5, 150 / tallest - 1.2))
    # past the smallest dot the dots of a column overlap instead: a journal
    # of some years stacked six hundred losses at -1 R into a card twice the
    # height of the bars beside it
    lift = min(size + 1.2, 150 / tallest)
    base = 30 + tallest * lift
    height = base + 22
    out = [f'<svg class="rline" viewBox="0 0 {width} {height:.0f}" width="100%" '
           f'role="img" aria-label="R distribution">']
    every = r_step(lo, hi, width - 2 * pad)
    for v in range(math.ceil(lo / every) * every, math.floor(hi) + 1, every):
        out.append(f'<line x1="{X(v):.1f}" x2="{X(v):.1f}" y1="16" y2="{base:.1f}" '
                   f'stroke="{GRID}"/><text x="{X(v):.1f}" y="11" fill="{DIM}" '
                   f'font-size="9.5" text-anchor="middle" font-family="{esc(MONO)}">'
                   f'{v:+d}</text>')
    # the strip: where each bucket of the legend lies on the axis
    bands = []
    near = 0.0
    for i, far in enumerate(loss_tops):
        bands.append((-(far if far is not None else -lo), -near, LOSS_STEPS[i % len(LOSS_STEPS)]))
        near = far if far is not None else near
    near = 0.0
    for i, far in enumerate(win_tops):
        bands.append((near, far if far is not None else hi, WIN_STEPS[i % len(WIN_STEPS)]))
        near = far if far is not None else near
    for a, b, colour in bands:
        a, b = max(a, lo), min(b, hi)
        if b > a:
            out.append(f'<rect x="{X(a):.1f}" y="{base + 5:.1f}" width="{X(b) - X(a):.1f}" '
                       f'height="5" fill="{colour}"/>')
    out.append(f'<line x1="{X(-1):.1f}" x2="{X(-1):.1f}" y1="16" y2="{base + 12:.1f}" '
               f'stroke="{BAD}" stroke-dasharray="3 3"/>'
               f'<text x="{X(-1):.1f}" y="{base + 21:.1f}" fill="{BAD}" font-size="9.5" '
               f'text-anchor="middle">stop</text>')
    seen = {}
    for r, pile, bucket, href, words in dots:
        key = round((X(r) - pad) / step)
        n = seen.get(key, 0)
        seen[key] = n + 1
        colour = (WARN if pile == "BE" else
                  (LOSS_STEPS if pile == "Lose" else WIN_STEPS)[bucket % 5 if pile == "Win" else bucket % 4])
        dot = (f'<circle cx="{pad + key * step:.1f}" cy="{base - size / 2 - n * lift:.1f}" '
               f'r="{size / 2:.2f}" fill="{colour}"{tip(words)}/>')
        out.append(f'<a href="{esc(href)}">{dot}</a>' if href else dot)
    out.append("</svg>")
    return "".join(out)


# --- blocks in isometry: the days of a month ---------------------------------

_COS, _SIN = math.cos(math.radians(30)), math.sin(math.radians(30))


def _iso(cell):
    return lambda col, row, z=0.0: ((col - row) * cell * _COS,
                                    (col + row) * cell * _SIN - z)


def _block(P, ox, oy, col, row, z, steps, inset=0.12):
    """A column standing on the cell (col, row), z pixels tall: two sides and
    a roof in three flat steps of one colour, the light from the top left."""
    a, b, c, d = (P(col + inset, row + inset), P(col + 1 - inset, row + inset),
                  P(col + 1 - inset, row + 1 - inset), P(col + inset, row + 1 - inset))
    up = lambda p: (p[0], p[1] - z)
    poly = lambda pts, fill: (f'<polygon points="{" ".join(f"{ox + x:.1f},{oy + y:.1f}" for x, y in pts)}" '
                              f'fill="{fill}"/>')
    return (poly([d, c, up(c), up(d)], steps[1]) + poly([b, c, up(c), up(b)], steps[0])
            + poly([up(a), up(b), up(c), up(d)], steps[-2]))


def _tile(P, ox, oy, col, row, fill, extra="", inset=0.12):
    pts = (P(col + inset, row + inset), P(col + 1 - inset, row + inset),
           P(col + 1 - inset, row + 1 - inset), P(col + inset, row + 1 - inset))
    return (f'<polygon points="{" ".join(f"{ox + x:.1f},{oy + y:.1f}" for x, y in pts)}" '
            f'fill="{fill}" stroke="{GRID}"{extra}/>')


def month_days_svg(year, month, days, tallest, today=None, cell=36, per_r=11.0):
    """The days of a month as a calendar lying on its back: a tile a day, a
    column on a day that closed something, as tall as the R it made. Green
    for a day that made R, red for one that lost it; the height is the size
    either way, so a bad day stands as tall as a good one of the same size.

    days: {date: (sum of R, tip words)}. `tallest` is the largest day of
    every month drawn side by side, so their columns share one scale."""
    first = datetime(year, month, 1).date()
    nxt = datetime(year + (month == 12), month % 12 + 1, 1).date()
    count = (nxt - first).days
    offset = first.weekday()
    rows = (offset + count + 6) // 7
    P = _iso(cell)
    top = max(tallest, 0.5) * per_r + 16
    width = (7 + rows) * cell * _COS + 16
    height = (7 + rows) * cell * _SIN + top + 8
    ox, oy = rows * cell * _COS + 8, top
    out = [f'<svg class="days" viewBox="0 0 {width:.0f} {height:.0f}" width="100%" '
           f'role="img" aria-label="{first:%B %Y} day by day">']
    for col, name in enumerate("MTWTFSS"):
        x, y = P(col + 0.5, -0.55)
        out.append(f'<text x="{ox + x:.1f}" y="{oy + y:.1f}" font-size="9.5" fill="{DIM}" '
                   f'text-anchor="middle">{name}</text>')
    # far to near, so a near column stands in front of the ones behind it
    cells = sorted(((offset + i) % 7 + (offset + i) // 7, (offset + i) % 7,
                    (offset + i) // 7, first + timedelta(days=i)) for i in range(count))
    for _, col, row, day in cells:
        future = today is not None and day > today
        fill = SURFACE if future else GROUND if day.weekday() >= 5 else RAISED
        got = days.get(day)
        words = got[1] if got else f"{day:%a %d.%m.%Y}\nno trade closed"
        out.append(f'<g{tip(words)}>' + _tile(P, ox, oy, col, row, fill))
        if got:
            total = got[0]
            steps = WIN_STEPS if total > 0 else LOSS_STEPS if total < 0 else [WARN] * 4
            z = max(3.0, abs(total) * per_r)
            out.append(_block(P, ox, oy, col, row, z, steps))
            x, y = P(col + 0.5, row + 0.5)
            out.append(f'<text x="{ox + x:.1f}" y="{oy + y - z + 3:.1f}" font-size="8.5" '
                       f'text-anchor="middle" fill="#07080c" font-family="{esc(MONO)}">'
                       f'{day.day}</text>')
        out.append("</g>")
    out.append("</svg>")
    return "".join(out)


WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


def _ev_fill(ev):
    # a day that came out at zero, as its printed +0.00 says, is amber like
    # a zero day of the month, not the deepest red of a loss
    if abs(ev) < 0.005:
        return WARN
    steps = WIN_STEPS if ev > 0 else LOSS_STEPS
    return steps[min(len(steps) - 1, int(abs(ev) / 0.35))]


def weekday_svg(cells, days, thin=3, width=560):
    """The week in one row of cells, a weekday each, filled by the EV of the
    trades entered on it, with the EV and the count written in. A day of
    fewer than `thin` trades is pale. cells: {weekday: (ev, trades, words)}."""
    gap, height = 6, 58
    cw = (width - gap * (len(days) - 1)) / len(days)
    out = [f'<svg class="weekdays" viewBox="0 0 {width} {height}" width="100%" '
           f'role="img" aria-label="EV by weekday of entry">']
    for i, day in enumerate(days):
        x = i * (cw + gap)
        got = cells.get(day)
        if not got:
            out.append(f'<rect x="{x:.1f}" y="0" width="{cw:.1f}" height="{height}" rx="4" '
                       f'fill="{SURFACE}" stroke="{GRID}"/><text x="{x + cw / 2:.1f}" y="22" '
                       f'fill="{DIM}" font-size="11" text-anchor="middle">{WEEKDAYS[day]}</text>')
            continue
        ev, n, words = got
        pale = n < thin
        ink = INK2 if pale else "#07080c"
        out.append(f'<g{tip(words)}><rect x="{x:.1f}" y="0" width="{cw:.1f}" height="{height}" '
                   f'rx="4" fill="{_ev_fill(ev)}"{" fill-opacity=" + chr(34) + ".35" + chr(34) if pale else ""}/>'
                   f'<text x="{x + cw / 2:.1f}" y="18" fill="{ink}" font-size="11" '
                   f'text-anchor="middle">{WEEKDAYS[day]}</text>'
                   f'<text x="{x + cw / 2:.1f}" y="37" fill="{ink}" font-size="13" font-weight="600" '
                   f'text-anchor="middle" font-family="{esc(MONO)}">{ev:+.2f}</text>'
                   f'<text x="{x + cw / 2:.1f}" y="51" fill="{ink}" font-size="9.5" '
                   f'text-anchor="middle">{n} {"trade" if n == 1 else "trades"}</text></g>')
    out.append("</svg>")
    return "".join(out)


# --- small pictures of the shelf and of a trade -----------------------------------

def spark_svg(path, width=150, height=26):
    """The running sum of R of a period, from zero: the way it went to its
    total, which the total alone does not say."""
    if len(path) < 2:
        return ""
    lo, hi = min(path), max(path)
    X = lambda i: 2 + i / (len(path) - 1) * (width - 4)
    Y = lambda v: height - 3 - (v - lo) / max(1e-9, hi - lo) * (height - 6)
    line = " ".join(f"{'M' if i == 0 else 'L'}{X(i):.1f},{Y(v):.1f}" for i, v in enumerate(path))
    colour = GOOD if path[-1] > 0 else BAD if path[-1] < 0 else WARN
    return (f'<svg class="spark" width="{width}" height="{height}" viewBox="0 0 {width} {height}" '
            f'aria-hidden="true"><line x1="2" x2="{width - 2}" y1="{Y(0):.1f}" y2="{Y(0):.1f}" '
            f'stroke="{AXIS}" stroke-dasharray="2 2"/><path d="{line}" fill="none" '
            f'stroke="{colour}" stroke-width="1.5"/><circle cx="{X(len(path) - 1):.1f}" '
            f'cy="{Y(path[-1]):.1f}" r="2.2" fill="{colour}"/></svg>')


def year_svg(year, days, today=None, cell=13, gap=3):
    """A year a square a day, by the exit: green made R, red lost it, amber
    came out at zero, brighter is more. days: {date: (sum of R, tip words)}."""
    first = datetime(year, 1, 1).date()
    start = first - timedelta(days=first.weekday())
    left, top = 30, 18
    weeks = ((datetime(year, 12, 31).date() - start).days // 7) + 1
    step = cell + gap
    width, height = left + weeks * step + 4, top + 7 * step + 2
    out = [f'<svg class="year" viewBox="0 0 {width} {height}" width="{width}" '
           f'style="max-width:100%" role="img" aria-label="{year} day by day">']
    for month in range(1, 13):
        at = (datetime(year, month, 1).date() - start).days // 7
        out.append(f'<text x="{left + at * step}" y="11" font-size="9.5" fill="{DIM}">'
                   f'{datetime(year, month, 1):%b}</text>')
    for row, name in ((0, "Mon"), (2, "Wed"), (4, "Fri")):
        out.append(f'<text x="{left - 6}" y="{top + row * step + cell - 3}" font-size="9" '
                   f'fill="{DIM}" text-anchor="end">{name}</text>')
    for k in range(weeks * 7):
        day = start + timedelta(days=k)
        if day.year != year:
            continue
        x, y = left + (k // 7) * step, top + (k % 7) * step
        got = days.get(day)
        if got is None:
            fill = SURFACE if today is not None and day > today else RAISED
            out.append(f'<rect x="{x}" y="{y}" width="{cell}" height="{cell}" rx="2.5" fill="{fill}"/>')
            continue
        total, words = got
        fill = WARN if abs(total) < 0.2 else (WIN_STEPS if total > 0 else LOSS_STEPS)[
            min(3, int(abs(total) / 0.8))]
        out.append(f'<rect x="{x}" y="{y}" width="{cell}" height="{cell}" rx="2.5" '
                   f'fill="{fill}"{tip(words)}/>')
    out.append("</svg>")
    return "".join(out)


def result_svg(r, others, edge, marks=(), width=560):
    """One trade against the risk it was sized for: a bar from zero to its R
    on an axis of R, the band from the stop to zero shaded as the risk, the
    band from the stop to the stop edge a shade deeper, and a tick for every
    other closed trade of the account, so the result is read against the
    ones around it. others: [(r, result)]. marks: [(R, word, colour)], the
    target and the best and worst price of the trade in R, drawn as thin
    lines across the band with their word above."""
    rs = [x for x, _ in others] + [r] + [v for v, _, _ in marks]
    lo = min(-(edge + 0.4), math.floor(min(rs) * 2) / 2 - 0.2)
    hi = max(3.5, math.ceil(max(rs) * 2) / 2 + 0.2)
    pad = 22
    X = lambda v: pad + (v - lo) / (hi - lo) * (width - 2 * pad)
    # the figure is printed to two places, so a result that prints 0.00 is no win or loss
    flat = abs(r) < 0.005
    shown = "0.00" if flat else f"{r:+.2f}"
    colour = WARN if flat else GOOD if r > 0 else BAD
    out = [f'<svg class="result" viewBox="0 0 {width} 98" width="100%" role="img" '
           f'aria-label="the result against the risk">',
           f'<rect x="{X(-1):.1f}" y="24" width="{X(0) - X(-1):.1f}" height="42" '
           f'fill="{BAD}" fill-opacity=".07"/>',
           f'<rect x="{X(-edge):.1f}" y="24" width="{X(-1) - X(-edge):.1f}" height="42" '
           f'fill="{BAD}" fill-opacity=".14"/>']
    every = r_step(lo, hi, width - 2 * pad)
    for v in range(math.ceil(lo / every) * every, math.floor(hi) + 1, every):
        out.append(f'<line x1="{X(v):.1f}" x2="{X(v):.1f}" y1="24" y2="66" stroke="{GRID}"/>'
                   f'<text x="{X(v):.1f}" y="82" fill="{DIM}" font-size="10" text-anchor="middle" '
                   f'font-family="{esc(MONO)}">{v:+d}</text>')
    out.append(f'<line x1="{X(0):.1f}" x2="{X(0):.1f}" y1="20" y2="70" stroke="{AXIS}"/>'
               f'<line x1="{X(-1):.1f}" x2="{X(-1):.1f}" y1="18" y2="70" stroke="{BAD}" '
               f'stroke-dasharray="3 3"/>')
    # the word stop stands on its line unless the figure of the trade needs
    # the place, which is the case for a trade that closed at the stop
    if abs(X(r) - X(-1)) > 60:
        out.append(f'<text x="{X(-1):.1f}" y="13" fill="{BAD}" font-size="10" '
                   f'text-anchor="middle">stop</text>')
    for v, result in others:
        c = GOOD if result == "Win" else BAD if result == "Lose" else WARN
        out.append(f'<line x1="{X(v):.1f}" x2="{X(v):.1f}" y1="54" y2="66" stroke="{c}" '
                   f'stroke-opacity=".45"/>')
    for v, word, c in marks:
        out.append(f'<line x1="{X(v):.1f}" x2="{X(v):.1f}" y1="22" y2="68" stroke="{c}" '
                   f'stroke-width="1.5"{" stroke-dasharray=" + chr(34) + "4 3" + chr(34) if word == "target" else ""}/>'
                   f'<text x="{X(v):.1f}" y="92" fill="{c}" font-size="9.5" '
                   f'text-anchor="middle">{esc(word)}</text>')
    a, b = sorted((X(0), X(r)))
    out.append(f'<rect x="{a:.1f}" y="31" width="{max(2.0, b - a):.1f}" height="16" rx="2" '
               f'fill="{colour}"/>')
    anchor = "start" if X(r) < 40 else "end" if X(r) > width - 40 else "middle"
    out.append(f'<line x1="{X(r):.1f}" x2="{X(r):.1f}" y1="19" y2="31" stroke="{colour}"/>'
               f'<text x="{X(r):.1f}" y="15" '
               f'fill="{colour}" font-size="13" '
               f'font-weight="600" font-family="{esc(MONO)}" '
               f'text-anchor="{anchor}">{shown} R</text>')
    out.append("</svg>")
    return "".join(out)


def hold_svg(marks, spans, width=560):
    """How a trade spent its time: the entry, the stop moved to the entry, the
    exit or now, on one line. marks: [(x 0..1, word, when, colour)];
    spans: [(x from, x to, colour)] the stretches at risk and at breakeven."""
    pad = 22
    X = lambda f: pad + f * (width - 2 * pad)
    out = [f'<line x1="{pad}" x2="{width - pad}" y1="30" y2="30" stroke="{AXIS}" stroke-width="2"/>']
    for a, b, colour in spans:
        out.append(f'<line x1="{X(a):.1f}" x2="{X(b):.1f}" y1="30" y2="30" stroke="{colour}" '
                   f'stroke-opacity=".75" stroke-width="2"/>')
    # A mark nearer to an earlier one than the width of their words steps out
    # of the line of words: its word goes on a row above and its hour on a row
    # below, and the hour is left out when it is the same one.
    placed, top, bottom = [], 0, 66        # placed: (left, right, when)
    for f, word, when, colour in marks:
        anchor = "start" if f < 0.08 else "end" if f > 0.92 else "middle"
        wide = max(len(word), len(when)) * 6.0
        left = X(f) - {"start": 0, "middle": wide / 2, "end": wide}[anchor]
        near = [p for p in placed if left < p[1] + 4 and p[0] < left + wide + 4]
        word_y, when_y = (2, 66) if near else (15, 54)
        out.append(f'<circle cx="{X(f):.1f}" cy="30" r="5" fill="{SURFACE}" stroke="{colour}" '
                   f'stroke-width="2"/><text x="{X(f):.1f}" y="{word_y}" fill="{INK2}" font-size="10.5" '
                   f'text-anchor="{anchor}">{esc(word)}</text>')
        if not any(p[2] == when for p in near):
            out.append(f'<text x="{X(f):.1f}" y="{when_y}" '
                       f'fill="{DIM}" font-size="10" text-anchor="{anchor}" '
                       f'font-family="{esc(MONO)}">{esc(when)}</text>')
            bottom = max(bottom, when_y + 4)
        if near:
            top = -13
        else:
            placed.append((left, left + wide, when))
    out.insert(0, f'<svg class="hold" viewBox="0 {top} {width} {bottom - top}" width="100%" '
                  f'role="img" aria-label="time in the market">')
    out.append("</svg>")
    return "".join(out)


def bucket_legend(rows, total):
    """The buckets of R in words: a chip in the colour of the dots, the
    bucket, how many trades and what share, and the R they add up to."""
    lines = "".join(
        f'<tr><td><i style="background:{colour}"></i>{esc(label)}</td>'
        f'<td class="num">{n}</td>'
        f'<td class="num muted">{100.0 * n / total:.0f}%</td>'
        f'<td class="num {"win" if sum_r > 0 else "lose" if sum_r < 0 else "muted"}">'
        f'{sum_r:+.1f}</td></tr>'
        for i, (label, n, sum_r, colour) in enumerate(rows) if n)
    return f'<table class="buckets"><tbody>{lines}</tbody></table>'


def legend(pairs):
    return '<div class="legend">' + "".join(
        f'<span><i style="background:{colour}"></i>{esc(name)}</span>'
        for name, colour in pairs) + "</div>"
