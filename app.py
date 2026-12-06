"""
곁 화면 (Streamlit) — 화면 담당 파일

서버(src/api.py)가 내보내는 JSON을 받아 두 화면을 그립니다.
    메인   : 01 관심 지역 고르기 → 02 개원 후보지 순위 (+ 지역별 지표 비교)
    상세   : 03 시군구 하나의 의원 목록·위치·연도별 개원 수

실행 (프로젝트 맨 위 폴더에서):
    streamlit run app.py
서버를 따로 켜 두면(uvicorn src.api:app) 서버에서 받고,
서버가 꺼져 있으면 같은 계산 함수(src/api.py)를 직접 불러 씁니다.
그래서 인증키도 서버도 없이 data/sample/ 의 서울 샘플만으로 실행됩니다.
"""
import json
import math
import os
from pathlib import Path
from urllib.parse import urlencode

import altair as alt
import pandas as pd
import pydeck as pdk
import requests
import streamlit as st
from fastapi import HTTPException

from src import api
from src.indicators import FORMER_AREAS, sido_key

API_URL = os.getenv("GEOT_API_URL", "http://127.0.0.1:8000").rstrip("/")
MIN_CHILD_POP = api.MIN_CHILD_POP_DEFAULT
BOUNDARY_PATH = Path(__file__).resolve().parent / "data" / "reference" / "sigungu_boundaries.geojson"

st.set_page_config(page_title="곁 · 소아청소년과 개원 입지 찾기", page_icon="🏥", layout="wide")


# ---------------------------------------------------------------------------
# 데이터 받기: 서버 → (꺼져 있으면) 같은 함수 직접 호출
# ---------------------------------------------------------------------------


@st.cache_data(ttl=30, show_spinner=False)
def server_is_up() -> bool:
    try:
        return requests.get(f"{API_URL}/health", timeout=1).ok
    except requests.RequestException:
        return False


def call_directly(path: str, params: dict):
    if path == "/meta":
        return api.meta()
    if path == "/summary":
        return api.summary()
    if path == "/sido":
        return api.list_sido()
    if path == "/regions":
        return api.list_regions(
            sido=params.get("sido"),
            min_child_pop=params.get("min_child_pop", MIN_CHILD_POP),
            sort=params.get("sort", "asc"),
            limit=params.get("limit", 20),
        )
    if path.startswith("/regions/"):
        return api.get_region(path.removeprefix("/regions/"))
    raise ValueError(path)


class LoadError(Exception):
    """데이터를 못 받았을 때. 예외는 캐시에 저장되지 않아서, 파일을 고치면 바로 다시 읽습니다."""


@st.cache_data(ttl=60, show_spinner="데이터를 불러오는 중이에요…")
def load_json(path: str, **params):
    """데이터 불러오기 (13주차: @st.cache_data). 같은 요청은 60초 동안 다시 읽지 않고 저장해 둔 결과를 씁니다."""
    if server_is_up():
        try:
            r = requests.get(f"{API_URL}{path}", params=params, timeout=5)
        except requests.RequestException as e:
            raise LoadError(f"서버에 연결하지 못했습니다: {e}")
        if r.ok:
            return r.json()
        raise LoadError(r.json().get("detail", f"서버 오류 {r.status_code}"))
    try:
        return call_directly(path, params)
    except HTTPException as e:
        raise LoadError(e.detail)


def fetch(path: str, **params):
    """(결과, 오류 문구). 오류가 없으면 오류 문구는 None"""
    try:
        return load_json(path, **params), None
    except LoadError as e:
        return None, str(e)


def stop_with_guide(err: str, where=st):
    """빨간 오류 대신 무엇이 문제이고 무엇을 하면 되는지 안내하고 화면 그리기를 멈춥니다. (13주차 예외 처리)"""
    if "데이터 파일이 없습니다" in err:
        where.error("**데이터 파일을 찾지 못했어요.**  \n"
                    "→ `data/sample/regions.csv` 가 있는지 확인하거나, `python src/clean.py` 를 먼저 실행해 "
                    "`data/processed/regions.csv` 를 만들어 주세요.", icon="📂")
    elif "필요한 열이 없습니다" in err:
        columns = err.split(":", 1)[-1].strip()
        where.error(f"**데이터 파일에 꼭 있어야 하는 열이 빠져 있어요:** {columns}  \n"
                    f"→ 필요한 열: {', '.join(api.REQUIRED_COLUMNS)}. "
                    "`python src/clean.py` 로 파일을 다시 만들거나 CSV 첫 줄의 열 이름을 확인해 주세요.", icon="🧾")
    elif "해당하는 지역이 없습니다" in err or "찾을 수 없습니다" in err:
        where.warning(f"**{err}**  \n→ 위에서 다른 시도를 고르거나 순위표의 `상세 보기 →` 로 다시 들어와 주세요.", icon="🔎")
    elif "서버에 연결하지 못했습니다" in err:
        where.warning("**서버(API)에 연결하지 못했어요.**  \n"
                      "→ `uvicorn src.api:app` 을 다시 켜거나, 서버를 끄고 `streamlit run app.py` 만 실행해 주세요.", icon="🔌")
    else:
        where.warning(f"**데이터를 불러오지 못했어요:** {err}  \n→ 잠시 뒤 새로고침하고, 계속되면 터미널의 오류를 확인해 주세요.")
    st.stop()


def fmt_int(value) -> str:
    return "-" if value is None or pd.isna(value) else f"{int(value):,}"


def fmt_rate(value) -> str:
    return "계산 불가" if value is None or pd.isna(value) else f"{value:.2f}"


def fmt_date(value) -> str:
    text = "" if value is None else str(value).removesuffix(".0")
    if len(text) == 8 and text.isdigit():
        return f"{text[:4]}-{text[4:6]}-{text[6:]}"
    if len(text) == 6 and text.isdigit():
        return f"{text[:4]}년 {int(text[4:])}월"
    return text or "미기재"


def sido_average(regions: list[dict]) -> float | None:
    """시도 전체 의원 수 ÷ 시도 전체 소아 인구 × 10,000 (순위에서 뺀 지역 포함)"""
    clinics = sum(r["clinic_count"] or 0 for r in regions)
    pop = sum(r["child_pop"] or 0 for r in regions)
    return round(clinics / pop * 10000, 2) if pop else None


# ---------------------------------------------------------------------------
# 모양 (디자인 시안 screen-main.png / screen-detail.png 색)
# ---------------------------------------------------------------------------

CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Noto+Sans+KR:wght@400;500;700;900&display=swap');
:root { --bg:#FBF6EF; --card:#FFFDF9; --line:#EFE4D6; --mint:#BFE6DC; --mint2:#D7F0E9;
        --teal:#2E9C8A; --ink:#1E4D47; --muted:#6B7A77; --warm:#FFF6E0; --warmline:#F1D9A6; --brown:#8A5A12; }
html, body, [class*="css"], .stApp, .stMarkdown, button, input, select { font-family:'Noto Sans KR', sans-serif; }
.stApp { background: var(--bg); }
.block-container { padding-top: 1.6rem; max-width: 1280px; }
header[data-testid="stHeader"] { background: transparent; }
h1, h2, h3, h4 { color: var(--ink); }

.g-top { display:flex; justify-content:space-between; align-items:center; gap:12px; flex-wrap:wrap; margin-bottom:18px; }
.g-brand { display:flex; align-items:center; gap:12px; }
.g-logo { width:52px; height:52px; border-radius:14px; background:var(--teal); display:flex; align-items:center; justify-content:center; }
.g-name { font-size:34px; font-weight:900; color:var(--ink); line-height:1; }
.g-sub { font-size:14px; color:var(--muted); margin-top:4px; }
.g-badge { background:var(--mint2); color:var(--ink); border-radius:999px; padding:10px 18px; font-size:14px; }
.g-badge b { font-weight:700; }

.g-hero { position:relative; overflow:hidden; border-radius:16px; background:var(--mint); padding:34px 40px 70px; margin-bottom:22px; }
.g-hero h1 { font-size:30px; font-weight:900; margin:0 0 6px; padding:0; color:var(--ink); }
.g-hero p { margin:0; color:#2F4F4A; font-size:15px; }
.g-hero .num { color:var(--teal); font-weight:900; font-size:42px; margin-right:14px; }
.g-banner { box-sizing:content-box; height:105px; padding:26px 40px 48px; background:#bfe6dc; }
.g-banner svg.scene { position:absolute; left:0; top:0; width:100%; height:100%; }
.g-banner .txt { position:relative; max-width:640px; }
.g-hero svg.wave { position:absolute; left:0; right:0; bottom:0; width:100%; height:80px; }

.g-card { background:var(--card); border:1px solid var(--line); border-radius:14px; padding:20px 22px; margin-bottom:16px; }
.g-card h3 { font-size:19px; font-weight:700; margin:0 0 10px; padding:0; }
.g-card .step { color:var(--teal); font-weight:900; font-size:30px; margin-right:8px; opacity:.75; }
.g-card p { color:#3E4F4C; font-size:14px; margin:4px 0; line-height:1.6; }
.g-note { color:var(--muted); font-size:12px; font-family:ui-monospace, monospace; margin-top:8px; }
.g-warn { background:var(--warm); border:1px solid var(--warmline); }
.g-warn h3, .g-warn p { color:var(--brown); }

.g-kpi { min-height:118px; display:flex; gap:14px; align-items:center; }
.g-kpi .ic { width:52px; height:52px; border-radius:12px; background:var(--mint2); display:flex; align-items:center; justify-content:center; flex:none; }
.g-kpi .lb { color:var(--muted); font-size:13px; }
.g-kpi .v { color:var(--ink); font-size:28px; font-weight:900; line-height:1.2; }
.g-kpi .s { color:var(--muted); font-size:12px; }

.g-wrap { width:100%; overflow-x:auto; }
.g-table { width:100%; border-collapse:collapse; font-size:15px; margin:0; }
.g-table th, .g-table td { border:none; }
.g-table th { background:var(--mint); color:var(--ink); font-weight:500; text-align:left; padding:10px 8px; white-space:nowrap; font-size:14px; }
.g-table th:first-child { border-radius:8px 0 0 8px; } .g-table th:last-child { border-radius:0 8px 8px 0; }
.g-table td { white-space:nowrap; padding:9px 8px; border-bottom:1px solid var(--line); color:#2F3E3B; }
.g-table td.r, .g-table th.r { text-align:right; }
.g-table td.rank { color:var(--teal); font-weight:900; font-size:18px; }
.g-table td.val { font-weight:700; color:var(--ink); }
.g-table td.btn { width:1%; padding-right:0; }
.g-table a.g-btn { display:inline-block; border:1px solid var(--teal); color:var(--teal); background:#fff; border-radius:8px;
  padding:5px 11px; font-weight:700; font-size:13px; text-decoration:none; white-space:nowrap; }
.g-table a.g-btn:hover { background:var(--mint2); }
.g-chip { display:inline-block; border:1px solid var(--line); background:#fff; border-radius:999px; padding:5px 12px; margin:3px 4px 3px 0; font-size:13px; color:#3E4F4C; }
.g-table tr.pick td { background:#FDE9E2; color:#1E4D47; font-weight:700; }
.g-table tr.pick td:first-child { box-shadow: inset 3px 0 0 #E76F51; }
.g-foot { color:var(--muted); font-size:13px; margin-top:20px; }

div[data-testid="stButton"] button { border:1px solid var(--teal); color:var(--teal); background:#fff; border-radius:8px; font-weight:700; }
div[data-testid="stButton"] button:hover { background:var(--mint2); color:var(--ink); border-color:var(--teal); }
div[data-testid="stVerticalBlockBorderWrapper"] { background:var(--card); border-color:var(--line) !important; border-radius:14px; }
</style>
"""

ICONS = {
    "logo": '<svg width="30" height="30" viewBox="0 0 24 24" fill="none"><circle cx="8" cy="7" r="3.2" fill="#fff"/><path d="M2.5 19c0-3.3 2.5-6 5.5-6s5.5 2.7 5.5 6z" fill="#fff"/><circle cx="16.5" cy="10" r="2.4" fill="#F7C9A9"/><path d="M12.5 19c0-2.6 1.8-4.6 4-4.6s4 2 4 4.6z" fill="#F7C9A9"/></svg>',
    "pin": '<svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="#1E4D47" stroke-width="2"><path d="M12 21s-7-6.2-7-11.5a7 7 0 0 1 14 0C19 14.8 12 21 12 21z"/><circle cx="12" cy="9.5" r="2.5"/></svg>',
    "clinic": '<svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="#1E4D47" stroke-width="2"><rect x="5" y="3" width="14" height="18" rx="2"/><path d="M12 8v6M9 11h6M10 21v-3h4v3"/></svg>',
    "people": '<svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="#1E4D47" stroke-width="2"><circle cx="9" cy="8" r="3"/><path d="M3 20c0-3.3 2.7-6 6-6s6 2.7 6 6"/><circle cx="17" cy="9" r="2.3"/><path d="M16 14.2c2.8.3 5 2.6 5 5.8"/></svg>',
    "pulse": '<svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="#1E4D47" stroke-width="2"><path d="M3 12h4l2-5 4 10 2-5h6"/></svg>',
    "cal": '<svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="#1E4D47" stroke-width="2"><rect x="4" y="5" width="16" height="15" rx="2"/><path d="M4 10h16M9 3v4M15 3v4"/></svg>',
}

WAVE = """<svg class="wave" viewBox="0 0 1200 80" preserveAspectRatio="none">
<path d="M0 40 C 300 10, 600 60, 1200 20 L1200 80 L0 80Z" fill="#A6DCCD"/>
<path d="M0 55 C 350 35, 750 75, 1200 45 L1200 80 L0 80Z" fill="#7FCBB8"/>
<path d="M0 70 C 400 58, 800 82, 1200 66 L1200 80 L0 80Z" fill="#52B39E"/></svg>"""

# 메인 안내 띠: 디자인 시안(Main.dc.html, 11/19 확정)의 움직이는 그림 — 해가 숨 쉬듯 커졌다 작아지고,
# 구름 두 개가 좌우로 흐르고, 병원 간판(십자)이 살짝 떠오르고, 앞쪽 언덕 두 겹이 물결처럼 움직입니다.
# 외부 파일 없이 SVG 안에 다 들어 있어서 인터넷·키 없이도 움직입니다.
CLOUD = "M760 80 C769.33 65.33 780.67 62.67 794 72 C807.33 64 817.33 66.67 824 80 C834.67 82.67 837.33 88.67 832 98 L795.24 97.24 L752 98 C746.67 88.67 749.33 82.67 760 80 Z"
BANNER = (
    '<svg class="scene" viewBox="0 0 1200 160" preserveAspectRatio="xMaxYMax slice" aria-hidden="true">'
    '<circle cx="1150" cy="36" r="22" fill="#fff6e3"><animate attributeName="r" values="22;25;22" dur="4s" repeatCount="indefinite"/></circle>'
    '<g><animateTransform attributeName="transform" type="translate" values="0 0;46 0;0 0" dur="14s" repeatCount="indefinite"/>'
    f'<path fill="#ffffff" transform="translate(800,40) scale(0.6) translate(-800,-80)" d="{CLOUD}"/></g>'
    '<g><animateTransform attributeName="transform" type="translate" values="0 0;-36 0;0 0" dur="11s" repeatCount="indefinite"/>'
    f'<path fill="#ffffff" transform="translate(1095,62) scale(0.45) translate(-800,-80)" d="{CLOUD}"/></g>'
    '<path fill="#a6dccf" transform="scale(1,0.5)" d="M0 250 C200 230 380 260 560 220 S780 120 940 140 S1120 110 1200 120 V320 H0Z"/>'
    '<g transform="translate(985,124) scale(0.68)">'
    '<rect x="58" y="-62" width="48" height="62" rx="4" fill="#eef7f4"/>'
    '<rect x="66" y="-50" width="12" height="10" rx="2" fill="#bfe0f5"/><rect x="86" y="-50" width="12" height="10" rx="2" fill="#bfe0f5"/>'
    '<rect x="66" y="-32" width="12" height="10" rx="2" fill="#bfe0f5"/><rect x="86" y="-32" width="12" height="10" rx="2" fill="#bfe0f5"/>'
    '<rect x="-62" y="-104" width="124" height="104" rx="5" fill="#ffffff"/>'
    '<rect x="-66" y="-110" width="132" height="10" rx="3" fill="#2a9d8f"/>'
    '<rect x="-4" y="-132" width="8" height="24" fill="#d9cfbd"/>'
    '<g><animateTransform attributeName="transform" type="translate" values="0 0;0 -4;0 0" dur="2.4s" repeatCount="indefinite"/>'
    '<rect x="-16" y="-160" width="32" height="32" rx="7" fill="#e05a47"/>'
    '<path d="M0 -153 v18 M-9 -144 h18" stroke="#ffffff" stroke-width="5" stroke-linecap="round"/></g>'
    + "".join(f'<rect x="{x}" y="{y}" width="16" height="13" rx="2" fill="#bfe0f5"/>' for y in (-94, -72) for x in (-50, -24, 8, 34))
    + '<rect x="-30" y="-52" width="60" height="14" rx="3" fill="#fde3d4"/>'
    '<text x="0" y="-41.5" text-anchor="middle" font-family="Noto Sans KR, sans-serif" font-weight="700" font-size="10" fill="#96402b">소아청소년과</text>'
    '<path d="M-26 -32 h52 l-6 8 h-40 z" fill="#ef8a6f"/>'
    '<rect x="-16" y="-24" width="32" height="24" rx="2" fill="#9fd3e8"/>'
    '<path d="M0 -24 v24" stroke="#ffffff" stroke-width="2"/></g>'
    '<g><animateTransform attributeName="transform" type="translate" values="0 0;-40 0;0 0" dur="7s" repeatCount="indefinite"/>'
    '<path fill="#7fcab9" transform="scale(1,0.5)" d="M-120 262 C-40 254 -20 262 0 270 C140 250 280 285 440 265 S700 230 860 250 S1080 215 1200 228 S1300 240 1340 236 V320 H-120Z"/></g>'
    '<g><animateTransform attributeName="transform" type="translate" values="0 0;40 0;0 0" dur="5.5s" repeatCount="indefinite"/>'
    '<path fill="#4fb3a1" transform="scale(1,0.5)" d="M-120 296 C-60 290 -30 294 0 300 C160 284 320 312 500 292 S780 272 960 292 S1120 276 1200 284 S1300 292 1340 288 V320 H-120Z"/></g>'
    '</svg>'
)



def html(text: str):
    st.markdown(text, unsafe_allow_html=True)


def kpi(icon: str, label: str, value: str, sub: str = "") -> str:
    sub_html = f'<div class="s">{sub}</div>' if sub else ""
    return (f'<div class="g-card g-kpi"><div class="ic">{ICONS[icon]}</div>'
            f'<div><div class="lb">{label}</div><div class="v">{value}</div>{sub_html}</div></div>')


def header(meta: dict | None):
    if meta:
        badge = (f'데이터 기준일 · 인구 <b>{fmt_date(meta.get("population_month"))}</b>'
                 f' · 의원 수집 <b>{fmt_date(meta.get("hira_collected"))}</b>')
    else:
        badge = "데이터 기준일 확인 불가"
    html(f"""<div class="g-top"><div class="g-brand"><div class="g-logo">{ICONS['logo']}</div>
<div><div class="g-name">곁</div><div class="g-sub">소아청소년과 개원 입지 찾기</div></div></div>
<div class="g-badge">{badge}</div></div>""")


def footer(meta: dict | None):
    source = "서버(API)에서 받음" if server_is_up() else "서버 없이 데이터 파일을 직접 읽음"
    file_name = (meta or {}).get("data_file", "-")
    html(f'<div class="g-foot">출처: 건강보험심사평가원 병원정보서비스, 행정안전부 주민등록 연령별 인구(KOSIS)'
         f'<br>데이터 파일: {file_name} · {source}</div>')


def clear_filters():
    st.session_state["sido_pick"] = None
    st.session_state["keyword"] = ""


def go_main():
    st.query_params.pop("code", None)
    for key in [k for k in st.session_state if str(k).startswith("sido_map_")]:
        del st.session_state[key]  # 지도에서 누른 시군구를 지워야 메인에 머무름



# ---------------------------------------------------------------------------
# 지도: 시군구 경계(data/reference/sigungu_boundaries.geojson) + 의원 좌표(XPos·YPos)
# 경계선과 점은 이 컴퓨터에서 그리고, 배경 지도(CARTO)만 인터넷에서 받습니다.
# 인터넷이 막혀도 경계선과 점은 보입니다. API 키는 필요 없습니다.
# ---------------------------------------------------------------------------

TEAL, INK, CORAL = [46, 156, 138], [30, 77, 71], [231, 111, 81]
LOW, HIGH, EMPTY = [30, 110, 98], [205, 237, 228], [239, 228, 214]
TOOLTIP_STYLE = {"backgroundColor": "#FFFDF9", "color": "#1E4D47", "border": "1px solid #EFE4D6",
                 "borderRadius": "8px", "fontFamily": "Noto Sans KR, sans-serif", "fontSize": "13px"}


@st.cache_data(show_spinner=False)
def load_boundaries():
    """(코드 → 경계, (시도 줄임, 시군구) → 경계). 파일이 없으면 빈 사전"""
    if not BOUNDARY_PATH.exists():
        return {}, {}
    with open(BOUNDARY_PATH, encoding="utf-8") as stream:
        features = json.load(stream)["features"]
    by_code = {f["properties"]["code"]: f for f in features}
    by_name = {(sido_key(f["properties"]["sido"]), f["properties"]["sigungu"]): f for f in features}
    return by_code, by_name


def region_rings(region: dict) -> list[list]:
    """시군구 하나의 경계(바깥선 + 구멍) 목록. 2026년 새 구는 옛 지역 경계로 대신합니다."""
    by_code, by_name = load_boundaries()
    key = (sido_key(region["sido"]), region["sigungu"])
    if region["code"] in by_code:
        features = [by_code[region["code"]]]
    elif key in FORMER_AREAS:
        features = [by_code[c] for c in FORMER_AREAS[key] if c in by_code]
    else:
        features = [by_name[key]] if key in by_name else []
    polygons = []
    for f in features:
        geometry = f["geometry"]
        polygons += [geometry["coordinates"]] if geometry["type"] == "Polygon" else geometry["coordinates"]
    return polygons


def shade(rate: float | None, low: float, high: float) -> list[int]:
    """1만 명당 의원 수가 낮을수록 진한 청록 (막대 차트와 같은 색)"""
    if rate is None or pd.isna(rate):
        return EMPTY + [230]
    t = 0.5 if high == low else (rate - low) / (high - low)
    return [round(a + (b - a) * t) for a, b in zip(LOW, HIGH)] + [230]


def fit_view(points: list[list[float]], width: int, height: int, fallback=(37.5665, 126.978)) -> pdk.ViewState:
    """점들이 지도 칸(width×height 픽셀)에 꽉 차게 보이는 위치·확대 단계"""
    if not points:
        return pdk.ViewState(latitude=fallback[0], longitude=fallback[1], zoom=10)
    lons, lats = [p[0] for p in points], [p[1] for p in points]
    merc = lambda lat: math.log(math.tan(math.pi / 4 + math.radians(lat) / 2))
    dx = max(max(lons) - min(lons), 1e-4) / 360
    dy = max(merc(max(lats)) - merc(min(lats)), 1e-4) / (2 * math.pi)
    zoom = min(math.log2(width / 512 / dx), math.log2(height / 512 / dy)) - 0.25  # 가장자리 여백
    center_lat = math.degrees(2 * math.atan(math.exp((merc(max(lats)) + merc(min(lats))) / 2)) - math.pi / 2)
    return pdk.ViewState(latitude=center_lat, longitude=(max(lons) + min(lons)) / 2, zoom=min(zoom, 14))


def deck(layers, view, tooltip_html: str) -> pdk.Deck:
    return pdk.Deck(layers=layers, initial_view_state=view, map_style=pdk.map_styles.CARTO_LIGHT,
                    tooltip={"html": tooltip_html, "style": TOOLTIP_STYLE})


def sido_map(items: list[dict], sido: str):
    """메인 화면: 시도 안 시군구를 1만 명당 의원 수로 색칠. 누르면 상세로 이동"""
    rates = [r["clinics_per_10k"] for r in items
             if r["clinics_per_10k"] is not None and (r["child_pop"] or 0) >= MIN_CHILD_POP]
    low, high = (min(rates), max(rates)) if rates else (0, 1)
    shapes, points = [], []
    for r in items:
        ranked = r["clinics_per_10k"] is not None and (r["child_pop"] or 0) >= MIN_CHILD_POP
        label = fmt_rate(r["clinics_per_10k"]) if ranked else "순위 제외"
        for polygon in region_rings(r):
            shapes.append({"polygon": polygon, "code": r["code"], "name": r["sigungu"], "rate": label,
                           "clinics": fmt_int(r["clinic_count"]), "pop": fmt_int(r["child_pop"]),
                           "fill": shade(r["clinics_per_10k"] if ranked else None, low, high)})
            points += polygon[0]
    if not shapes:
        st.info("이 시도의 경계 파일이 없어 지도를 그릴 수 없어요.")
        return
    layer = pdk.Layer("PolygonLayer", shapes, id="regions", get_polygon="polygon", get_fill_color="fill",
                      get_line_color=[255, 253, 249], line_width_min_pixels=1.2, stroked=True, filled=True,
                      pickable=True, auto_highlight=True, highlight_color=[231, 111, 81, 160])
    event = st.pydeck_chart(
        deck([layer], fit_view(points, 780, 440), "<b>{name}</b><br>1만 명당 <b>{rate}</b><br>의원 {clinics}곳 · 소아 {pop}명"),
        height=440, on_select="rerun", selection_mode="single-object", key=f"sido_map_{sido}")
    picked = (event.selection.objects or {}).get("regions") if event and event.selection else None
    if picked:
        st.query_params["code"] = picked[0]["code"]
        st.rerun()


def map_pick(key: str, layer_id: str, field: str):
    """지도에서 누른 대상의 field 값 (아직 안 눌렀으면 None)"""
    state = st.session_state.get(key)
    try:
        objects = state["selection"]["objects"].get(layer_id) or []
    except (KeyError, TypeError, AttributeError):
        return None
    return objects[0].get(field) if objects else None


def clinic_map(region: dict, clinics: pd.DataFrame, picked: str | None, key: str):
    """상세 화면: 선택한 시군구 경계 + 맞닿은 시군구 + 의원 점(고른 의원은 산호색)"""
    layers, points = [], []
    neighbor_shapes = [{"polygon": p, "name": n["sigungu"], "rate": fmt_rate(n["clinics_per_10k"])}
                       for n in region.get("neighbors") or [] for p in region_rings(n)]
    if neighbor_shapes:
        layers.append(pdk.Layer("PolygonLayer", neighbor_shapes, id="neighbors", get_polygon="polygon",
                                get_fill_color=[255, 253, 249, 150], get_line_color=[159, 208, 197],
                                line_width_min_pixels=1, stroked=True, filled=True))
    own = [{"polygon": p} for p in region_rings(region)]
    if own:
        layers.append(pdk.Layer("PolygonLayer", own, id="region", get_polygon="polygon",
                                get_fill_color=[191, 230, 220, 110], get_line_color=TEAL,
                                line_width_min_pixels=2.5, stroked=True, filled=True))
        points = [pt for shape_ in own for pt in shape_["polygon"][0]]

    dots = clinics.dropna(subset=["latitude", "longitude"]) if {"latitude", "longitude"} <= set(clinics.columns) \
        else pd.DataFrame()
    if not dots.empty:
        dots = dots.assign(
            opened=dots["opened_date"].map(fmt_date),
            doctors=dots["doctor_count"].map(fmt_int) if "doctor_count" in dots else "-",
        )
        # radius_units 문자열은 pydeck이 식으로 바꿔 버려서, 최소 픽셀 크기로 점 크기를 정합니다.
        style = dict(get_position=["longitude", "latitude"], get_line_color=[255, 255, 255], get_radius=1,
                     stroked=True, line_width_min_pixels=1.5, pickable=True, auto_highlight=True,
                     highlight_color=CORAL + [255])
        layers.append(pdk.Layer("ScatterplotLayer", dots[dots["clinic_name"] != picked], id="clinics",
                                get_fill_color=TEAL + [235], radius_min_pixels=7, **style))
        if picked in set(dots["clinic_name"]):
            layers.append(pdk.Layer("ScatterplotLayer", dots[dots["clinic_name"] == picked], id="picked",
                                    get_fill_color=CORAL + [255], radius_min_pixels=11, **style))
        if not points:
            points = dots[["longitude", "latitude"]].values.tolist()
    if not layers:
        st.info("경계 파일과 좌표가 없어 지도를 그릴 수 없어요.")
        return
    st.pydeck_chart(deck(layers, fit_view(points, 560, 420), "<b>{clinic_name}</b><br>개설 {opened} · 의사 {doctors}명"),
                    height=420, on_select="rerun", selection_mode="single-object", key=key)


# ---------------------------------------------------------------------------
# 메인 화면
# ---------------------------------------------------------------------------


def main_page(meta):
    html(f"""<div class="g-hero g-banner">{BANNER}<div class="txt"><h1>아이 수에 비해 소아과가 부족한 곳을 찾아요</h1>
<p>시군구별 소아(0~14세) 1만 명당 소아청소년과 의원 수를 비교해 개원 후보지를 좁혀 드려요.</p></div></div>""")

    sido_list, err = fetch("/sido")
    if err:
        stop_with_guide(err)
    sido_list = sido_list["items"]

    left, right = st.columns([1.05, 3], gap="medium")
    with left:
        with st.container(border=True):
            html('<h3 style="margin:0;font-size:20px;white-space:nowrap"><span style="color:#2E9C8A;opacity:.75;font-weight:900;font-size:28px;margin-right:6px">01</span>관심 지역 고르기</h3>')
            if "sido_pick" not in st.session_state:  # 처음 열 때만 주소(?sido=)나 서울로 채움
                chosen = st.query_params.get("sido", "서울특별시")
                st.session_state["sido_pick"] = chosen if chosen in sido_list else sido_list[0]
            sido = st.selectbox("시도", sido_list, key="sido_pick", placeholder="시도를 고르세요")
            if sido:
                st.query_params["sido"] = sido
            else:
                st.query_params.pop("sido", None)
            keyword = st.text_input("시군구 이름 검색 (선택)", placeholder="예: 서대문", key="keyword").strip()
            top_n = st.slider("몇 위까지 볼까요", 5, 50, 10, step=5)
            st.button("필터 모두 지우기", on_click=clear_filters)
            html('<div class="g-note">데이터: /sido, /regions</div>')
        html("""<div class="g-card"><h3>지표 설명</h3>
<p><b>소아 1만 명당 소아청소년과 의원 수</b><br>= 의원 수 ÷ 0~14세 인구 × 10,000</p>
<p style="color:#6B7A77">낮을수록 아이 수에 비해 소아과가 부족한 지역이에요.</p></div>""")
        html(f"""<div class="g-card g-warn"><h3>예외 처리 (요건정의서)</h3>
<p>소아 인구 {MIN_CHILD_POP:,}명 미만 지역은 순위에서 빼고 따로 표시해요.</p>
<p>인구가 0이거나 매핑에 실패한 지역은 "데이터 없음"으로 표시해요.</p></div>""")

    # 필터 아래, 숫자 카드·표·차트 위에서 먼저 확인 (13주차 예외 처리)
    if not sido:
        right.info("**시도가 선택되지 않았어요.**  \n→ 왼쪽 「01 관심 지역 고르기」에서 시도를 골라 주세요.", icon="👈")
        st.stop()
    all_regions, err = fetch("/regions", sido=sido, min_child_pop=0, limit=300)
    if err:
        stop_with_guide(err, right)
    sido_items = all_regions["items"]
    all_items = [r for r in sido_items if keyword in r["sigungu"]] if keyword else sido_items
    ranked = [r for r in all_items if (r["child_pop"] or 0) >= MIN_CHILD_POP and r["clinics_per_10k"] is not None]
    excluded = [r for r in all_items if r not in ranked]
    avg = sido_average(sido_items)
    if not all_items:
        right.warning(f"**{sido}에서 '{keyword}'(이)가 들어간 시군구가 없어요.**  \n"
                      "→ 검색어를 지우거나 다른 시도를 골라 주세요.", icon="🔎")
        st.stop()
    if not ranked:
        right.warning(f"**순위에 넣을 시군구가 없어요.** 조건에 맞는 {len(all_items)}곳이 모두 소아 인구 "
                      f"{MIN_CHILD_POP:,}명 미만이거나 데이터가 없어요.  \n→ 검색어를 지우거나 다른 시도를 골라 주세요.", icon="🔎")
        st.stop()

    with right:
        c1, c2, c3 = st.columns(3)
        c1.markdown(kpi("pin", "시군구 수", f"{len(all_items):,}", f"순위 대상 {len(ranked):,}곳"), unsafe_allow_html=True)
        c2.markdown(kpi("clinic", "소아청소년과 의원",
                        f"{sum(r['clinic_count'] or 0 for r in all_items):,}곳"), unsafe_allow_html=True)
        c3.markdown(kpi("people", "시도 평균 (1만 명당)", fmt_rate(avg), "시도 전체 의원 ÷ 시도 전체 소아"),
                    unsafe_allow_html=True)

        table_col, chart_col = st.columns([2, 1], gap="medium")
        with table_col, st.container(border=True):
            html('<h3 style="margin:0 0 8px"><span style="color:#2E9C8A;opacity:.75;font-weight:900;font-size:30px;margin-right:8px">02</span>'
                 '개원 후보지 순위 <span style="font-size:14px;font-weight:400;color:#6B7A77">1만 명당 의원 수가 낮은 순</span></h3>')
            ranking_table(ranked[:top_n], sido)
            html("<div class=\"g-note\">데이터: 심평원 의원 수(yadmNm에 '소아') + KOSIS 0~14세 인구</div>")
            with st.expander(f"순위에서 뺀 지역 {len(excluded)}곳 · 소아 인구 {MIN_CHILD_POP:,}명 미만 또는 데이터 없음"):
                if excluded:
                    chips = "".join(
                        f'<span class="g-chip">{r["sigungu"]} · '
                        + (f'소아 {fmt_int(r["child_pop"])}명' if r["child_pop"] else "데이터 없음") + "</span>"
                        for r in excluded)
                    html(chips)
                else:
                    st.caption("이 시도에는 뺀 지역이 없어요.")
        with chart_col, st.container(border=True):
            html('<h3 style="margin:0 0 4px;font-size:20px;white-space:nowrap">지역별 지표 비교</h3>')
            st.caption("막대가 짧을수록(색이 진할수록) 소아과가 부족해요. 점선은 시도 평균.")
            indicator_chart(ranked, avg)

        with st.container(border=True):
            html(f'<h3 style="margin:0 0 4px">지도로 보기 <span style="font-size:14px;font-weight:400;color:#6B7A77">'
                 f'색이 진할수록 소아과가 부족 · 시군구를 누르면 상세로 이동</span></h3>')
            sido_map(sido_items, sido)
            html('<div class="g-note">데이터: 1만 명당 의원 수 · 시군구 경계(통계청 SGIS 공개본) · 회색 = 순위 제외 · 배경 지도 © CARTO, OpenStreetMap</div>')


def ranking_table(rows: list[dict], sido: str):
    if not rows:
        st.info("순위에 넣을 지역이 없어요.")
        return
    body = "".join(
        f'<tr><td class="rank">{i}</td><td>{r["sigungu"]}</td><td class="r">{fmt_int(r["child_pop"])}</td>'
        f'<td class="r">{fmt_int(r["clinic_count"])}</td><td class="r val">{fmt_rate(r["clinics_per_10k"])}</td>'
        f'<td class="r btn"><a class="g-btn" target="_self" href="?{urlencode({"sido": sido, "code": r["code"]})}">상세 보기 →</a></td></tr>'
        for i, r in enumerate(rows, start=1))
    html(f'''<div class="g-wrap"><table class="g-table"><tr><th>순위</th><th>시군구</th><th class="r">소아 인구</th>
<th class="r">의원 수</th><th class="r">1만 명당</th><th></th></tr>{body}</table></div>''')


def indicator_chart(ranked: list[dict], avg: float | None):
    if not ranked:
        st.info("표시할 지역이 없어요.")
        return
    df = pd.DataFrame(ranked)[["sigungu", "clinics_per_10k"]]
    height = max(260, 24 * len(df))
    bars = alt.Chart(df).mark_bar(cornerRadiusEnd=3).encode(
        x=alt.X("clinics_per_10k:Q", title="소아 1만 명당 의원 수"),
        y=alt.Y("sigungu:N", sort="x", title=None, axis=alt.Axis(labelOverlap=False, labelFontSize=12)),
        color=alt.Color("clinics_per_10k:Q", scale=alt.Scale(range=["#1E6E62", "#CDEDE4"]), legend=None),
        tooltip=[alt.Tooltip("sigungu:N", title="시군구"), alt.Tooltip("clinics_per_10k:Q", title="1만 명당")],
    )
    layers = [bars]
    if avg is not None:
        layers.append(alt.Chart(pd.DataFrame({"avg": [avg]})).mark_rule(strokeDash=[4, 4], color="#C0392B")
                      .encode(x="avg:Q"))
    chart = alt.layer(*layers).properties(height=height).configure_view(stroke=None).configure(
        font="Noto Sans KR", background="transparent")
    st.altair_chart(chart, width="stretch")


# ---------------------------------------------------------------------------
# 상세 화면
# ---------------------------------------------------------------------------


def detail_page(code: str, meta):
    st.button("‹ 후보지 순위로 돌아가기", on_click=go_main)
    d, err = fetch(f"/regions/{code}")
    if err:
        stop_with_guide(err)

    html(f"""<div class="g-hero" style="padding-bottom:64px"><span class="num" style="color:#2E9C8A;font-weight:900;font-size:42px;margin-right:14px;vertical-align:middle">03</span>
<span style="display:inline-block;vertical-align:middle"><h1 style="margin:0">{d['sido']} {d['sigungu']}</h1>
<p>개원 후보지 상세</p></span>{WAVE}</div>""")

    same_sido, _ = fetch("/regions", sido=d["sido"], min_child_pop=0, limit=300)
    items = same_sido["items"] if same_sido else []
    avg = sido_average(items)
    ranked = [r for r in items if (r["child_pop"] or 0) >= MIN_CHILD_POP and r["clinics_per_10k"] is not None]
    rank = next((i for i, r in enumerate(ranked, start=1) if r["code"] == code), None)

    rate = d["clinics_per_10k"]
    if rate is None or avg is None:
        compare = "시도 평균과 비교할 수 없음"
    else:
        word = "낮음" if rate < avg else ("높음" if rate > avg else "같음")
        compare = f"시도 평균 {avg:.2f}보다 {word}"
    if rank:
        compare += f" · 시도 내 {rank}위/{len(ranked)}"
    elif (d["child_pop"] or 0) < MIN_CHILD_POP:
        compare += f" · 소아 {MIN_CHILD_POP:,}명 미만이라 순위 제외"

    c1, c2, c3, c4 = st.columns(4)
    c1.markdown(kpi("people", "0~14세 인구", f"{fmt_int(d['child_pop'])}명"), unsafe_allow_html=True)
    c2.markdown(kpi("clinic", "소아청소년과 의원", f"{fmt_int(d['clinic_count'])}곳"), unsafe_allow_html=True)
    c3.markdown(kpi("pulse", "1만 명당 의원 수", fmt_rate(rate), compare), unsafe_allow_html=True)
    c4.markdown(kpi("cal", "최근 3년 개원", f"{fmt_int(d.get('recent_3yr_openings'))}곳"), unsafe_allow_html=True)

    clinics = pd.DataFrame(d.get("clinics") or [])
    map_key, pick_key = f"clinic_map_{code}", f"clinic_pick_{code}"
    clicked = map_pick(map_key, "clinics", "clinic_name")
    if clicked and clicked != st.session_state.get(f"{map_key}_last"):
        st.session_state[pick_key] = clicked  # 지도에서 누른 의원 → 목록 선택
    st.session_state[f"{map_key}_last"] = clicked
    picked = st.session_state.get(pick_key)
    names = list(clinics["clinic_name"]) if not clinics.empty else []
    if picked not in names:
        picked = None

    map_col, list_col = st.columns([1.35, 1], gap="medium")
    with map_col, st.container(border=True):
        html('<h3 style="margin:0 0 8px">기존 소아청소년과 위치 <span style="font-size:14px;font-weight:400;color:#6B7A77">'
             '점을 누르면 목록에서 찾아 줘요</span></h3>')
        clinic_map(d, clinics, picked, map_key)
        html('<div class="g-note">데이터: XPos·YPos (좌표) · 시군구 경계(통계청 SGIS 공개본) · 배경 지도 © CARTO, OpenStreetMap</div>')
    with list_col, st.container(border=True):
        html(f'<h3 style="margin:0 0 8px">의원 목록 <span style="font-size:14px;font-weight:400;color:#6B7A77">{len(clinics)}곳 · 개설일 최근 순</span></h3>')
        if clinics.empty:
            st.info("이 지역에는 이름에 '소아'가 들어간 의원이 없어요.")
        else:
            st.selectbox("지도에서 볼 의원", names, index=None, key=pick_key, placeholder="의원을 고르면 지도에 산호색으로 표시돼요")
            picked = st.session_state.get(pick_key)
            has_doctor = "doctor_count" in clinics
            rows = "".join(
                f'<tr class="{"pick" if c["clinic_name"] == picked else ""}"><td>{c["clinic_name"]}</td><td>{fmt_date(c["opened_date"])}</td>'
                f'<td class="r">{fmt_int(c["doctor_count"]) if has_doctor else "-"}</td></tr>'
                for _, c in clinics.iterrows())
            html(f'<div style="max-height:350px;overflow-y:auto"><table class="g-table"><tr><th>의원명</th><th>개설일</th>'
                 f'<th class="r">의사 수</th></tr>{rows}</table></div>')
            if not has_doctor:
                st.caption("이 데이터 파일에는 의사 수(drTotCnt) 열이 없어 '-'로 표시합니다.")
        html('<div class="g-note">데이터: yadmNm, estbDd, drTotCnt</div>')

    with st.container(border=True):
        html('<h3 style="margin:0 0 4px">연도별 개원 수 <span style="font-size:14px;font-weight:400;color:#6B7A77">최근 10년 · 경쟁이 늘고 있는지 확인</span></h3>')
        years = d.get("openings_by_year")
        if years:
            ydf = pd.DataFrame(years)
            ydf["year"] = ydf["year"].astype(str)
            chart = alt.Chart(ydf).mark_bar(color="#2E9C8A", cornerRadiusEnd=3).encode(
                x=alt.X("year:N", title=None, axis=alt.Axis(labelAngle=0)),
                y=alt.Y("count:Q", title="개원 수", axis=alt.Axis(tickMinStep=1)),
                tooltip=[alt.Tooltip("year:N", title="연도"), alt.Tooltip("count:Q", title="개원 수")],
            ).properties(height=240).configure_view(stroke=None).configure(font="Noto Sans KR", background="transparent")
            st.altair_chart(chart, width="stretch")
            st.caption(meta["notes"]["openings_by_year"] if meta else "")
        else:
            st.info("개설일 자료(clinics.csv)나 인구 기준월이 없어 그릴 수 없어요.")
        html('<div class="g-note">데이터: estbDd (개설일)</div>')

    with st.expander("보조 지표 (계획서 한계 대응방안) — 기본 순위는 바꾸지 않아요"):
        notes = (meta or {}).get("notes", {})
        neighbors = d.get("neighbors") or []
        rows = [
            ("맞닿은 시군구까지 합친 1만 명당", fmt_rate(d.get("clinics_per_10k_with_neighbors")),
             notes.get("clinics_per_10k_with_neighbors", "")),
            ("소아 1만 명당 의사 수", fmt_rate(d.get("doctors_per_10k")), notes.get("doctors_per_10k", "")),
            ("어린이·아동·키즈 이름 포함 1만 명당", fmt_rate(d.get("clinics_per_10k_broad")),
             notes.get("clinics_per_10k_broad", "")),
        ]
        body = "".join(f'<tr><td>{a}</td><td class="r val">{b}</td><td style="color:#6B7A77;font-size:13px">{c}</td></tr>'
                       for a, b, c in rows)
        html(f'<table class="g-table"><tr><th>지표</th><th class="r">값</th><th>설명</th></tr>{body}</table>')
        if neighbors:
            st.caption("맞닿은 시군구: " + ", ".join(
                f'{n["sigungu"]}({fmt_rate(n["clinics_per_10k"])})' for n in neighbors)
                + " · 샘플 데이터에서는 같은 파일 안에 있는 시군구만 합쳐져요.")
        st.caption("'계산 불가'는 데이터 파일에 그 열이 없다는 뜻이에요. clean.py 결과(data/processed)로 실행하면 채워져요.")


# ---------------------------------------------------------------------------

html(CSS)
meta, meta_err = fetch("/meta")
header(meta)
if meta_err:
    stop_with_guide(meta_err)

code = st.query_params.get("code")
if code:
    detail_page(code, meta)
else:
    main_page(meta)
footer(meta)
