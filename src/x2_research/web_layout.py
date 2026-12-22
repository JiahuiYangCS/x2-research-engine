"""Shared navigation and conversation header for the Streamlit workspace."""
from base64 import b64encode
from html import escape
from math import pi, sin

import streamlit as st


def _wave():
    # Dotted curves stay crisp at every viewport width.
    paths = []
    for j in range(19):
        points = []
        for x in range(0, 410, 4):
            t = x / 410
            y = 68 + (j-9)*3.8 + sin(t*2.6*pi + j*.15) * 29 * sin(t*pi)
            points.append(f"{x},{y:.1f}")
        paths.append(f'<polyline points="{" ".join(points)}"/>')
    svg = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 412 136" fill="none" stroke="#8071ed" '
           'stroke-dasharray=".3 6" stroke-width="2.3" stroke-linecap="round">' + "".join(paths) + '</svg>')
    return '<img alt="" src="data:image/svg+xml;base64,' + b64encode(svg.encode()).decode() + '">'


WAVE = _wave()
ICONS = {"search": "travel_explore", "business": "storefront", "content": "article",
         "audit": "fact_check", "records": "history", "results": "folder_open", "config": "tune",
         "check": "monitor_heart", "integrations": "hub"}


def hero(title, subtitle, *, compact=False):
    st.html(f'<div class="x2-hero {"compact" if compact else ""}"><div>'
            f'<h1>{escape(title)}</h1><p>{escape(subtitle)}</p></div>{WAVE if not compact else ""}</div>')


def setup():
    st.html("""<style>
    [data-testid="stMainBlockContainer"] {max-width:980px;padding:4.2rem 2.25rem 12rem}
    [data-testid="stMainBlockContainer"] h1 {font-size:clamp(23px,3vw,32px);padding:0;line-height:1.36;letter-spacing:-.04em}
    [data-testid="stMainBlockContainer"] h2 {font-size:21px}
    [data-testid="stMainBlockContainer"] h3 {font-size:18px}
    [data-testid="stMainBlockContainer"] [data-testid="stVerticalBlock"] {gap:.85rem}
    [data-testid="stForm"], .st-key-x2-task-composer {
       border:1px solid #b2afcc70;border-radius:20px;padding:18px;box-shadow:0 7px 26px #3730600d,0 2px 6px #29254d07}
    [data-testid="stForm"]:focus-within,.st-key-x2-task-composer:focus-within {border-color:#9791e5}
    [data-testid="stExpander"] details {border-color:#acabc145;border-radius:13px}
    [data-testid="stExpander"] summary {min-height:43px;padding-inline:14px}
    button[kind="primary"],button[kind="primaryFormSubmit"] {background:#584bdd;border-color:#584bdd;color:white;border-radius:11px}
    button[kind="primary"]:hover,button[kind="primaryFormSubmit"]:hover {background:#4639c2;border-color:#4639c2}
    [data-testid="stSidebar"] {border-right:1px solid #a6a5ba30}
    [data-testid="stSidebarUserContent"] {padding:1.3rem 1.05rem 14rem}
    .x2-brand {display:flex;align-items:center;gap:11px;margin:0 6px 17px}
    .x2-brand b {color:white;background:#584bdd;display:grid;place-items:center;width:39px;height:39px;
      border-radius:13px;letter-spacing:-.07em;font:700 20px/1 "Segoe UI",sans-serif}
    .x2-brand strong {font-size:17px;letter-spacing:-.025em}
    .x2-brand small {display:block;font-size:10px;letter-spacing:.12em;opacity:.6}
    .st-key-section [role="radiogroup"] {gap:4px}
    .st-key-section [role="radiogroup"] label {width:100%;padding:11px 12px;align-items:center;
       margin:0;border-radius:10px;cursor:pointer;gap:0}
    .st-key-section [role="radiogroup"] label:nth-child(5) {margin-top:1rem}
    .st-key-section [role="radiogroup"] label>div>div:first-child:not([data-testid]) {display:none}
    .st-key-section [role="radiogroup"] label>div {width:100%}
    .st-key-section [role="radiogroup"] label {min-width:100%}
    .st-key-ui-language label[data-selected] > div > div:first-child {background:#584bdd;border-color:#584bdd}
    .st-key-section [role="radiogroup"] label:has(:checked),.st-key-section [role="radiogroup"] label:hover {
       background:#8275ef20;color:#675ae0}
    .st-key-section label:has(:focus-visible) {outline:2px solid #8275ef}
    .st-key-section label:has(:checked) p {font-weight:600}
    .st-key-section [data-testid="stMarkdownContainer"] p {font-size:15px;line-height:1.5}
    .st-key-section [data-testid="stMarkdownContainer"] span {margin-right:6px;vertical-align:middle}
    .st-key-register-record-type [role="radiogroup"] {display:grid;grid-template-columns:repeat(4,minmax(0,1fr));
       gap:5px;padding:4px;width:100%;background:#8275ef0d;border:1px solid #acabc13d;border-radius:14px}
    .st-key-register-record-type [role="radiogroup"] label {display:flex;justify-content:center;
       align-items:center;min-height:38px;margin:0;width:100%;border-radius:10px;padding:7px 4px;cursor:pointer}
    .st-key-register-record-type [role="radiogroup"] label>div {justify-content:center;width:auto}
    .st-key-register-record-type label>div>div:first-child:not([data-testid]) {display:none}
    .st-key-register-record-type label:hover {background:#8275ef17}
    .st-key-register-record-type label:has(:checked) {color:white;background:#584bdd}
    .st-key-register-record-type label:has(:checked) p {font-weight:600;color:inherit}
    .st-key-register-record-type label:has(:focus-visible) {outline:2px solid #8275ef}
    .x2-hero {display:flex;align-items:center;position:relative;min-height:154px;margin:0 4px}
    .x2-hero>div {position:relative;z-index:1;max-width:68%}
    .x2-hero p {font-size:15px;opacity:.67;line-height:1.65;margin:.6rem 0 0}
    .x2-hero img {position:absolute;right:0;width:49%;mask-image:linear-gradient(90deg,transparent,#0009 52%,#0008 85%,transparent)}
    .x2-hero.compact {min-height:68px}
    .x2-hero.compact>div {max-width:100%}
    .x2-hero.compact h1 {font-size:24px}
    .x2-hero.compact p {font-size:14px;margin:.25rem 0 0}
    @media(prefers-color-scheme:light) {
      [data-testid="stSidebar"] {background:#f7f7fa}
      .x2-hero {color:#20212b}
      .st-key-section [role="radiogroup"] label:has(:checked) {color:#5043cb}
    }
    @media(max-width:540px) {
      .st-key-register-record-type [role="radiogroup"] {grid-template-columns:repeat(2,minmax(0,1fr))}
    }
    @media(max-width:760px) {
      [data-testid="stMainBlockContainer"] {padding:3.75rem 1rem 12rem}
      .x2-hero {min-height:115px}.x2-hero>div{max-width:86%}.x2-hero p{font-size:13px}
      .x2-hero img{width:40%;opacity:.55}
    }
    </style>""")
    st.sidebar.html("""<div class="x2-brand"><b>X2</b><div><strong>Research Engine</strong>
        <small>ENGINE C</small></div></div>""")


def navigation(tr, sections, start):
    return st.sidebar.radio(tr("Section", "功能"), tuple(ICONS),
                            index=tuple(ICONS).index(start) if start in ICONS else 1,
                            format_func=lambda key: f":material/{ICONS[key]}:  {tr(*sections[key])}",
                            label_visibility="collapsed", key="section", width="stretch")

