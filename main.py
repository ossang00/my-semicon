import streamlit as st
import pandas as pd
import plotly.graph_objects as go
from datetime import date
from common import (
    STOCKS, FACTORS, search_event_articles,
    get_event_date_answer, extract_date_from_answer,
    suggest_factors, discover_related_events,
    analyze_stocks, save_event, load_events, init_event_db,
)

st.set_page_config(page_title="반도체 이슈 분석", layout="wide")
init_event_db()

st.title("📊 반도체 이슈와 주가 흐름")
st.caption("사건 키워드를 검색하면 정확한 발생일을 찾고, 대형주 주가 반응을 분석합니다")

naver_id = st.secrets.get("NAVER_CLIENT_ID", "")
naver_secret = st.secrets.get("NAVER_CLIENT_SECRET", "")
solar_key = st.secrets.get("SOLAR_API_KEY", "")

if not (naver_id and naver_secret):
    st.error("Secrets에 NAVER_CLIENT_ID, NAVER_CLIENT_SECRET을 등록해주세요.")
    st.stop()
if not solar_key:
    st.error("Secrets에 SOLAR_API_KEY를 등록해주세요.")
    st.stop()

CONFIDENCE_LABELS = {"high": "높음", "medium": "보통", "low": "낮음"}
CONFIDENCE_EMOJI = {"high": "🟢", "medium": "🟡", "low": "🔴"}
DEFAULT_COMPANIES = ["삼성전자", "SK하이닉스", "TSMC", "NVIDIA"]

# ---------------------------
# 세션 상태 초기화
# ---------------------------
for key in ["active_event", "raw_answer", "date_suggestion", "date_articles",
            "confirmed_event", "factor_suggestion", "related_candidates"]:
    if key not in st.session_state:
        st.session_state[key] = None


def run_date_lookup(event_name):
    st.session_state.active_event = event_name
    st.session_state.confirmed_event = None
    articles = search_event_articles(event_name, naver_id, naver_secret)
    st.session_state.date_articles = articles

    raw_answer = get_event_date_answer(event_name, articles, solar_key)
    st.session_state.raw_answer = raw_answer

    st.session_state.date_suggestion = extract_date_from_answer(raw_answer, solar_key)


# ---------------------------
# 1. 사건 검색
# ---------------------------
st.subheader("1️⃣ 사건 검색")
keyword = st.text_input("사건 키워드를 입력하세요", placeholder="예: 삼성전자 노조 파업")

col1, col2 = st.columns([1, 1])
with col1:
    if st.button("🔍 정확한 날짜 찾기", disabled=not keyword):
        with st.spinner("답변을 확인하는 중..."):
            run_date_lookup(keyword)

with col2:
    if st.button("🔎 관련 사건 더보기", disabled=not keyword):
        with st.spinner("관련 사건들을 찾는 중..."):
            st.session_state.related_candidates = discover_related_events(keyword, solar_key)

# ---------------------------
# 답변 원문 + 추출된 날짜 표시
# ---------------------------
if st.session_state.raw_answer:
    event_name_for_key = st.session_state.active_event
    date_key = f"date_input_{event_name_for_key}"

    with st.expander("🧠 답변 원문 보기", expanded=False):
        st.write(st.session_state.raw_answer)

    result = st.session_state.date_suggestion or {}
    if "error" in result:
        st.error(f"날짜 추출 중 오류: {result['error']}")
        default_date = date.today()
    else:
        confidence = result.get("confidence", "")
        emoji = CONFIDENCE_EMOJI.get(confidence, "⚪")
        label = CONFIDENCE_LABELS.get(confidence, "알 수 없음")
        raw_date = result.get("date")

        if raw_date and raw_date != "null":
            try:
                default_date = pd.to_datetime(raw_date).date()
                st.write(f"**추정 날짜**: {default_date}  ·  **신뢰도**: {emoji} {label}")
            except Exception:
                default_date = date.today()
                st.warning("날짜 형식을 해석하지 못했습니다. 위 답변 원문을 확인하고 직접 입력해주세요.")
        else:
            default_date = date.today()
            st.warning("날짜를 특정하지 못했습니다. 위 답변 원문을 확인하고 직접 입력해주세요.")

    articles = st.session_state.date_articles or []
    if articles:
        with st.expander(f"📰 참고 기사 보기 ({len(articles)}개)"):
            for a in articles:
                if a.get("link"):
                    st.markdown(f"- **[{a['date']}]** [{a['title']}]({a['link']})  \n  {a['description']}")
                else:
                    st.markdown(f"- **[{a['date']}]** {a['title']}  \n  {a['description']}")

    confirmed_date = st.date_input("사건 발생일 확인/수정", value=default_date, key=date_key)

    if st.button("✅ 이 날짜로 확정"):
        st.session_state.confirmed_event = {
            "name": event_name_for_key,
            "date": pd.to_datetime(confirmed_date),
        }
        with st.spinner("사건 유형 분류 중..."):
            st.session_state.factor_suggestion = suggest_factors(event_name_for_key, solar_key)
        st.rerun()

# ---------------------------
# 관련 사건 후보 표시
# ---------------------------
if st.session_state.related_candidates:
    st.markdown("---")
    st.subheader("🔎 관련 사건 후보")
    candidates = st.session_state.related_candidates
    labels = [f"{c.get('name', '?')} ({c.get('approx_date', '?')}) — {c.get('reason', '')}" for c in candidates]
    idx = st.radio("분석하고 싶은 사건을 선택하세요", range(len(labels)), format_func=lambda i: labels[i])

    if st.button("이 사건으로 날짜 찾기"):
        chosen_name = candidates[idx]["name"]
        with st.spinner("답변을 확인하는 중..."):
            run_date_lookup(chosen_name)
        st.rerun()

# ---------------------------
# 2. 확정된 사건 → 주가 분석
# ---------------------------
if st.session_state.confirmed_event:
    st.markdown("---")
    event_name = st.session_state.confirmed_event["name"]
    event_date = st.session_state.confirmed_event["date"]

    st.subheader(f"2️⃣ '{event_name}' ({event_date.date()}) 주가 반응 분석")

    selected_companies = st.multiselect(
        "비교할 기업 선택 (화면에 표시할 기업만 고르면 됩니다)",
        list(STOCKS.keys()),
        default=DEFAULT_COMPANIES,
    )
    c1, c2 = st.columns(2)
    with c1:
        days_before = st.slider("사건 이전 기간 (일)", 5, 60, 30)
    with c2:
        days_after = st.slider("사건 이후 기간 (일)", 5, 60, 30)

    if selected_companies:
        normalized_dict, summary_rows = analyze_stocks(selected_companies, event_date, days_before, days_after)

        if normalized_dict:
            fig = go.Figure()
            for company, series in normalized_dict.items():
                fig.add_trace(go.Scatter(x=series.index, y=series.values, mode="lines", name=company))
            fig.add_vline(x=event_date, line_dash="dash", line_color="red",
                          annotation_text="사건 발생일", annotation_position="top")
            fig.update_layout(xaxis_title="날짜", yaxis_title="정규화 주가 (사건일=100)",
                              hovermode="x unified", height=500)
            st.plotly_chart(fig, use_container_width=True)
            st.dataframe(pd.DataFrame(summary_rows), use_container_width=True)

            st.markdown("**사건 유형 태깅** (자동 제안, 확인/수정 가능)")
            suggested = st.session_state.factor_suggestion or []
            chosen_factors = []
            cols = st.columns(3)
            for i, (fkey, flabel) in enumerate(FACTORS.items()):
                with cols[i % 3]:
                    if st.checkbox(flabel, value=(fkey in suggested), key=f"factor_{fkey}"):
                        chosen_factors.append(fkey)

            st.caption("💾 저장하면 화면에 표시된 기업과 상관없이 10개 대형주 전체가 분석되어 저장됩니다.")

            if st.button("💾 이 분석 저장하기"):
                with st.spinner("10개 대형주 전체 데이터를 분석해서 저장하는 중..."):
                    _, full_summary_rows = analyze_stocks(
                        list(STOCKS.keys()), event_date, days_before, days_after
                    )
                    save_event(event_name, str(event_date.date()), chosen_factors, full_summary_rows)
                st.success(f"'{event_name}' 사건이 저장되었습니다. (현재 {len(load_events())}개 저장됨)")
        else:
            st.warning("주가 데이터를 가져오지 못했습니다.")
    else:
        st.warning("비교할 기업을 최소 1개 이상 선택해주세요.")

# ---------------------------
# 저장된 데이터 확인
# ---------------------------
st.markdown("---")
with st.expander(f"📄 저장된 사건 데이터 보기 ({len(load_events())}개)"):
    events = load_events()
    if events:
        rows = []
        for e in events:
            rows.append({
                "사건명": e["event_name"],
                "날짜": e["event_date"],
                "요인": ", ".join(FACTORS.get(f, f) for f in e["factors"]),
                "저장된 기업 수": len(e["stock_changes"]),
                "동일날짜 다중사건": "⚠️" if e["multi_event_day"] else "",
            })
        st.dataframe(pd.DataFrame(rows), use_container_width=True)
    else:
        st.write("아직 저장된 사건이 없습니다.")
