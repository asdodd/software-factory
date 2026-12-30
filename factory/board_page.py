"""The served board's page: it updates in place, and a clicked ticket opens to show more and be acted on.

The page fetches the cards and changes only what differs, so nothing flickers
and what a person is typing stays put, even when its card moves to another
column. The server decides what a card says and which calls it offers.
"""

import functools
from collections.abc import Set
from html import escape
from pathlib import Path

from factory import skill_tags
from factory.board_tab import (
    EVERYWHERE,
    FOOT,
    IN_A_TICKET,
    MONITORING,
    PLANNING,
    READ_BUTTONS,
    REPORTS,
    TICKETS,
    Extra,
    Keys,
    Tab,
    choice,
)
from factory import board_tabs
from factory.board_tabs import shown

LIVE_STYLE = """
body { --side: 56px; padding-left: calc(var(--side) + 20px); transition: padding-left .2s; }
body.wide { --side: 240px; }
nav { position: fixed; inset: 0 auto 0 0; z-index: 3; box-sizing: border-box; width: var(--side); padding: 10px 8px;
  display: flex; flex-direction: column; gap: 4px; overflow: hidden; background: var(--card);
  border-right: 1px solid var(--line); transition: width .2s; }
nav button { display: flex; align-items: center; gap: 12px; padding: 9px; border: 0; background: none;
  white-space: nowrap; text-align: left; }
nav button:hover, nav [aria-current=page] { background: var(--bg); }
nav [aria-current=page] { font-weight: 600; box-shadow: inset 3px 0 var(--blue); }
nav svg { flex: none; width: 20px; height: 20px; fill: none; stroke: currentColor; stroke-width: 1.8;
  stroke-linecap: round; stroke-linejoin: round; }
nav span { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; }
body:not(.wide) nav span { visibility: hidden; }
body:not(.wide) .version { display: none; }
.pages { flex: 1; min-height: 0; margin: 0 -8px; padding: 0 8px; overflow: hidden auto; scrollbar-width: none; }
.pages, .foot, .group > div { display: flex; flex-direction: column; gap: 4px; }
.pages > * { flex: none; }
.foot { flex: 0 1 auto; max-height: 55%; padding-top: 6px; overflow: hidden auto; scrollbar-width: none;
  border-top: 1px solid var(--line); }
.foot > * { flex: none; }
.group > [aria-expanded=true] .badge { display: none; }
[data-choosing] button:focus { outline: 2px solid var(--blue); outline-offset: -2px; }
.group > button { width: 100%; box-sizing: border-box; color: var(--dim); font-size: 13px; }
.group > button i { flex: none; box-sizing: border-box; width: 8px; height: 8px; margin: 0 6px; border: solid;
  border-width: 0 2px 2px 0; transform: rotate(-45deg); transition: transform .2s; }
.group > [aria-expanded=true] i { transform: rotate(45deg); }
.group > [aria-expanded=false] + div { display: none; }
.group:has([aria-current]) > [aria-expanded=false] { color: inherit; font-weight: 600; }
.group > div { margin-top: 4px; }
body.wide .group > div button { padding-left: 21px; }
body:not(.wide) .group > button i { position: absolute; right: 1px; bottom: 4px; width: 6px; height: 6px; margin: 0; }
body:not(.wide) .group > [aria-expanded=true] + div { background: var(--bg); border-radius: 6px; }
.version { margin: 0; padding: 9px; width: 175px; color: var(--dim); font-size: 12px; }
nav button { position: relative; }
.badge { position: absolute; left: 22px; top: 2px; min-width: 16px; padding: 0 3px; box-sizing: border-box;
  border-radius: 8px; background: rgb(180 35 24); color: white; font-size: 11px; line-height: 16px;
  text-align: center; }
.badge:empty { display: none; }
[data-new] { box-shadow: inset 4px 0 var(--blue); }
[data-new] h3::before { content: "New"; flex: none; align-self: center; margin-right: 8px; padding: 0 6px;
  border: 1px solid var(--blue); border-radius: 4px; font: 700 11px/16px system-ui, sans-serif; }
[data-new] h3 { justify-content: flex-start; }
[data-thing] { position: relative; }
[data-thing]:not([data-new]) > h3:first-child { padding-right: 96px; }
[data-thing] > button.unread:not(#a) { position: absolute; top: 12px; right: 14px; margin: 0; padding: 0 6px;
  font: 11px/16px system-ui, sans-serif; border: 1px solid var(--line); border-radius: 4px; color: var(--dim); }
button.unread::before { content: "Mark Unread"; }
[data-new] button.unread { display: none; }
.sample { margin: 0 0 14px; padding: 10px 14px; border: 1px dashed var(--needs); border-radius: 6px; }
.sample b { margin-right: 8px; color: var(--needs); }
[data-tab] [data-thing][aria-selected=true] { outline: 2px solid var(--ink); outline-offset: -2px; }
.troubles .bar { display: flex; flex-wrap: wrap; gap: 8px 12px; align-items: center; margin-bottom: 12px; }
.troubles .bar h2 { margin: 0 auto 0 0; padding: 0; border: 0; font-size: 16px; }
.troubles ul { margin: 0; padding: 0; list-style: none; }
.troubles li { margin-bottom: 8px; padding: 10px 12px; background: var(--card); border: 1px solid var(--line);
  border-left: 4px solid var(--failed); border-radius: 6px; overflow-wrap: anywhere; }
.row { display: flex; flex-wrap: wrap; gap: 8px 16px; align-items: center; flex: 1 1 100%; min-width: 0; }
.row > .field { flex: 1 1 320px; min-width: 0; }
.finished { overflow-x: auto; }
.finished td p { margin: 0; color: var(--dim); font-size: 13px; }
.recurring { margin: 0 -4px; padding: 0 4px; }
.recurring ul { margin: 0 0 16px; padding: 0; list-style: none; }
.recurring li { margin-bottom: 8px; padding: 10px 12px; background: var(--card); border: 1px solid var(--line);
  border-radius: 6px; overflow-wrap: anywhere; }
.recurring h3 { display: flex; justify-content: space-between; gap: 12px; margin: 0 0 4px; font-size: 14px; }
.recurring h3 > span { margin-left: auto; color: var(--dim); font-weight: normal; }
.recurring p { margin: 4px 0; white-space: pre-wrap; }
.recurring .calls { display: flex; flex-wrap: wrap; gap: 8px; }
.recurring li[aria-selected=true] { outline: 2px solid var(--ink); outline-offset: 2px;
  box-shadow: 0 6px 20px rgb(0 0 0 / .25); }
.recurring .note { color: var(--dim); font-size: 13px; }
.recurring code { font: 13px ui-monospace, monospace; }
.recurring code { padding: 0 4px; background: var(--bg); border-radius: 4px; }
.recurring .links { flex-wrap: nowrap; align-items: center; }
.recurring .links a { display: inline-flex; flex: none; align-items: center; gap: 8px; padding: 4px 8px;
  white-space: nowrap; }
.recurring .links span { min-width: 0; font-size: 13px; }
.skill { position: relative; display: inline-block; padding: 0 6px; border: 1px solid var(--line);
  border-radius: 999px; background: var(--bg); color: var(--ink); font-size: 12px; font-weight: normal;
  line-height: 1.5; white-space: nowrap; }
.skill::after { content: ", " attr(title); position: absolute; width: 1px; height: 1px; overflow: hidden;
  clip-path: inset(50%); }
.skills { display: flex; flex-wrap: wrap; gap: 6px; margin: 4px 0; }
.skills:empty { display: none; }
.editor .skills { margin: -6px 0 0; }
.editor form { display: grid; gap: 12px; }
.editor label, .editor fieldset { display: grid; gap: 4px; min-width: 0; margin: 0; padding: 0; border: 0; }
.editor input:not([type=checkbox]), .editor select, .editor textarea { box-sizing: border-box; width: 100%;
  max-width: none; min-width: 0; }
.editor textarea { resize: vertical; }
.editor legend { padding: 0; }
.editor input[type=checkbox] { margin: 0; }
.editor .line { display: flex; flex-wrap: wrap; gap: 6px 14px; align-items: center; }
.editor .line > input, .editor .line > select { width: auto; }
.editor .line > input[type=number] { width: 6em; }
.editor label.check { display: inline-flex; gap: 6px; align-items: center; white-space: nowrap; }
.editor .calls { display: flex; justify-content: flex-end; margin: 0; }
.editor [role=status] { margin: 0; color: var(--failed); }
.models .age { margin-right: auto; }
.finished .bar { display: flex; flex-wrap: wrap; gap: 8px 12px; align-items: center; margin-bottom: 12px; }
.finished .bar h2 { margin: 0; padding: 0; border: 0; font-size: 16px; }
.finished .count, .finished .age { color: var(--dim); }
.finished .when { margin-left: auto; }
.finished tbody tr[aria-selected=true] { background: var(--card); outline: 2px solid var(--ink); outline-offset: -2px; }
header { position: sticky; top: 0; z-index: 1; margin: -20px -20px 16px; padding: 12px 20px; background: var(--bg);
  border-bottom: 1px solid var(--line); align-items: center; }
header form { min-width: 0; display: flex; flex-wrap: wrap; gap: 8px 12px; align-items: center; }
select { max-width: 340px; min-width: 0; }
header p { min-width: 0; overflow-wrap: anywhere; }
.held { color: var(--dim); }
.lights { display: flex; gap: 14px; margin-left: auto; }
.lights a { display: flex; align-items: center; gap: 6px; text-decoration: none; }
.lights a::before { content: ""; width: 16px; height: 16px; border-radius: 50%; background: var(--dim); color: white;
  font-size: 11px; font-weight: 700; line-height: 16px; text-align: center; }
.lights [data-state=ok]::before { content: "\\2713"; background: rgb(26 127 55); }
.lights [data-state=bad]::before { content: "\\2715"; background: rgb(180 35 24); }
.lights [data-state=bad] { color: var(--failed); font-weight: 600; }
.health[data-late=yes] { color: var(--failed); font-weight: 600; }
summary { cursor: pointer; }
.issues { margin: 6px 0; padding-left: 18px; }
header details { position: relative; color: var(--failed); font-weight: 600; }
header details > div { position: absolute; top: 100%; left: 0; z-index: 2; width: min(420px, 80vw); padding: 10px 14px;
  background: var(--card); color: var(--ink); font-weight: normal; border: 1px solid var(--line); border-radius: 6px;
  box-shadow: 0 6px 20px rgb(0 0 0 / .25); }
@media (max-width: 700px) {
  body.wide { padding-left: 76px; }
  body.wide nav { box-shadow: 0 6px 20px rgb(0 0 0 / .25); }
  header details { position: static; }
  header details > div { left: 10px; right: 10px; width: auto; }
}
dialog { box-sizing: border-box; padding: 0; background: var(--card); color: var(--ink); border: 1px solid var(--line);
  border-radius: 10px; }
dialog::backdrop { background: rgb(0 0 0 / .5); }
dialog.drawer { inset: 0 0 0 auto; margin: 0; width: max(60vw, min(560px, 100vw)); height: 100dvh; max-width: none;
  max-height: none; border-width: 0 0 0 1px; border-radius: 0; transform: translateX(100%);
  transition: transform .25s, display .25s allow-discrete, overlay .25s allow-discrete; }
dialog.drawer[open] { display: flex; flex-direction: column; transform: none; }
@starting-style { dialog.drawer[open] { transform: translateX(100%); } }
@media (prefers-reduced-motion: reduce) { body, nav, dialog.drawer { transition: none; } }
dialog .bar { display: flex; flex-wrap: wrap; gap: 8px 12px; align-items: center; padding: 12px 18px;
  border-bottom: 1px solid var(--line); }
dialog .bar h2 { margin: 0 auto 0 0; padding: 0; border: 0; font-size: 16px; }
dialog form.bar { border-top: 1px solid var(--line); border-bottom: 0; }
dialog form.bar .field { flex: 1 1 100%; }
dialog form.bar textarea { resize: vertical; }
dialog .page { flex: 1; overflow: auto; padding: 12px 18px; }
dialog pre { margin: 0; font: inherit; white-space: pre-wrap; overflow-wrap: anywhere; }
dialog h2 { border: 0; font-size: 16px; }
.drawer > .bar:first-child { flex-wrap: nowrap; border-top: 4px solid var(--kind, var(--line)); }
.drawer .bar h2 { min-width: 0; overflow-wrap: anywhere; }
.drawer form.bar { padding: 12px 18px 16px; }
.drawer form [role=status] { flex: 1; min-width: 0; }
.drawer textarea:disabled { opacity: .7; cursor: not-allowed; }
.drawer [value=approve] { margin-left: auto; padding: 6px 18px; background: var(--green); border-color: var(--green);
  color: var(--card); font-weight: 600; }
.context { max-width: 860px; }
.context > .tag { color: var(--kind); font-size: 13px; font-weight: 600; }
.context h3 { margin: 22px 0 8px; font-size: 14px; }
.links { display: flex; flex-wrap: wrap; gap: 8px; margin: 12px 0 16px; }
.links:empty { display: none; }
.links a { padding: 4px 12px; border: 1px solid var(--line); border-radius: 999px; font-size: 13px;
  text-decoration: none; }
.links a:hover { border-color: var(--kind); }
.context details { margin-bottom: 8px; border: 1px solid var(--line); border-radius: 8px; }
.context summary { padding: 8px 12px; font-weight: 600; cursor: pointer; }
.context details > div { padding: 0 14px 12px; }
[data-md] { overflow-wrap: anywhere; }
[data-md][data-md] :is(p, ul, ol, blockquote, table, figure, .code) { margin: 0 0 8px; white-space: normal; }
[data-md] > :last-child { margin-bottom: 0; }
[data-md][data-md] :is(h1, h2, h3, h4, h5, h6) { margin: 12px 0 6px; padding: 0; border: 0; font-size: 14px; }
[data-md][data-md] h1 { font-size: 17px; }
[data-md][data-md] h2 { font-size: 15px; }
[data-md][data-md] > :first-child { margin-top: 0; }
[data-md] :is(ul, ol) { padding-left: 22px; }
[data-md] li.task { list-style: none; }
[data-md] li.task input { margin: 0 2px 0 -18px; }
[data-md][data-md] li > :is(p, ul, ol) { margin-bottom: 2px; }
[data-md] blockquote { padding: 0 0 0 10px; border-left: 3px solid var(--line); color: var(--dim); }
[data-md] hr { border: 0; border-top: 1px solid var(--line); }
[data-md] :is(code, pre), [data-md-inline] code { font: 13px ui-monospace, monospace; }
[data-md] :not(pre) > code, [data-md-inline] code { padding: 0 4px; background: var(--bg); border-radius: 4px; }
.turn [data-md] :not(pre) > code { background: var(--card); }
[data-md][data-md] pre { margin: 0; padding: 8px 10px; overflow-x: auto; white-space: pre; overflow-wrap: normal;
  background: var(--bg); border-radius: 0 0 6px 6px; }
[data-md] :is(.code, figure) { border: 1px solid var(--line); border-radius: 6px; }
.code-bar { display: flex; flex-wrap: wrap; gap: 4px 8px; align-items: center; justify-content: flex-end;
  padding: 3px 6px; border-bottom: 1px solid var(--line); font-size: 12px; color: var(--dim); }
.code-bar span { margin-right: auto; }
.code-bar button { padding: 1px 8px; font-size: 12px; }
[data-md] pre code .add { color: var(--green); }
[data-md] pre code .del { color: var(--failed); }
[data-md] pre code .at { color: var(--blue); }
[data-md] .wide { overflow-x: auto; margin: 0 0 8px; }
[data-md] .wide table { margin: 0; border-collapse: collapse; }
[data-md] :is(th, td) { padding: 4px 10px; border: 1px solid var(--line); overflow-wrap: normal; }
figure .drawing { overflow: auto; max-height: 70vh; }
figure .drawing:not(:empty) { padding: 8px; }
[data-md] figure .broken { margin: 0; padding: 6px 10px; color: var(--failed); }
dialog#large-diagram[open] { display: flex; flex-direction: column; width: 96vw; height: 92dvh; max-width: none;
  max-height: none; }
dialog#large-diagram svg { height: auto; }
.turn { margin: 0 8% 10px 0; padding: 8px 12px; background: var(--bg); border-radius: 8px; }
.turn[data-who^=You] { margin: 0 0 10px 8%; border-right: 3px solid var(--kind, var(--line)); }
.turn > p { display: flex; justify-content: space-between; gap: 12px; margin-bottom: 4px; font-size: 13px; }
.turn > p span { color: var(--dim); }
.turn:not(:has(> p)) { margin-top: -6px; }
.turn[data-who=Factory] { display: flex; gap: 8px; margin: 0 0 10px; padding: 0 12px; background: none;
  color: var(--dim); font-size: 13px; }
.turn[data-who=Factory] > p { display: contents; }
.turn[data-who=Factory] [data-md] { flex: 1; min-width: 0; order: 1; }
.turn[data-who=Factory] span { order: 2; }
.context .steps { margin: 0 0 10px; border: 0; color: var(--dim); font-size: 13px; }
.context .steps summary { display: flex; gap: 8px; padding: 0 12px; font-weight: normal; }
.context .steps summary::before { content: "\\25B8"; }
.context .steps[open] summary::before { content: "\\25BE"; }
.steps summary p { flex: 1; min-width: 0; margin: 0; overflow-wrap: anywhere; }
.steps ul { margin: 4px 0 0; padding: 0 12px 0 28px; list-style: none; }
.steps li { display: flex; gap: 10px; }
.context .steps li p { min-width: 0; margin: 0; }
.day { margin: 14px 0 10px; color: var(--dim); font-size: 12px; text-align: center; }
.x { padding: 0 10px; font-size: 22px; line-height: 1.4; }
.fixed { color: var(--green); }
.fixed::before { content: "Fixed: "; font-weight: 600; }
dialog.small { width: min(560px, 90vw); }
dialog#similar ul { display: grid; gap: 10px; margin: 0 0 14px; padding: 0; list-style: none; }
dialog#similar li { display: flex; flex-wrap: wrap; align-items: baseline; gap: 4px 10px; padding-bottom: 10px;
  border-bottom: 1px solid var(--line); overflow-wrap: anywhere; }
dialog#similar li span { flex: 1 1 200px; min-width: 0; }
dialog#similar small { color: var(--dim); }
dialog#similar .open { display: inline-flex; align-items: center; gap: 10px; margin-left: auto; padding: 4px 10px;
  border: 1px solid var(--line); border-radius: 6px; color: inherit; text-decoration: none; }
dialog#similar .why { overflow-wrap: anywhere; }
dialog#similar .calls { display: flex; justify-content: flex-end; margin: 0; }
table { width: 100%; border-collapse: collapse; }
th button { padding: 0; border: 0; background: none; font-weight: inherit; white-space: nowrap; }
th button::after { content: " \\2195"; color: var(--dim); }
th[aria-sort=ascending] button::after { content: " \\2191"; color: inherit; }
th[aria-sort=descending] button::after { content: " \\2193"; color: inherit; }
th, td { padding: 6px 10px; text-align: left; vertical-align: top; border-bottom: 1px solid var(--line); }
.claimed { display: inline-flex; align-items: center; gap: 8px; padding: 4px 12px; background: var(--card);
  border: 1px solid var(--line); border-radius: 999px; font-weight: 600; white-space: nowrap; text-decoration: none; }
.claimed:hover { border-color: var(--ink); }
.claimed i { display: inline-block; width: 9px; height: 9px; margin-right: 4px; border: 1.5px solid var(--blue);
  border-radius: 50%; }
.claimed i:last-child { margin-right: 0; }
.claimed i.on { background: var(--blue); }
.claimed[data-full=yes] { border-color: var(--needs); color: var(--needs); }
.claimed[data-full=yes] i { border-color: var(--needs); }
.claimed[data-full=yes] i.on { background: var(--needs); }
.held[data-full=yes] { color: var(--needs); font-weight: 600; }
.limits { display: flex; flex-wrap: wrap; gap: 4px 20px; flex-basis: 100%; font-size: 13px; }
.limits:empty { display: none; }
.limits span { color: var(--dim); }
meter { width: 120px; vertical-align: middle; }
input, button, select, textarea { font: inherit; color: inherit; background: var(--bg); border: 1px solid var(--dim);
  border-radius: 6px; padding: 6px 10px; }
select { appearance: none; padding-right: 34px; cursor: pointer; background-repeat: no-repeat;
  background-image: linear-gradient(45deg, transparent 50%, currentColor 50%),
    linear-gradient(135deg, currentColor 50%, transparent 50%);
  background-position: right 17px center, right 12px center; background-size: 5px 5px; }
button { cursor: pointer; }
button[data-label] { display: inline-flex; align-items: center; gap: 10px; }
[data-label]::after, [data-choosing] > div button:focus::after, kbd { flex: none; box-sizing: border-box;
  min-width: 20px; padding: 0 4px; border: 1px solid; border-radius: 4px; opacity: .65;
  font: 11px/16px system-ui, sans-serif; text-align: center; }
[data-label]::after { content: attr(data-label); margin-left: auto; }
[data-choosing] > div button:focus::after { content: "\\2191\\2193"; }
summary[data-label]::after { display: inline-block; margin-left: 8px; }
.x[data-label] { padding-right: 8px; }
body:not(.wide) nav button::after { display: none; }
.field { position: relative; display: block; }
.field > input, .field > textarea { display: block; box-sizing: border-box; width: 100%; padding-right: 38px; }
.field > kbd { position: absolute; top: 50%; right: 10px; transform: translateY(-50%); pointer-events: none; }
.field > textarea + kbd { top: 10px; transform: none; }
.field > :disabled + kbd { display: none; }
.field > select { padding-right: 56px; }
.field > select + kbd { right: 28px; }
article.open h3 button:focus-visible, dialog:focus-visible { outline: none; }
dialog#keys h3 { margin: 18px 0 8px; font-size: 14px; }
dialog#keys dl { grid-template-columns: 130px 1fr; margin-bottom: 8px; }
dialog#keys dt { white-space: normal; }
.small dl { display: grid; grid-template-columns: auto 1fr; gap: 8px 18px; margin: 0; }
.small dt { font-weight: 600; white-space: nowrap; }
.small dd { margin: 0; }
button[value=halt] { background: rgb(180 35 24); border-color: rgb(180 35 24); color: white; }
button:disabled { opacity: .5; cursor: default; }
article input:disabled { opacity: .7; cursor: not-allowed; }
:focus-visible { outline: 2px solid var(--kind, var(--needs)); outline-offset: 2px; }
article { cursor: pointer; }
article:hover { box-shadow: 0 2px 8px rgb(0 0 0 / .15); }
h3 button { padding: 0; border: 0; background: none; font-weight: inherit; text-align: left; min-width: 0;
  overflow-wrap: anywhere; }
article form { margin-top: 10px; padding-top: 10px; border-top: 1px solid var(--line); cursor: auto; }
article .calls { display: grid; grid-template-columns: 1fr 1fr; gap: 6px; margin-top: 8px; }
article .calls button { min-width: 0; padding: 5px 8px; border-color: var(--line); font-size: 13px; line-height: 1.3; }
article .calls button:hover { border-color: var(--kind); }
article .calls button[value=halt] { border-color: rgb(180 35 24); }
article .calls button:first-child:nth-last-child(odd) { grid-column: 1 / -1; }
article form [role=status] { margin: 8px 0 0; }
article input { box-sizing: border-box; width: 100%; font-size: 16px; }
article:not(.open) .more { display: none; }
article:not(.open) .body .stalled { -webkit-line-clamp: none; }
article:not(.open) .body p { display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 2; margin: 0;
  overflow: hidden; }
article.open { outline: 2px solid var(--ink); outline-offset: 2px; box-shadow: 0 6px 20px rgb(0 0 0 / .25); }
a { color: inherit; }
[hidden] { display: none !important; }
.practice-stripe { position: fixed; z-index: 5; inset: auto 0 0 0; margin: 0; padding: 4px; text-align: center;
  font-weight: 700; color: black; background: repeating-linear-gradient(45deg, gold 0 16px, khaki 16px 32px);
  pointer-events: none; }
body.practising { padding-bottom: 40px; border-top: 6px solid gold; }
body.practising .safe { display: none; }
body.practising nav { bottom: 30px; }
[role=status]:empty { display: none; }
"""

SCRIPT = """
const main = document.querySelector("main");
const bar = document.querySelector("#all");
const lights = document.querySelector("#lights");
const limits = document.querySelector("#limits");
const health = document.querySelector("#health");
const filter = document.querySelector("#filter");
const issues = document.querySelector("#issues");
const warning = document.querySelector("#warning");
const refused = document.querySelector("#refused");
const context = document.querySelector("#context");
const answer = context.querySelector("form");
const reply = answer.querySelector("textarea");
const done = document.querySelector("#done");
const side = document.querySelector("nav");
const troubles = document.querySelector("#troubles");
const ready = document.querySelector("#ready");
const held = ready.querySelector(".held");
const claimed = document.querySelector("#claimed"), atWork = document.querySelector("#at-work");
const DOTS = 12;
const models = document.querySelector("#models");
const recurring = document.querySelector("#recurring");
const PAGES = {board: main, ready, done, models, issues: troubles, recurring};
const everything = bar.querySelector("button");
const updated = document.querySelector("#updated");
const NAMES = {takeback: "Take Back", handoff: "Hand to the Factory", halt: "Halt", resume: "Resume",
  cleaned: "Cleaned Up", cleanup: "Clean Up", context: "View Full Context", release: "Release Claim"};
const HOT = {takeback: "Shift+T", handoff: "Shift+F", halt: "Shift+H", resume: "Shift+R",
  cleaned: "Shift+C", cleanup: "Shift+U", context: "V", release: "Shift+L"};
const ARROWS = {ArrowUp: [0, -1], ArrowDown: [0, 1], ArrowLeft: [-1, 0], ArrowRight: [1, 0]};
const SCROLL = {ArrowUp: -60, ArrowDown: 60, PageUp: -500, PageDown: 500};
const SURE = "Click Again to ";
const SIMILAR = "SIMILAR ";
const TYPING = "input, textarea, select";
const TICKS = "input[type=checkbox]";
const SURE_MS = 5000;
const cards = new Map();
const sending = new Set();
const columns = new Map();
let asked = 0;
let opened = null;
let place = [0, 0];
let bars = "";
const GOOD_NEWS_MS = 8000;
const NOT_LISTED = "The list could not be refreshed: ";
const fading = new Map();
let known = [];
let needsYou = 0;
let marking = 0;
let marks = 0;
let newsAsked = 0;
let queue = Promise.resolve();
const unreadRows = {};
const rowsPicked = {};
let ignored = new Set(JSON.parse(sessionStorage.getItem("ignored") ?? "[]"));
let read = "";
let renewing = false;
const LIST_SECONDS = 60;
const NUMBERS = {finished: "at", created: "at", priority: "rank"};

function make(tag, fields = {}, ...inside) {
  const node = Object.assign(document.createElement(tag), fields);
  node.append(...inside);
  return node;
}

function inlineMd(tag, source) {
  const node = make(tag);
  node.dataset.mdInline = source;
  return node;
}

function blockMd(tag, source, fields = {}) {
  const node = make(tag, fields);
  node.dataset.md = source;
  return node;
}

function set(node, name, value) {
  if (node[name] !== value) node[name] = value;
}

function sure(button, what) {
  const asked = SURE + what, name = button.textContent;
  if (name === asked) {
    button.blur();
    return true;
  }
  const reset = () => { if (button.textContent === asked) button.textContent = name; };
  button.textContent = asked;
  button.focus();
  button.addEventListener("blur", reset, {once: true});
  setTimeout(reset, SURE_MS);
  return false;
}

function popUp(box) {
  box.showModal();
  box.focus();
}

function addHot(button, hot) {
  button.dataset.hot = hot;
  button.dataset.label = hot.replace("Shift+", "\\u21e7");
  button.setAttribute("aria-keyshortcuts", hot);
  if (button.title) button.title += ` (${hot})`;
}

function say(form, text, good) {
  const status = form.querySelector("[role=status]");
  clearTimeout(fading.get(form));
  status.textContent = text;
  if (good && !text.includes(" But ") && !text.includes(" But: ")) {
    fading.set(form, setTimeout(() => { status.textContent = ""; }, GOOD_NEWS_MS));
  }
}

async function call(form, key, line, heard = () => {}) {
  const buttons = [...form.querySelectorAll("button")];
  say(form, "Working on it...");
  for (const button of buttons) button.disabled = true;
  let sent = false, said = "";
  try {
    const reply = await fetch("", {method: "POST", body: new URLSearchParams({key, line})});
    said = await reply.text();
    sent = reply.ok;
  } catch {
    said = "The board has stopped. This wasn't sent.";
  }
  if (sent && said.startsWith(SIMILAR)) {
    for (const button of buttons) button.disabled = false;
    say(form, "");
    const choice = await pickSimilar(JSON.parse(said.slice(SIMILAR.length, said.lastIndexOf("}") + 1)));
    if (!choice) {
      say(form, "Nothing was made.");
      return false;
    }
    const [verb] = line.split(" ", 1), request = JSON.parse(line.slice(verb.length));
    return call(form, key, `${verb} ${JSON.stringify({...request, ...choice})}`, heard);
  }
  heard(said);
  say(form, said, sent);
  if (sent && line === "release claim") say(bar, said, true);
  for (const button of buttons) button.disabled = false;
  await refresh();
  return sent;
}

function pickSimilar({tickets, failed}) {
  const box = document.querySelector("#similar"), list = box.querySelector("ul");
  box.querySelector("h2").textContent = failed ? "Couldn't Check for a Ticket" : "A Ticket May Already Exist";
  box.querySelector(".why").textContent = failed
    ? `The ticket tool couldn't be searched: ${failed}. You can still make the ticket.`
    : "These open tickets look like the same problem. Nothing is made until you pick.";
  let choice = null;
  const pick = (given) => { choice = given; box.close(); };
  list.replaceChildren(...tickets.map((ticket, at) => {
    const open = ticket.url
      ? make("a", {href: ticket.url, target: "_blank", rel: "noreferrer", textContent: "Open This One"})
      : make("button", {type: "button", textContent: "Use This One"});
    open.className = "open";
    addHot(open, String(at + 1));
    open.addEventListener("click", () => setTimeout(() => pick({use: ticket.key})));
    return make("li", {}, make("b", {textContent: ticket.key}), make("span", {textContent: ticket.title}),
      make("small", {textContent: ticket.status}), open);
  }));
  const anyway = box.querySelector(".anyway");
  anyway.textContent = failed ? "Make Ticket Anyway" : "Make New One Anyway";
  anyway.onclick = () => pick({anyway: true});
  document.body.append(box);
  popUp(box);
  return new Promise((done) => box.addEventListener("close", () => done(choice), {once: true}));
}

async function once(form, send) {
  if (sending.has(form)) return;
  sending.add(form);
  try {
    await send();
  } finally {
    sending.delete(form);
  }
}

function makeCard(key) {
  const toggle = make("button", {type: "button", ariaExpanded: "false"});
  const age = make("span");
  const body = make("div", {className: "body"});
  const input = make("input", {name: "line", autocomplete: "off", enterKeyHint: "send",
    ariaLabel: `Message or command for ${key}`});
  input.dataset.hot = "M";
  const calls = make("div", {className: "calls"});
  const status = make("p");
  status.setAttribute("role", "status");
  const field = make("span", {className: "field"}, input, make("kbd", {textContent: "M"}));
  const form = make("form", {hidden: true}, field, calls, status);
  const node = make("article", {}, make("h3", {}, toggle, age), body, form);

  const rest = () => toggle.focus({preventScroll: true});
  function show(open) {
    if (open && opened && opened !== show) opened(false);
    opened = open ? show : null;
    form.hidden = !open;
    node.classList.toggle("open", open);
    toggle.ariaExpanded = String(open);
    if (open) rest();
  }
  node.addEventListener("click", (event) => {
    if (!form.contains(event.target) && !event.target.closest("a") && !String(getSelection())) show(true);
  });
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const line = input.value;
    if (!line.trim()) return;
    await once(form, async () => {
      if (await call(form, key, line) && input.value === line) input.value = "";
    });
    if (document.activeElement === document.body) rest();
  });

  let shown = "";
  let offered = null;
  function update(fresh) {
    set(toggle, "textContent", fresh.querySelector("h3").firstChild.data);
    set(age, "textContent", fresh.querySelector("h3 span").textContent);
    set(node.dataset, "kind", fresh.dataset.kind);
    node.toggleAttribute("data-stalled", fresh.hasAttribute("data-stalled"));
    const text = fresh.querySelector(".body").innerHTML;
    if (text !== shown) body.innerHTML = shown = text;
    const typing = document.activeElement === input;
    set(input, "placeholder", fresh.dataset.closed || "Message its agent");
    set(input, "disabled", Boolean(fresh.dataset.closed));
    if (typing && input.disabled) rest();
    if (fresh.dataset.calls === offered) return;
    offered = fresh.dataset.calls;
    calls.replaceChildren(...offered.split(" ").filter(Boolean).map((name) => {
      const button = make("button", {type: "button", value: name, textContent: NAMES[name]});
      addHot(button, HOT[name]);
      button.addEventListener("click", async () => {
        if (name === "context") return openContext(key);
        if (name === "release" && !sure(button, "Release")) return;
        if (name === "cleanup" && !sure(button, "Clean Up")) return;
        await call(form, key, name === "release" ? "release claim" : name);
        rest();
      });
      return button;
    }));
  }
  return {node, update, open: () => show(true), close: () => form.hidden || show(false)};
}

function makeColumn(fresh) {
  const head = make("h2"), list = make("div"), legend = document.adoptNode(fresh.querySelector(".legend"));
  const none = make("p", {className: "none", textContent: "Nothing here"});
  main.append(make("section", {}, head, legend, list, none));
  return {head, list, none};
}

function draw(fresh) {
  const focused = document.activeElement;
  const spot = [focused.selectionStart, focused.selectionEnd];
  const keys = new Set([...fresh.querySelectorAll("article")].map((article) => article.dataset.key));
  for (const [key, card] of cards) {
    if (!keys.has(key)) {
      card.close();
      card.node.remove();
      cards.delete(key);
    }
  }
  for (const section of fresh.querySelectorAll("section")) {
    const name = section.dataset.column;
    if (!columns.has(name)) columns.set(name, makeColumn(section));
    const {head, list, none} = columns.get(name);
    const articles = [...section.querySelectorAll("article")];
    set(head.dataset, "name", name);
    articles.forEach((article, i) => {
      const key = article.dataset.key;
      if (!cards.has(key)) cards.set(key, makeCard(key));
      const card = cards.get(key);
      card.update(article);
      if (list.children[i] !== card.node) list.insertBefore(card.node, list.children[i] ?? null);
    });
  }
  applyFilter();
  if (focused !== document.activeElement && focused.isConnected) {
    focused.focus({preventScroll: true});
    if (spot[0] != null) focused.setSelectionRange(...spot);
  }
  const halted = fresh.dataset.halted === "yes";
  if (!everything.textContent.startsWith(SURE)) {
    set(everything, "value", halted ? "resume" : "halt");
    set(everything, "textContent", halted ? "Resume All Tickets" : "Halt All Tickets");
  }
  set(updated, "textContent", `Updated ${fresh.dataset.updated}`);
}

function drawTroubles() {
  const words = filter.value.toLowerCase().split(/\\s+/).filter(Boolean);
  const all = [...issues.querySelectorAll("li")];
  const shown = all.filter((one) => words.every((word) => one.textContent.toLowerCase().includes(word)));
  const list = troubles.querySelector("ul"), none = troubles.querySelector(".none");
  const next = make("ul", {}, ...shown.map((one) => one.cloneNode(true)));
  if (list.innerHTML !== next.innerHTML) list.replaceChildren(...next.children);
  set(none, "hidden", shown.length > 0);
  set(none, "textContent", all.length ? "Nothing here matches" : "Nothing needs fixing.");
  drawBadges();
}

function drawBadges() {
  const counts = {issues: issues.querySelectorAll("li").length, board: needsYou};
  for (const [name, rows] of Object.entries(unreadRows)) counts[name] = rows.size;
  const number = (button) => counts[button.dataset.page] ?? 0;
  for (const badge of side.querySelectorAll(".badge")) {
    const button = badge.parentElement;
    const inside = button.dataset.page ? [button]
      : [...button.parentElement.querySelectorAll("[data-page]")];
    const total = inside.reduce((sum, one) => sum + number(one), 0);
    set(badge, "textContent", total ? String(total) : "");
  }
}

const selectedRow = (page) => page.querySelector("[data-thing][aria-selected=true]");

function selectRow(page, row) {
  rowsPicked[page.id] = row?.dataset.thing;
  for (const one of page.querySelectorAll("[data-thing]")) one.setAttribute("aria-selected", String(one === row));
}

function drawRows(page) {
  const unread = unreadRows[page.id];
  if (!unread) return;
  for (const row of page.querySelectorAll("[data-thing]")) {
    row.toggleAttribute("data-new", unread.has(row.dataset.thing));
    if (!row.querySelector("button.unread")) {
      row.append(make("button", {type: "button", className: "unread", ariaLabel: "Mark Unread"}));
    }
    if (row.dataset.thing === rowsPicked[page.id] && row !== selectedRow(page) && page.id !== "recurring"
      && page.id !== "fixes") row.setAttribute("aria-selected", "true");
  }
  const row = selectedRow(page), one = page.querySelector("[data-read]");
  if (!one) return;
  set(one, "disabled", !row);
  set(one, "textContent", !row || row.hasAttribute("data-new") ? "Mark Read" : "Mark Unread");
  set(page.querySelector("[data-read-all]"), "disabled", !unread.size);
}

function drawNews() {
  drawBadges();
  for (const name of Object.keys(unreadRows)) drawRows(PAGES[name]);
}

async function loadNews() {
  const before = marks, turn = ++newsAsked;
  const text = await look("unread");
  if (text === null || turn !== newsAsked || marking || marks !== before) return;
  for (const [name, rows] of Object.entries(JSON.parse(text))) if (name in PAGES) unreadRows[name] = new Set(rows);
  drawNews();
}

function markRows(name, rows, read) {
  if (!rows.length) return;
  for (const row of rows) unreadRows[name]?.[read ? "delete" : "add"](row);
  marks++;
  marking++;
  drawNews();
  const line = `seen ${JSON.stringify({page: name, rows, read})}`;
  queue = queue.then(async () => {
    try {
      const reply = await fetch("", {method: "POST", body: new URLSearchParams({key: "", line})});
      if (!reply.ok) say(PAGES[name], await reply.text());
    } catch {
      say(PAGES[name], "The board has stopped. This wasn't sent.");
    }
    marking--;
  });
}

function onRowClick(event) {
  const page = event.target.closest?.("[data-tab], #recurring");
  if (!page) return;
  const button = event.target.closest("[data-read], [data-read-all]");
  if (button) {
    const row = selectedRow(page);
    if (button.matches("[data-read-all]")) markRows(page.id, [...unreadRows[page.id] ?? []], true);
    else if (row) markRows(page.id, [row.dataset.thing], row.hasAttribute("data-new"));
    return;
  }
  const row = event.target.closest("[data-thing]");
  if (!row) return;
  if (event.target.closest("button.unread")) {
    event.stopPropagation();
    return markRows(page.id, [row.dataset.thing], false);
  }
  if (page.id !== "recurring" && page.id !== "fixes") selectRow(page, row);
  if (row.hasAttribute("data-new")) markRows(page.id, [row.dataset.thing], true);
}

/* Recurring Tasks and Suggested Fixes move their own selection. */
function stepRows(page, event) {
  const by = {ArrowUp: -1, ArrowDown: 1}[event.key];
  if (!by || event.shiftKey || page.id === "fixes") return false;
  const rows = [...page.querySelectorAll("[data-thing]")].filter((row) => !row.hidden);
  if (!rows.length) return false;
  const at = rows.indexOf(selectedRow(page)), next = at < 0 ? rows[0] : rows[at + by];
  event.preventDefault();
  if (next) {
    selectRow(page, next);
    bringIntoView(next);
  }
  return true;
}

function applyFilter() {
  for (const table of tables) table.draw();
  drawTroubles();
  const words = filter.value.toLowerCase().split(/\\s+/).filter(Boolean);
  for (const {head, list, none} of columns.values()) {
    const all = [...list.children];
    for (const node of all) {
      const text = `${node.querySelector("h3").textContent} ${node.querySelector(".body").textContent}`.toLowerCase();
      set(node, "hidden", !words.every((word) => text.includes(word)));
    }
    const shown = all.filter((node) => !node.hidden).length;
    const name = head.dataset.name;
    set(head, "textContent", words.length ? `${name} (${shown} of ${all.length})` : `${name} (${all.length})`);
    set(none, "hidden", shown > 0);
    set(none, "textContent", words.length && all.length ? "Nothing here matches" : "Nothing here");
  }
}

function ignore() {
  ignored = new Set(known);
  sessionStorage.setItem("ignored", JSON.stringify(known));
}

function drawIssues(fresh) {
  const list = fresh.querySelector(".issues");
  known = [...list.children].map((one) => one.dataset.text);
  const current = issues.querySelector(".issues");
  if (current.innerHTML !== list.innerHTML) current.innerHTML = list.innerHTML;
  const noticed = warning.querySelector(".issues"), next = list.cloneNode(true);
  for (const one of warning.open ? noticed.children : []) {
    if (known.includes(one.dataset.text)) continue;
    const gone = one.cloneNode(true);
    gone.className = "fixed";
    next.append(gone);
  }
  if (noticed.innerHTML !== next.innerHTML) noticed.innerHTML = next.innerHTML;
  set(warning.querySelector("h2"), "textContent", known.length ? "Something Needs Fixing" : "Everything Is Fixed");
  set(issues, "hidden", !known.length);
  set(issues.querySelector("summary"), "textContent", known.length === 1 ? "1 Issue" : `${known.length} Issues`);
  ignored = new Set([...ignored].filter((text) => known.includes(text)));
  if (known.some((text) => !ignored.has(text)) && !document.querySelector("dialog[open]")
      && !document.body.classList.contains("practising")
      && !document.activeElement.matches(TYPING)) popUp(warning);
}

async function look(place) {
  try {
    const reply = await fetch(place);
    return reply.ok ? await reply.text() : null;
  } catch {
    return null;
  }
}

function fill(old, fresh) {
  const said = (node) => [...node.children].map((part) => part.dataset.md ?? part.textContent).join("\\n");
  const same = (node) => node.classList?.contains("turn") ? said(node) : node.dataset?.mermaid ?? "";
  const kind = (node) => `${node.nodeName} ${node.dataset?.key ?? same(node)}`;
  const had = new Map();
  for (const node of old.childNodes) had.set(kind(node), [...had.get(kind(node)) ?? [], node]);
  const next = [...fresh.childNodes].map((node) => [node, had.get(kind(node))?.shift()]);
  for (const gone of had.values()) gone.forEach((node) => node.remove());
  next.forEach(([node, same], i) => {
    if (same) patch(same, node);
    if (old.childNodes[i] !== (same ?? node)) old.insertBefore(same ?? node, old.childNodes[i] ?? null);
  });
}

function patch(old, fresh) {
  if (old.isEqualNode(fresh)) return;
  if (old.nodeType !== Node.ELEMENT_NODE) {
    const grew = old.nodeType === Node.TEXT_NODE && fresh.nodeValue.startsWith(old.nodeValue);
    if (grew) old.appendData(fresh.nodeValue.slice(old.length));
    else old.nodeValue = fresh.nodeValue;
    return;
  }
  if (old.dataset.mermaid !== undefined) return;
  for (const {name} of [...old.attributes]) if (name !== "open" && !fresh.hasAttribute(name)) old.removeAttribute(name);
  for (const {name, value} of fresh.attributes) {
    if (name !== "open" && old.getAttribute(name) !== value) old.setAttribute(name, value);
  }
  if (old.matches("[data-md], [data-md-inline]")) drawMarkdown(old);
  else fill(old, fresh);
}

async function drawContext() {
  const key = context.dataset.key;
  const text = await look(`context/${key}`);
  if (key !== context.dataset.key || !context.open || text === read) return;
  if (text === null && read) return;
  const page = context.querySelector(".page");
  const atEnd = read && page.scrollHeight - page.scrollTop - page.clientHeight < 40;
  read = text;
  const fresh = document.createElement("template");
  fresh.innerHTML = text ?? "<p>There is nothing to show for this ticket.</p>";
  fill(page, document.importNode(fresh.content, true));
  drawAll(page);
  if (atEnd) page.scrollTop = page.scrollHeight;
  const about = page.querySelector(".context")?.dataset ?? {closed: "There is no agent to message."};
  set(context.dataset, "kind", about.kind ?? "");
  set(context.querySelector(".bar h2"), "textContent", about.heading ?? key);
  set(answer.querySelector("[value=approve]"), "hidden", about.approve !== "yes");
  for (const field of answer.querySelectorAll("textarea, button")) field.disabled = Boolean(about.closed);
  set(reply, "placeholder", about.closed || "Reply to its agent. Enter sends, Shift+Enter starts a new line");
}

async function openContext(key) {
  context.dataset.key = key;
  read = "";
  say(answer, "");
  reply.value = "";
  context.querySelector(".bar h2").textContent = key;
  context.querySelector(".page").textContent = "Loading...";
  popUp(context);
  await drawContext();
  const page = context.querySelector(".page");
  page.scrollTop = answer.querySelector("[value=approve]").hidden ? page.scrollHeight : 0;
}

function makeTable(page, view, start, orders) {
  const heads = [...page.querySelectorAll("th")], body = page.querySelector("tbody");
  const menu = page.querySelector("[aria-label=Order]"), days = page.querySelector("[aria-label=When]");
  const repos = page.querySelector("[data-match=repo]");
  let order = orders[start], listed = null, chosen = "", last = 0;
  const keyOf = (row) => row.children[1].textContent;
  const visible = () => [...body.children].filter((row) => !row.hidden);
  const selected = () => visible().find((row) => keyOf(row) === chosen);

  function mark() {
    for (const row of body.children) row.ariaSelected = String(keyOf(row) === chosen);
  }

  function select(row) {
    if (!row) return false;
    chosen = keyOf(row);
    last = visible().indexOf(row);
    mark();
    document.activeElement.blur();
    bringIntoView(row);
    return true;
  }

  function step(by) {
    const rows = visible(), at = rows.indexOf(selected());
    return select(at < 0 ? rows[Math.min(last, rows.length - 1)] : rows[at + by]);
  }

  function sortBy(by) {
    const sortable = heads.filter((head) => head.dataset.column);
    const at = sortable.findIndex((head) => head.dataset.column === order[0]);
    sortable[(at + by) % sortable.length].querySelector("button").click();
  }

  function onTableKey(event) {
    const hot = hotName(event), once = !event.repeat;
    if (hot === "ARROWUP" || hot === "ARROWDOWN") {
      if (step(hot === "ARROWUP" ? -1 : 1)) event.preventDefault();
      return true;
    }
    if (hot === "ENTER" && !event.target.closest("a, button, summary")) {
      if (once) selected()?.children[1].querySelector("a")?.click();
    } else if (hot === "Shift+C") {
      if (once) selected()?.querySelector("[data-claim]")?.click();
    } else if (hot === "S") {
      if (once) sortBy(1);
    } else if (hot === "D") {
      if (once) sortBy(0);
    } else return false;
    event.preventDefault();
    return true;
  }

  function draw() {
    const words = filter.value.toLowerCase().split(/\\s+/).filter(Boolean);
    const matches = [...page.querySelectorAll("[data-match]")].filter((one) => one.value);
    const rows = [...body.children];
    const since = days.value ? Date.now() / 1000 - days.value * 86400 : 0;
    for (const row of rows) {
      const text = row.textContent.toLowerCase();
      row.hidden = row.dataset.at < since || !words.every((word) => text.includes(word))
        || !matches.every((one) => row.dataset[one.dataset.match].split("|").includes(one.value));
    }
    const [column, way] = order, number = NUMBERS[column];
    const place = heads.findIndex((head) => head.dataset.column === column);
    const textOf = (row) => row.children[place].textContent;
    const compare = (a, b) => number ? a.dataset[number] - b.dataset[number]
      : textOf(a).localeCompare(textOf(b), undefined, {numeric: true});
    const sorted = [...rows].sort((a, b) => way * compare(a, b) || a.dataset.place - b.dataset.place);
    if (sorted.some((row, i) => row !== rows[i])) body.append(...sorted);
    for (const head of heads) {
      if (!head.dataset.column) continue;
      head.ariaSort = head.dataset.column !== column ? "none" : way > 0 ? "ascending" : "descending";
    }
    menu.value = Object.keys(orders).find((name) => String(orders[name]) === String(order)) ?? "";
    for (const button of body.querySelectorAll("[data-claim]")) {
      set(button, "disabled", held.dataset.full === "yes" || Boolean(button.dataset.waits));
    }
    const shown = rows.filter((row) => !row.hidden).length;
    set(page.querySelector(".count"), "textContent", `${shown} of ${rows.length} tickets`);
    mark();
  }

  async function load() {
    const text = await look(view);
    if (text === null || text === listed) return;
    listed = text;
    const fresh = new DOMParser().parseFromString(text, "text/html"), picked = repos.value;
    page.dataset.at = fresh.querySelector("table").dataset.at ?? 0;
    body.replaceChildren(...fresh.querySelectorAll("tr"));
    [...body.children].forEach((row, i) => { row.dataset.place = i; });
    for (const button of body.querySelectorAll("[data-claim]")) addHot(button, "Shift+C");
    if (![...body.children].some((row) => keyOf(row) === chosen)) chosen = "";
    const names = new Set([...body.children].flatMap((row) => row.dataset.repo.split("|")).filter(Boolean));
    repos.replaceChildren(repos.options[0], ...[...names].sort().map((name) => new Option(name)));
    repos.value = names.has(picked) ? picked : "";
    draw();
  }

  page.addEventListener("input", (event) => {
    if (event.target === menu) order = orders[menu.value];
    draw();
  });
  for (const head of heads) {
    head.querySelector("button")?.addEventListener("click", () => {
      const {column} = head.dataset;
      order = [column, order[0] === column ? -order[1] : NUMBERS[column] === "at" ? -1 : 1];
      draw();
    });
  }
  return {page, draw, load, onKey: onTableKey, unselect: () => { chosen = ""; mark(); },
    first: () => select(visible()[0])};
}

function makeModels() {
  const table = models.querySelector("table"), none = models.querySelector(".none");
  let listed = null, sorted = "", way = 1;
  const names = () => [...table.querySelectorAll("th")].map((head) => head.textContent);

  function draw() {
    const words = filter.value.toLowerCase().split(/\\s+/).filter(Boolean);
    const rows = [...table.querySelectorAll("tbody tr")];
    const place = names().indexOf(sorted);
    const value = (row) => row.children[place].dataset.sort;
    const compare = (a, b) => place < 0 ? a.dataset.place - b.dataset.place
      : value(a).localeCompare(value(b), undefined, {numeric: true});
    for (const row of rows) {
      const text = row.textContent.toLowerCase();
      row.hidden = !words.every((word) => text.includes(word));
    }
    table.tBodies[0]?.append(...rows.sort((a, b) => way * compare(a, b) || a.dataset.place - b.dataset.place));
    [...table.querySelectorAll("th")].forEach((head, i) => {
      head.ariaSort = i !== place ? "none" : way > 0 ? "ascending" : "descending";
    });
    const shown = rows.filter((row) => !row.hidden).length;
    set(models.querySelector(".count"), "textContent", rows.length ? `${shown} of ${rows.length} models` : "");
    set(table, "hidden", !shown);
    set(none, "hidden", shown > 0);
    set(none, "textContent", rows.length ? "Nothing here matches" : listed === null ? "Loading..."
      : "No models are known yet. Import Models on Settings asks your tool for them.");
  }

  async function load() {
    const text = await look("models");
    if (text === null || text === listed) return;
    listed = text;
    const fresh = new DOMParser().parseFromString(text, "text/html").querySelector("table");
    const heads = [...fresh.querySelectorAll("th")], rows = fresh.querySelectorAll("tbody tr");
    rows.forEach((row, i) => { row.dataset.place = i; });
    models.querySelector(".age").textContent = rows.length ? fresh.dataset.asked : "";
    const focused = [...table.querySelectorAll("th button")].indexOf(document.activeElement);
    table.replaceChildren(...fresh.children);
    heads[focused]?.querySelector("button").focus({preventScroll: true});
    draw();
  }

  table.addEventListener("click", (event) => {
    const head = event.target.closest("th");
    if (!head) return;
    way = head.textContent === sorted ? -way : 1;
    sorted = head.textContent;
    draw();
  });

  function onModelsKey(event) {
    const hot = hotName(event);
    if (hot !== "S" && hot !== "D") return false;
    event.preventDefault();
    if (event.repeat) return true;
    if (hot === "D") way = -way;
    else {
      const columns = names();
      sorted = columns[(columns.indexOf(sorted) + 1) % columns.length] ?? "";
      way = 1;
    }
    draw();
    return true;
  }

  return {page: models, draw, load, onKey: onModelsKey};
}

function makeRecurring() {
  const found = recurring.querySelector(".found"), bar = recurring.querySelector(".bar");
  const task = document.querySelector("#task"), reword = document.querySelector("#reword");
  const fields = task.querySelector("form").elements, all = task.querySelector("[data-all]");
  const boxes = () => [...task.querySelectorAll("[name=repos]")];
  let listed = null, chosen = "", last = 0;
  const keyOf = (row) => row.dataset.item ? `item ${row.dataset.item}` : `task ${row.dataset.task}`;
  const rows = () => [...found.querySelectorAll("li[data-item], li[data-task]")].filter((row) => !row.hidden);
  const selected = () => rows().find((row) => keyOf(row) === chosen);

  function mark() {
    for (const row of found.querySelectorAll("li[data-item], li[data-task]")) {
      row.ariaSelected = String(keyOf(row) === chosen);
    }
  }

  function select(row) {
    if (!row) return false;
    chosen = keyOf(row);
    last = rows().indexOf(row);
    mark();
    row.tabIndex = -1;
    row.focus({preventScroll: true});
    row.blur();
    bringIntoView(row);
    return true;
  }

  function step(by) {
    const shown = rows(), at = shown.indexOf(selected());
    return select(at < 0 ? shown[Math.min(last, shown.length - 1)] : shown[at + by]);
  }

  function onRecurringKey(event) {
    const hot = hotName(event);
    if (hot === "ARROWUP" || hot === "ARROWDOWN") {
      if (step(hot === "ARROWUP" ? -1 : 1)) event.preventDefault();
      return true;
    }
    return false;
  }

  function draw() {
    const words = filter.value.toLowerCase().split(/\\s+/).filter(Boolean);
    for (const row of found.querySelectorAll("li")) {
      row.hidden = !words.every((word) => searchText(row).toLowerCase().includes(word));
    }
    mark();
  }

  async function load() {
    const text = await look("recurring");
    if (text === null || text === listed || found.contains(document.activeElement)) return;
    listed = text;
    found.replaceChildren(...new DOMParser().parseFromString(text, "text/html").body.children);
    draw();
  }

  const under = task.querySelector(".skills"), kit = JSON.parse(under.dataset.skills);

  function skillsNamed(text) {
    if (!Object.keys(kit.skills).length) return [];
    const all = (pattern, within) => [...within.matchAll(new RegExp(pattern, "g"))];
    const allowed = kit.spans.flatMap((pattern) => all(pattern, text))
      .map((hit) => [hit.index, hit.index + hit[0].length]);
    for (const part of all(kit.list, text)) {
      for (const hit of all(kit.item, part[0])) {
        const end = part.index + hit.index + hit[0].length;
        allowed.push([end - hit[1].length, end]);
      }
    }
    const inside = (hit) => allowed.some(([from, to]) => from <= hit.index && hit.index + hit[0].length <= to);
    return [...new Set(all(kit.name, text).filter(inside).map((hit) => hit[1] ?? hit[2]))];
  }

  function skillsShown() {
    under.replaceChildren(...skillsNamed(fields.ask.value).map((name) =>
      make("span", {className: "skill", title: kit.skills[name], textContent: name})));
  }

  function kindShown() {
    for (const part of task.querySelectorAll("[data-kind]")) {
      part.hidden = part.disabled = part.dataset.kind !== fields.kind.value;
    }
  }

  function allShown() {
    all.checked = boxes().length > 0 && boxes().every((box) => box.checked);
  }

  function open(box, heading) {
    box.querySelector("h2").textContent = heading;
    say(box.querySelector("form"), "");
    popUp(box);
  }

  function openTask(given) {
    task.querySelector("form").reset();
    const repos = JSON.parse(found.firstElementChild?.dataset.repos ?? "[]");
    task.querySelector(".repos").replaceChildren(...repos.map((repo) => make("label", {className: "check"},
      make("input", {type: "checkbox", name: "repos", value: repo, checked: given?.repos.includes(repo)
        ?? repos.length === 1}), repo)));
    fields.id.value = given?.id ?? "";
    if (given) {
      for (const name of ["name", "ask", "output", "max_open"]) fields[name].value = given[name];
      const {kind, n, unit, days, at} = given.schedule;
      fields.kind.value = kind;
      if (kind === "every") [fields.n.value, fields.unit.value] = [n, unit];
      if (kind === "weekly") {
        fields.at.value = at;
        for (const day of task.querySelectorAll("[name=days]")) day.checked = days.includes(Number(day.value));
      }
    }
    kindShown();
    allShown();
    skillsShown();
    open(task, given ? "Edit Task" : "Add Task");
  }

  function openReword(given) {
    const inputs = reword.querySelector("form").elements;
    inputs.id.value = given.item;
    for (const name of ["title", "plan"]) inputs[name].value = given[name];
    open(reword, "Edit Suggestion");
  }

  const send = (form, request, heard) => call(form, "", `recur ${JSON.stringify(request)}`, heard);

  function save(box, request) {
    const form = box.querySelector("form");
    once(form, async () => {
      let said = "";
      if (await send(form, request(), (text) => { said = text; })) {
        box.close();
        say(bar, said, true);
      }
    });
  }

  function taskRequest() {
    const given = new FormData(task.querySelector("form"));
    const text = (name) => given.get(name) ?? "";
    const kind = text("kind");
    const schedule = kind === "every" ? {kind, n: text("n"), unit: text("unit")}
      : kind === "weekly" ? {kind, days: given.getAll("days").map(Number), at: text("at")} : {kind};
    const request = {name: text("name"), ask: text("ask"), repos: given.getAll("repos"), schedule,
      output: text("output"), max_open: text("max_open")};
    return text("id") ? {do: "edit", id: text("id"), ...request} : {do: "add", ...request};
  }

  function rewordRequest() {
    const {id, ...text} = Object.fromEntries(new FormData(reword.querySelector("form")));
    return {do: "reword", item: id, ...text};
  }

  found.addEventListener("click", (event) => {
    const row = event.target.closest("li[data-thing]");
    if (row && !event.target.closest("button, a")) select(row);
  });
  recurring.querySelector("[data-add]").addEventListener("click", () => openTask(null));
  found.addEventListener("click", (event) => {
    const button = event.target.closest("button");
    if (!button) return;
    if (button.dataset.edit || button.dataset.reword) {
      button.blur();
      if (button.dataset.edit) openTask(JSON.parse(button.dataset.edit));
      else openReword(JSON.parse(button.dataset.reword));
      return;
    }
    if (button.dataset.sure && !sure(button, button.dataset.sure)) return;
    button.blur();
    once(found, () => send(bar, JSON.parse(button.dataset.recur)));
  });
  fields.kind.addEventListener("change", kindShown);
  fields.ask.addEventListener("input", skillsShown);
  task.addEventListener("change", (event) => {
    if (event.target === all) {
      for (const box of boxes()) box.checked = all.checked;
    } else if (event.target.name === "repos") allShown();
  });
  for (const [box, request] of [[task, taskRequest],
    [reword, rewordRequest]]) {
    const form = box.querySelector("form");
    form.addEventListener("submit", (event) => {
      event.preventDefault();
      save(box, request);
    });
    form.addEventListener("keydown", (event) => {
      if (event.key !== "Enter" || !(event.ctrlKey || event.metaKey) || event.repeat) return;
      event.preventDefault();
      form.requestSubmit();
    });
  }
  return {page: recurring, draw, load, onKey: onRecurringKey, unselect: () => { chosen = ""; mark(); },
    first: () => select(rows()[0])};
}

const tables = [
  makeRecurring(),
  makeModels(),
  makeTable(ready, "ready", "priority",
    {priority: ["priority", 1], newest: ["created", -1], oldest: ["created", 1]}),
  makeTable(done, "done", "newest",
    {newest: ["finished", -1], oldest: ["finished", 1], priority: ["priority", 1]}),
];

function makePlain(page) {
  const found = page.querySelector(".found"), count = page.querySelector(".count");
  let listed = null;
  // A plug-in's page may draw itself, with no place for a view.
  if (!found) return {page, draw() {}, async load() {}, onKey() {}, unselect() {}};

  function draw() {
    const words = filter.value.toLowerCase().split(/\\s+/).filter(Boolean);
    const rows = [...found.querySelectorAll("[data-row]")];
    const matches = [...page.querySelectorAll("[data-match]")].filter((one) => one.value);
    for (const row of rows) {
      const text = searchText(row).toLowerCase();
      row.hidden = !words.every((word) => text.includes(word))
        || !matches.every((one) => row.dataset[one.dataset.match].split("|").includes(one.value));
    }
    set(count, "textContent", rows.length ? `${rows.filter((row) => !row.hidden).length} of ${rows.length}` : "");
  }

  async function load() {
    const text = await look(page.id);
    if (text === null || text === listed) return;
    found.innerHTML = listed = text;
    draw();
  }

  page.addEventListener("input", draw);
  return {page, draw, load, onKey: (event) => stepRows(page, event), unselect: () => selectRow(page, null)};
}

for (const page of document.querySelectorAll("[data-tab]")) {
  PAGES[page.id] = page;
  tables.push(makePlain(page));
}
/* tabs */

async function loadTables() {
  for (const table of tables) if (!table.page.hidden) await table.load();
  drawAge();
}

function drawAge() {
  const minutes = Math.floor((Date.now() / 1000 - ready.dataset.at) / 60);
  const age = minutes < 1 ? "Listed just now" : minutes < 60 ? `Listed ${minutes}m ago` : "Listed over an hour ago";
  set(ready.querySelector(".age"), "textContent", renewing ? "Refreshing..." : ready.dataset.at > 0 ? age : "");
}

async function renew(line) {
  if (renewing) return;
  renewing = true;
  drawAge();
  let problem = "";
  try {
    const reply = await fetch("", {method: "POST", body: new URLSearchParams({line})});
    const said = await reply.text();
    if (!reply.ok) problem = said.replace("Not done: ", "");
  } catch {
    problem = "The board has stopped.";
  }
  renewing = false;
  const old = ready.querySelector("[role=status]").textContent.startsWith(NOT_LISTED);
  if (problem || old) say(ready, problem && NOT_LISTED + problem);
  await refresh();
}

async function claimTicket(form, key) {
  let said = "";
  const sent = await call(form, "", `claim ${key}`, (text) => { said = text; });
  if (sent && !said.includes(" But: ")) return;
  const why = said.replace("Not done: ", "");
  refused.querySelector("h2").textContent = sent ? `${key} Was Claimed, With a Problem` : `${key} Was Not Claimed`;
  refused.querySelector(".why").textContent = why.charAt(0).toUpperCase() + why.slice(1);
  say(form, "");
  if (!refused.open) popUp(refused);
  await renew("ready --now");
}

async function showPage(moved) {
  const wanted = location.hash.slice(1), name = wanted in PAGES ? wanted : "board";
  for (const [other, page] of Object.entries(PAGES)) page.hidden = other !== name;
  for (const button of side.querySelectorAll("[data-page]")) {
    if (button.dataset.page !== name) {
      button.removeAttribute("aria-current");
      continue;
    }
    button.setAttribute("aria-current", "page");
    const group = button.closest(".group");
    if (group && moved) openOnly(group);
    document.querySelector("#keys h2").textContent = `Hot Keys on ${button.title.replace(/ \\(.*/, "")}`;
  }
  for (const part of document.querySelectorAll("#keys [data-for]")) {
    part.hidden = Boolean(part.dataset.for) && !part.dataset.for.split(" ").includes(name);
  }
  claimed.hidden = atWork.hidden = name !== "board";
  if (name === "board" && opened && !document.activeElement.closest("[data-choosing]")) opened(true);
  await loadTables();
  scrollTo(0, 0);
  if (name === "ready" && Date.now() / 1000 - ready.dataset.at > LIST_SECONDS) await renew("ready");
}

function fold(group, folded) {
  group.querySelector("[data-fold]").setAttribute("aria-expanded", String(!folded));
}

function unmark() {
  for (const one of [side, ...side.querySelectorAll("[data-choosing]")]) delete one.dataset.choosing;
}

function choose(button) {
  unmark();
  (button.closest(".group") ?? side).dataset.choosing = "yes";
  const {page} = button.dataset;
  if (page && page !== (location.hash.slice(1) || "board")) location.hash = page;
  button.focus();
  button.scrollIntoView({block: "nearest"});
}

function openOnly(wanted) {
  for (const group of side.querySelectorAll(".group")) {
    fold(group, group !== wanted);
  }
}

function walkTo(button, from) {
  const groups = [...side.querySelectorAll(".group")], inside = button.closest(".group");
  const left = from?.closest(".group");
  const open = (group) => group.querySelector("[data-fold]").getAttribute("aria-expanded") === "true";
  openOnly(inside ?? (left && open(left) ? left : groups.find(open)) ?? groups[0]);
  choose(button);
}

function walk(from, by) {
  const found = ".pages button:not([data-fold]), .foot button:not([data-fold]), nav > [data-keys]";
  const stops = [...side.querySelectorAll(found)];
  const at = stops.indexOf(from);
  const way = by > 0 ? Node.DOCUMENT_POSITION_FOLLOWING : Node.DOCUMENT_POSITION_PRECEDING;
  const beyond = stops.filter((one) => from.compareDocumentPosition(one) & way);
  walkTo((at < 0 ? beyond.at(by > 0 ? 0 : -1) : stops[at + by]) ?? from, from);
}

function sideKey(event) {
  const {key, target: at} = event;
  if (event.shiftKey) return false;
  if (key === "ArrowUp" || key === "ArrowDown") {
    walk(at, key === "ArrowDown" ? 1 : -1);
  } else if (key === "ArrowRight" || key === "Enter" && at.dataset.page
    || key === "Escape" && at.closest("[data-choosing]")) {
    if (key === "Enter") location.hash = at.dataset.page;
    unmark();
    at.blur();
  } else if (key !== "ArrowLeft") {
    return false;
  }
  event.preventDefault();
  return true;
}

/* The board's own columns and anything scrolled sideways take Left before the sidebar does. */
function goLeft(event) {
  if (!main.hidden) {
    const shown = ticketsShown();
    const from = main.querySelector("article.open") ?? event.target.closest("article");
    const x = shown.findIndex((list) => list.includes(from));
    if (shown.slice(0, Math.max(x, 0)).some((list) => list.length)) return move(-1, 0);
  }
  const around = [Object.values(PAGES).find((page) => !page.hidden)];
  for (let node = event.target; node; node = node.parentElement) around.push(node);
  const scrolled = around.find((node) => node.scrollLeft > 0);
  if (scrolled) return scrolled.scrollBy({left: -60});
  walkTo(side.querySelector("[aria-current=page]"));
}

function widen(wide) {
  const toggle = side.querySelector("[data-toggle]");
  document.body.classList.toggle("wide", wide);
  toggle.ariaExpanded = String(wide);
  toggle.title = `${wide ? "Collapse Sidebar" : "Expand Sidebar"} (${toggle.dataset.hot})`;
}

function drawCount(box, now, most, what) {
  const said = `${now} of ${most} ${what}`;
  if (box.textContent === said) return;
  const dots = Array.from({length: most <= DOTS ? most : 0}, (_, i) => make("i", {className: i < now ? "on" : ""}));
  box.replaceChildren(said, make("span", {}, ...dots));
}

function drawClaimed(now, most) {
  set(claimed.dataset, "full", now >= most ? "yes" : "");
  set(claimed, "title", now >= most ? "Finish one before claiming another" : "Open Up Next");
  drawCount(claimed, now, most, "Claimed");
}

function drawTop(fresh) {
  const seen = fresh.querySelector(".health");
  set(health, "textContent", seen.textContent);
  set(health.dataset, "late", seen.dataset.late);
  drawIssues(fresh);
  const left = fresh.querySelector(".limits").innerHTML;
  if (left !== bars) limits.innerHTML = bars = left;
  const count = fresh.querySelector(".held");
  set(held, "textContent", count.textContent);
  set(held.dataset, "full", count.dataset.full);
  drawClaimed(Number(count.dataset.held), Number(count.dataset.max));
  const working = fresh.querySelector(".working").dataset;
  drawCount(atWork, Number(working.now), Number(working.max), "Agents Working");
  const states = fresh.querySelector(".lights").innerHTML;
  if (lights.innerHTML !== states) lights.innerHTML = states;
}

function ticketsShown() {
  return [...columns.values()].map(({list}) => [...list.children].filter((node) => !node.hidden));
}

function bringIntoView(node) {
  const top = document.querySelector("header").offsetHeight + 12;
  document.documentElement.style.scrollPaddingTop = `${top}px`;
  node.scrollIntoView({block: "nearest"});
}

function selectAt(shown, x, y) {
  const row = Math.min(y, shown[x].length - 1), node = shown[x][row];
  place = [x, row];
  [...cards.values()].find((card) => card.node === node).open();
  bringIntoView(node);
}

function move(across, down) {
  const shown = ticketsShown();
  const from = main.querySelector("article.open") ?? document.activeElement.closest("article");
  const x = shown.findIndex((list) => list.includes(from));
  if (x < 0) {
    const near = shown[place[0]]?.length ? place[0] : shown.findIndex((list) => list.length);
    if (near >= 0) selectAt(shown, near, place[1]);
    return;
  }
  const y = shown[x].indexOf(from);
  let to = x + across;
  while (across && shown[to] && !shown[to].length) to += across;
  if (shown[to] && (across || shown[x][y + down])) selectAt(shown, to, y + down);
}

function hotName(event) {
  const letter = /^[a-z]$/i.test(event.key);
  return (letter && event.shiftKey ? "Shift+" : "") + event.key.toUpperCase();
}

function tableShown() {
  return tables.find((table) => table.onKey && !table.page.hidden);
}

function hotKey(event, box) {
  const hot = hotName(event);
  const card = main.hidden ? null : main.querySelector("article.open");
  const node = (box ? [box] : [card, tableShown()?.page, troubles, side, document.querySelector("header")])
    .flatMap((part) => part ? [...part.querySelectorAll("[data-hot]")] : [])
    .find((one) => one.dataset.hot === hot && one.getClientRects().length);
  if (!node) return;
  event.preventDefault();
  if (event.repeat) return;
  if (node.matches(`${TYPING}, summary`)) node.focus();
  if (!node.matches(TYPING)) node.click();
}

function escape(event, box) {
  const at = event.target;
  if (box) {
    if (at !== reply && !(box.matches(".editor") && at.matches(TYPING))) return;
    event.preventDefault();
    box.focus();
  } else if (issues.open) {
    issues.open = false;
  } else if (at.matches("select")) {
    at.blur();
  } else if (at !== filter && !main.hidden && opened) {
    opened(at.matches(TYPING));
  } else if (at !== filter) {
    tableShown()?.unselect?.();
  }
}

function onKey(event) {
  if (event.ctrlKey || event.metaKey || event.altKey || event.isComposing) return;
  const {key, target: at} = event, box = [...document.querySelectorAll("dialog[open]")].at(-1);
  if (!box && side.contains(at) && sideKey(event)) return;
  if (key === "Escape") return escape(event, box);
  const table = box ? null : tableShown();
  if (at === filter && (!main.hidden || table?.first) && (key === "ArrowDown" || key === "Enter")) {
    event.preventDefault();
    if (table) return table.first();
    const shown = ticketsShown(), first = shown.findIndex((list) => list.length);
    if (first >= 0) selectAt(shown, first, 0);
    return;
  }
  if (at.matches(TYPING) && !(key === "ArrowLeft" && at.matches(TICKS))) return;
  const plain = ["Enter", "Tab", "Shift", " "].includes(key);
  if (!plain && at.textContent.startsWith(SURE) && `Shift+${key.toUpperCase()}` !== at.dataset.hot) at.blur();
  if (table?.onKey(event) || plain) return;
  if (box === context && key in SCROLL) {
    event.preventDefault();
    context.querySelector(".page").scrollBy({top: SCROLL[key]});
  } else if (!box && key === "ArrowLeft" && !event.shiftKey) {
    event.preventDefault();
    goLeft(event);
  } else if (!box && !main.hidden && key in ARROWS) {
    event.preventDefault();
    move(...ARROWS[key]);
  } else {
    hotKey(event, box);
  }
}

function stale(turn) {
  if (turn === asked) set(updated, "textContent", "The board has stopped. What you see is old.");
}

async function refresh() {
  const turn = ++asked;
  try {
    const answer = await fetch("cards");
    const text = await answer.text();
    if (turn !== asked) return;
    if (!answer.ok) throw new Error(answer.status);
    const fresh = new DOMParser().parseFromString(text, "text/html");
    drawTop(fresh);
    draw(fresh.querySelector("main"));
    needsYou = fresh.querySelectorAll('section[data-column="Needs You"] article:not([data-kind=clean-up]), '
      + "article[data-stalled]").length;
    if (context.open) await drawContext();
    await loadTables();
    loadNews().catch(() => stale(turn));
  } catch {
    stale(turn);
  }
}

bar.addEventListener("submit", (event) => {
  event.preventDefault();
  if (sure(everything, everything.value === "halt" ? "Halt All" : "Resume All")) call(bar, "", everything.value);
});

for (const button of document.querySelectorAll("button[data-hot], summary[data-hot]")) addHot(button,
button.dataset.hot);
document.addEventListener("keydown", onKey);
side.querySelector("[data-keys]").addEventListener("click", () => popUp(document.querySelector("#keys")));
context.addEventListener("close", () => { if (opened) opened(true); });
filter.addEventListener("input", applyFilter);
filter.addEventListener("keydown", (event) => {
  if (event.key !== "Escape") return;
  filter.value = "";
  applyFilter();
});
warning.addEventListener("close", ignore);
for (const box of [warning, refused, ...document.querySelectorAll(".editor")]) {
  box.addEventListener("cancel", (event) => event.preventDefault());
  box.addEventListener("keydown", (event) => { if (event.key === "Escape") event.preventDefault(); });
}
for (const button of document.querySelectorAll("[data-check]")) {
  button.addEventListener("click", () => call(button.parentElement, "", "check"));
}
for (const button of document.querySelectorAll("[data-close]")) {
  button.addEventListener("click", () => button.closest("dialog").close());
}
for (const box of document.querySelectorAll("dialog")) {
  box.addEventListener("click", (event) => { if (event.target === box && !box.matches(".small")) box.close(); });
}
for (const button of side.querySelectorAll("[data-page]")) {
  button.addEventListener("click", (event) => {
    if (event.detail) choose(button);
    location.hash = button.dataset.page;
  });
}
side.addEventListener("pointerdown", unmark);
for (const group of side.querySelectorAll(".group")) {
  const button = group.querySelector("[data-fold]");
  fold(group, true);
  button.addEventListener("click", (event) => {
    const byHand = event.detail > 0 || document.activeElement === button;
    const shut = byHand && button.getAttribute("aria-expanded") === "true";
    fold(group, shut);
    if (!shut) choose(group.querySelector("[aria-current]") ?? group.querySelector(":scope > div button"));
  });
}
side.querySelector("[data-toggle]").addEventListener("click", () => {
  const wide = !document.body.classList.contains("wide");
  localStorage.setItem("wide", wide ? "yes" : "");
  widen(wide);
});
widen(localStorage.getItem("wide") === "yes");
window.addEventListener("hashchange", showPage);
showPage();
document.addEventListener("click", onRowClick, true);
for (const name of ["recurring", ...[...document.querySelectorAll("[data-tab]")].map((page) => page.id)]) {
  new MutationObserver(() => drawRows(PAGES[name]))
    .observe(PAGES[name], {subtree: true, childList: true, attributeFilter: ["aria-selected"]});
}
ready.addEventListener("click", (event) => {
  const key = event.target.dataset.claim;
  if (key) claimTicket(ready, key);
});
reply.addEventListener("keydown", (event) => {
  if (event.key !== "Enter" || event.shiftKey || event.isComposing) return;
  event.preventDefault();
  answer.requestSubmit();
});
answer.addEventListener("submit", (event) => {
  event.preventDefault();
  const approve = event.submitter?.value === "approve";
  const line = approve ? "Approved. Go ahead." : reply.value;
  if (!line.trim() || approve && !sure(event.submitter, "Approve")) return;
  once(answer, async () => {
    if (!await call(answer, context.dataset.key, line)) return;
    if (!approve && reply.value === line) reply.value = "";
    const page = context.querySelector(".page");
    page.scrollTop = page.scrollHeight;
    if (!approve) reply.focus({preventScroll: true});
  });
});

async function watch() {
  await refresh();
  setTimeout(watch, Number(main.dataset.every) * 1000);
}
watch();
"""


HOT_NUMBERS = "1234567890-=.,;"
OWN_PAGES = (
    (
        "",
        0,
        "board",
        "Dashboard",
        (
            '<rect x="3" y="3" width="7" height="10" rx="1"/><rect x="14" y="3" width="7" height="6" rx="1"/>'
            '<rect x="3" y="17" width="7" height="4" rx="1"/><rect x="14" y="13" width="7" height="8" rx="1"/>'
        ),
    ),
    (
        TICKETS,
        1,
        "ready",
        "Up Next",
        '<path d="M4 6h16M4 12h9M4 18h9"/><path d="M17 12v7M13.8 16l3.2 3.2 3.2-3.2"/>',
    ),
    (
        TICKETS,
        2,
        "done",
        "Completed Tickets",
        '<circle cx="12" cy="12" r="9"/><path d="M8 12.5l2.7 2.7L16 9.5"/>',
    ),
    (
        TICKETS,
        40,
        "recurring",
        "Recurring Tasks",
        '<path d="M20 11a8 8 0 0 0-14.5-4M4 13a8 8 0 0 0 14.5 4"/><path d="M5 3v4h4M19 21v-4h-4"/>',
    ),
    (
        FOOT,
        95,
        "models",
        "Model Usage",
        '<path d="M4 18a8.5 8.5 0 1 1 16 0"/><path d="M12 15l4-5"/><circle cx="12" cy="15.5" r="1"/>',
    ),
    (
        FOOT,
        99,
        "issues",
        "Factory Issues",
        '<path d="M12 4L2.8 20h18.4z"/><path d="M12 10v4.5M12 17.3v.1"/>',
    ),
)


GROUPS = {
    TICKETS: '<path d="M4 7h16v3.5a1.5 1.5 0 0 0 0 3V17H4v-3.5a1.5 1.5 0 0 0 0-3z"/><path d="M14 7v10"/>',
    PLANNING: (
        '<circle cx="6" cy="6" r="2.5"/><circle cx="18" cy="12" r="2.5"/><circle cx="6" cy="18" r="2.5"/>'
        '<path d="M8.5 6.5l7 4M8.5 17.5l7-4"/>'
    ),
    MONITORING: '<path d="M3 12h4l3-7 4 14 3-7h4"/>',
    REPORTS: '<path d="M4 20V4M4 20h16"/><path d="M8 16v-4M12.5 16V8M17 16v-6"/>',
    FOOT: (
        '<circle cx="12" cy="12" r="4"/><path d="M12 3v3M12 18v3M3 12h3M18 12h3M5.6 5.6l2.1 2.1M16.3 16.3l2.1 2.1"/>'
        '<path d="M5.6 18.4l2.1-2.1M16.3 7.7l2.1-2.1"/>'
    ),
}


def _icon(shape: str) -> str:
    return f'<svg viewBox="0 0 24 24" aria-hidden="true">{shape}</svg>'


def _sidebar(version: str, tabs: tuple[Tab, ...]) -> str:
    """A hot key goes to a drop-down, or to a page outside one. The arrow keys walk all the pages."""
    pages = sorted(
        [*OWN_PAGES, *((tab.group, tab.place, tab.name, tab.title, tab.icon) for tab in tabs)], key=lambda one: one[1]
    )
    home, *alone = [one for one in pages if one[0] == ""]
    hot = iter(HOT_NUMBERS)

    def press() -> str:
        key = next(hot, "")
        return f' data-hot="{key}"' if key else ""

    counted = {"board", "issues", "recurring", *(tab.name for tab in tabs if tab.things)}

    def button(name: str, title: str, shape: str, key: str = "") -> str:
        badge = '<b class="badge"></b>' if name in counted else ""
        return (
            f'<button type="button" data-page="{name}"{key} title="{escape(title)}">{_icon(shape)}'
            f"<span>{escape(title)}</span>{badge}</button>"
        )

    def group(name: str) -> str:
        inside = "".join(button(*one[2:]) for one in pages if one[0] == name)
        badge = '<b class="badge"></b>' if 'class="badge"' in inside else ""
        title = escape(name)
        return inside and (
            f'<div class="group" data-group="{title}"><button type="button" data-fold{press()} title="{title}">'
            f'{_icon(GROUPS[name])}<span>{title}</span>{badge}<i aria-hidden="true"></i></button>'
            f"<div>{inside}</div></div>"
        )

    links = button(*home[2:], press()) + "".join(group(name) for name in GROUPS if name != FOOT)
    links += "".join(button(*one[2:], press()) for one in alone)
    fold = _icon('<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M9 4v16"/>')
    keys = _icon(
        '<rect x="2" y="6" width="20" height="12" rx="2"/><path d="M6 10h.1M10 10h.1M14 10h.1M18 10h.1M8 14h8"/>'
    )
    return (
        f'<nav aria-label="Pages"><button type="button" data-toggle data-hot="B">{fold}<span>Collapse Sidebar</span>'
        f'</button><div class="pages">{links}</div><div class="foot">{group(FOOT)}</div>'
        f'<button type="button" data-keys data-hot="?" title="Hot Keys">{keys}<span>Hot Keys</span></button>'
        f'<p class="version">Version {version}</p></nav>'
    )


def _table(
    page: str,
    heading: str,
    columns: tuple[str, ...],
    orders: dict[str, str],
    more: str = "",
    last: str = "",
    note: str = "",
) -> str:
    heads = "".join(f'<th data-column="{name.lower()}"><button type="button">{name}</button></th>' for name in columns)
    order = "".join(f'<option value="{value}">{name}</option>' for value, name in orders.items())
    when = choice(
        "When",
        "W",
        '<option value="">Any Time</option><option value="7">Last 7 Days</option>'
        '<option value="30">Last 30 Days</option>',
        kind="field when",
    )
    repo = choice("Repo", "R", '<option value="">Any Repo</option>', ' data-match="repo"')
    by = choice("Order", "O", f'<option value="" hidden>By Column</option>{order}')
    return (
        f'<div id="{page}" class="finished" hidden><div class="bar"><h2>{heading}</h2><p class="count"></p>{note}'
        f'<p role="status"></p>{when}{repo}{more}{by}</div>'
        f"<table><thead><tr>{heads}{last}</tr></thead><tbody></tbody></table></div>"
    )


READY = _table(
    "ready",
    "Up Next",
    ("Created", "Ticket", "Title", "Priority", "Repos", "Status"),
    {"priority": "Most Urgent First", "newest": "Newest First", "oldest": "Oldest First"},
    last="<th></th>",
    note='<p class="held"></p><p class="age"></p>',
)
FINISHED = _table(
    "done",
    "Completed Tickets",
    ("Finished", "Ticket", "Title", "Priority", "Repos", "MRs", "Result"),
    {"newest": "Most Recent First", "oldest": "Oldest First", "priority": "Most Urgent First"},
    choice(
        "Result",
        "E",
        '<option value="">Any Result</option><option>Merged</option><option>Closed Without Merge</option>',
        ' data-match="result"',
    ),
)
MODELS = """
<div id="models" class="finished models" hidden>
<div class="bar"><h2>Model Usage</h2><p class="count"></p><p class="age"></p></div>
<table></table><p class="none"></p></div>
"""
TROUBLES = """
<div id="troubles" class="troubles" hidden><div class="bar"><h2>Factory Issues</h2><p role="status"></p>
<button type="button" data-check data-hot="C">Check Again</button></div>
<ul></ul><p class="none"></p></div>
"""
RECURRING = """
<div id="recurring" class="finished recurring" hidden>
<div class="bar"><h2>Recurring Tasks</h2><p role="status"></p>
<button type="button" data-add data-hot="N" class="when">Add Task</button>{read}</div>
<div class="found"></div></div>
"""
HOT_KEYS: Keys = {
    "board": {
        "Arrow keys": "Moves between tickets",
        "M": "Types a message to the ticket. Enter sends it",
        "V": "Shows the full context",
        "Shift+T": "Takes the ticket back",
        "Shift+F": "Hands the ticket to the factory",
        "Shift+H": "Halts the ticket",
        "Shift+R": "Resumes the ticket",
        "Shift+C": "Marks it cleaned up",
        "Shift+L": "Releases the claim. Press it twice",
        "Shift+U": "Cleans up. Press it twice",
        "Escape": "Unselects the ticket",
    },
    IN_A_TICKET: {
        "Arrow keys": "Scrolls",
        "M": "Types a message. Enter sends it",
        "Shift+A": "Approves. Press it twice",
        "Escape": "Closes the full context",
    },
    "ready done": {
        "Arrow keys": "Moves between rows",
        "Enter": "Opens the ticket in a new tab",
        "W, R, O": "Goes to When, Repo or Order",
        "S": "Sorts by the next column",
        "D": "Reverses the order",
        "Escape": "Unselects the row",
    },
    "ready": {"Shift+C": "Claims the row"},
    "done": {"E": "Goes to Result"},
    "models": {"Arrow keys": "Scrolls", "S": "Sorts by the next column", "D": "Reverses the order"},
    "issues": {"Arrow keys": "Scrolls", "C": "Checks again"},
    "recurring": {
        "Arrow keys": "Moves between suggestions and tasks",
        "N": "Adds a task",
        "Tab": "Goes to the selected one's buttons",
        "Escape": "Unselects it",
    },
    "recurring todos fixes trouble": {
        "Shift+V": "Marks the selected one read, or unread again",
        "Shift+E": "Marks everything on the page read",
    },
    "todos trouble": {"Arrow keys": "Moves between rows", "Escape": "Unselects the row"},
    EVERYWHERE: {
        "/": "Filters. Enter goes to the first ticket",
        "1, 2, 3, and on": "Opens the page with that number, or a drop-down's first page",
        "Left": "Goes to the sidebar from the far left",
        "Up, Down": "Moves in the sidebar, also after you click a page there. Right or Escape leaves it",
        "B": "Opens or closes the sidebar",
        "?": "Shows the hot keys",
        "I": "Shows the factory's issues",
        "Shift+X": "Halts or resumes all tickets. Press it twice",
        "X": "Closes a popup or notice",
        "Escape": "Leaves a text box or drop-down",
        "Ctrl+Enter": "Saves a popup, even from a big box. Cmd+Enter too",
        "Tab": "Goes to the next link, button or box",
    },
}


def _hot_keys(parts: tuple[Tab | Extra, ...]) -> str:
    """A list for each set of pages. The page shows those of the page it is on, and those that work everywhere."""
    found: Keys = {}
    for keys in (HOT_KEYS, *(part.keys for part in parts)):
        for where, listed in keys.items():
            found[where] = {**found.get(where, {}), **listed}
    order = (IN_A_TICKET, EVERYWHERE)
    named = sorted(
        found.items(), key=lambda one: (order.index(one[0]) + 1 if one[0] in order else 0, " " not in one[0])
    )
    heads = {EVERYWHERE: "Everywhere", IN_A_TICKET: "In a Ticket's Full Context"}
    return "".join(
        f'<section data-for="{"board" if where == IN_A_TICKET else where}">'
        + (f"<h3>{heads[where]}</h3>" if where in heads else "")
        + f"<dl>{''.join(f'<dt>{key}</dt><dd>{what}</dd>' for key, what in listed.items())}</dl></section>"
        for where, listed in named
    )


DIALOGS = """
<dialog id="warning" class="small" closedby="none" tabindex="-1"><div class="bar"><h2>Something Needs Fixing</h2>
<button type="button" data-close data-hot="X" class="x" aria-label="Close" title="Close">&times;</button></div>
<div class="page"><ul class="issues"></ul>
<div class="bar"><p role="status"></p><button type="button" data-check data-hot="C">Check
Again</button></div></div></dialog>
<dialog id="refused" class="small" closedby="none" tabindex="-1"><div class="bar"><h2></h2>
<button type="button" data-close data-hot="X" class="x" aria-label="Close" title="Close">&times;</button></div>
<div class="page"><p class="why"></p></div></dialog>
<dialog id="keys" class="small" tabindex="-1"><div class="bar"><h2>Hot Keys</h2>
<button type="button" data-close data-hot="X" class="x" aria-label="Close" title="Close">&times;</button></div>
<div class="page">{keys}</div></dialog>
<dialog id="similar" class="small" tabindex="-1"><div class="bar"><h2></h2>
<button type="button" data-close data-hot="X" class="x" aria-label="Close" title="Close">&times;</button></div>
<div class="page"><p class="why"></p><ul></ul>
<p class="calls">
<button type="button" class="anyway" data-hot="Shift+M">Make New One Anyway</button></p></div></dialog>
<dialog id="task" class="small editor" closedby="none" tabindex="-1"><div class="bar"><h2></h2>
<button type="button" data-close data-hot="X" class="x" aria-label="Close" title="Close">&times;</button></div>
<div class="page"><form><input type="hidden" name="id">
<label>Name <input name="name" maxlength="80" placeholder="Optional"></label>
<label>What to Look For <textarea name="ask" rows="3" required
placeholder="Small refactors worth doing"></textarea></label>
<p class="skills" data-skills="{skills}"></p>
<fieldset><legend>Repos</legend><div class="line"><label class="check"><input type="checkbox" data-all>All Repos</label>
<span class="repos line"></span></div></fieldset>
<label>Schedule <select name="kind"><option value="every">Every So Often</option>
<option value="weekly">On Days of the Week</option><option value="manual">Only on Run Now</option></select></label>
<fieldset data-kind="every"><div class="line">Every <input name="n" type="number" min="1" max="1000" value="7" required
aria-label="How Many"> <select name="unit" aria-label="Unit"><option value="hours">Hours</option>
<option value="days" selected>Days</option><option value="weeks">Weeks</option></select></div></fieldset>
<fieldset data-kind="weekly"><div class="line">
<label class="check"><input type="checkbox" name="days" value="0">Mon</label>
<label class="check"><input type="checkbox" name="days" value="1">Tue</label>
<label class="check"><input type="checkbox" name="days" value="2">Wed</label>
<label class="check"><input type="checkbox" name="days" value="3">Thu</label>
<label class="check"><input type="checkbox" name="days" value="4">Fri</label>
<label class="check"><input type="checkbox" name="days" value="5">Sat</label>
<label class="check"><input type="checkbox" name="days" value="6">Sun</label>
</div>
<div class="line">At <input type="time" name="at" value="09:00" required aria-label="Time of Day"></div></fieldset>
<label>Produces <select name="output"><option value="suggest">Suggestions</option>
<option value="branch">Branches</option><option value="draft_mr">Draft MRs, Each With a Ticket</option></select></label>
<div class="line">Pause While This Many Wait <input name="max_open" type="number" min="1" max="20" value="5" required
aria-label="Pause While This Many Wait"></div>
<p role="status"></p><p class="calls"><button data-label="Ctrl &#8629;"
aria-keyshortcuts="Control+Enter">Save Task</button></p></form></div></dialog>
<dialog id="reword" class="small editor" closedby="none" tabindex="-1"><div class="bar"><h2></h2>
<button type="button" data-close data-hot="X" class="x" aria-label="Close" title="Close">&times;</button></div>
<div class="page"><form><input type="hidden" name="id">
<label>Title <input name="title" maxlength="80" required></label>
<label>Plan <textarea name="plan" rows="10" maxlength="4000" required></textarea></label>
<p role="status"></p><p class="calls"><button data-label="Ctrl &#8629;"
aria-keyshortcuts="Control+Enter">Save Suggestion</button></p></form></div></dialog>
<dialog id="context" class="drawer" tabindex="-1"><div class="bar"><h2></h2>
<button type="button" data-close data-hot="X" class="x" aria-label="Close" title="Close">&times;</button></div>
<div class="page"></div><form class="bar">
<span class="field"><textarea name="line" rows="3" data-hot="M" enterkeyhint="send" aria-label="Reply to its
agent"></textarea><kbd>M</kbd></span>
<p role="status"></p><button value="approve" data-hot="Shift+A" hidden>Approve</button></form></dialog>
<dialog id="large-diagram" tabindex="-1"><div class="bar"><h2>Diagram</h2>
<button type="button" data-close data-hot="X" class="x" aria-label="Close" title="Close">&times;</button></div>
<div class="page"></div></dialog>
"""


WEB = Path(__file__).resolve().parent / "web"
MARKDOWN_SCRIPTS = ("markdown-it.min.js", "markdown.js")


@functools.cache
def _web(name: str) -> str:
    return (WEB / name).read_text(encoding="utf-8")


def _enclosed(script: str) -> str:
    return script.replace("</script", "<\\/script")


def live_page(
    style: str, every: float, nonce: str, version: str, off: Set[str] = frozenset(), practice: bool = False
) -> str:
    tabs = shown(board_tabs.TABS, off)
    parts: tuple[Tab | Extra, ...] = (*tabs, *shown(board_tabs.EXTRAS, off))
    side = _sidebar(version, tabs)
    dialogs = DIALOGS.replace("{skills}", escape(skill_tags.page_data())).replace("{keys}", _hot_keys(parts))
    dialogs += "".join(part.dialogs for part in parts)
    kits = tuple(part for part in parts if not board_tabs.plugged(part))
    added = tuple(part for part in parts if board_tabs.plugged(part))
    listed = RECURRING.replace("{read}", READ_BUTTONS)
    pages = "".join([READY, FINISHED, MODELS, TROUBLES, listed, *(tab.html() for tab in tabs)])
    markdown = "".join(f'<script nonce="{nonce}">{_web(name)}</script>' for name in MARKDOWN_SCRIPTS)
    script = SCRIPT.replace("/* tabs */", "".join(f"(() => {{{part.script}}})();\n" for part in kits if part.script))
    style += LIVE_STYLE + "".join(part.style for part in kits)
    # Each plug-in has its own elements, so that a mistake in one stops neither the board nor another.
    own_styles = "".join(f"<style>{part.style}</style>" for part in added if part.style)
    own_scripts = "".join(
        f'<script nonce="{nonce}">(() => {{{_enclosed(part.script)}}})();</script>' for part in added if part.script
    )
    title, body, stripe = "Software Factory", "", ""
    if practice:
        title, body = "PRACTICE: Software Factory", ' class="practising"'
        stripe = '<p class="practice-stripe">PRACTICE: made-up tickets. Nothing here is real.</p>'
    return (
        '<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8"><meta name="viewport"'
        ' content="width=device-width,'
        f' initial-scale=1"><title>{title}</title><style>{style}</style>{own_styles}'
        f"</head><body{body}>{stripe}{side}<header><h1>Software"
        ' Factory</h1><p id="updated"></p><p id="health" class="health"></p><a id="claimed" class="claimed"'
        ' href="#ready"></a><a id="at-work" class="claimed" href="#settings" data-setting="supervisor.max_agents"'
        ' title="The most that work at the same time. Open Its Setting"></a><details id="issues" hidden><summary'
        ' data-hot="I"></summary><div><ul class="issues"></ul><div><button type="button" data-check>Check'
        ' Again</button><p role="status"></p></div></div></details><div id="lights" class="lights"></div><form'
        ' id="all"><p role="status"></p><button value="halt" data-hot="Shift+X">Halt All Tickets</button></form><div'
        ' class="row"><span class="field"><input id="filter" type="search" data-hot="/" aria-label="Filter"'
        ' placeholder="Filter by ticket, repo or word"><kbd>/</kbd></span></div><div id="limits"'
        ' class="limits"></div></header><main'
        f' data-every="{max(1, round(every))}"></main>{pages}{dialogs}<noscript>This page needs JavaScript. Run'
        f" factory.board in a terminal instead.</noscript>{markdown}<script"
        f' nonce="{nonce}">{script}</script>{own_scripts}</body></html>\n'
    )
