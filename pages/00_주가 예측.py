import streamlit as st
import pandas as pd
from datetime import date, timedelta
from common import (
    STOCKS, FACTORS, search_naver_news, discover_todays_issues,
    load_events, init_event_db, find_similar_events,
)

st.set_page_config(page_title="오늘의 이슈", layout="wide")
init_event_db()

st.title("🗞️ 오늘의 이슈 & 참고 예측")
st.caption("최근 3일 내 반도체 관련 이슈를 AI가 찾아서, 저장된 과거 사건들과 비교합니다")

naver_id = st.secrets.get("NAVER_CLIENT_ID", "")
naver_secret = st.secrets.get("NAVER_CLIENT_SECRET", "")
solar_key = st.secrets.get("SOLAR_API_KEY", "")

if not (naver_id and naver_secret and solar_key):
    st.error("Secrets에 NAVER_CLIENT_ID, NAVER_CLIENT_SECRET, SOLAR_API_KEY를 등록해주세요.")
    st.stop()

st.info("⚠️ 이 페이지는 미래를 예측하지 않습니다. 과거 유사 사건들의 반응 범위를 '참고 정보'로만 제공합니다.")

if st.button("🔍 오늘의 이슈 찾기 (최근 3일)"):
    today = date.today()
    three_days_ago = today - timedelta(days=3)

    search_terms = ["반도체", "삼성전자 반도체", "SK하이닉스", "TSMC", "엔비디아", "인텔 반도체"]
    all_articles = []
    seen_titles = set()
    with st.spinner("최근 3일 반도체 관련 뉴스 수집 중..."):
        for term in search_terms:
            articles = search_naver_news(term, naver_id, naver_secret, sort="date", display=20)
            for a in articles:
                if a["date"] >= str(three_days_ago) and a["title"] not in seen_titles:
                    all_articles.append(a)
                    seen_titles.add(a["title"])

    if not all_articles:
        st.warning("최근 3일 내 관련 뉴스를 찾지 못했습니다.")
        st.session_state.todays_issues = []
    else:
        articles_text = "\n".join(f"- [{a['date']}] {a['title']}" for a in all_articles[:60])
        with st.spinner("Solar AI가 이슈를 분류하는 중..."):
            issues = discover_todays_issues(articles_text, str(today), solar_key)
        st.session_state.todays_issues = issues

if st.session_state.get("todays_issues") is not None:
    issues = st.session_state.todays_issues
    past_events = load_events()

    if not issues:
        st.info("오늘 기준으로 뚜렷한 이슈를 찾지 못했습니다.")

    for issue in issues:
        st.markdown("---")
        factor_labels = [FACTORS.get(f, f) for f in issue.get("factors", [])]
        st.subheader(f"📌 {issue.get('name', '이슈')} ({issue.get('date', '?')})")
        st.write(f"**유형**: {', '.join(factor_labels) if factor_labels else '분류 안 됨'}")
        st.write(issue.get("description", ""))

        if not past_events:
            st.caption("아직 저장된 과거 사건이 없어 비교할 수 없습니다. 홈 화면에서 사건을 분석하고 저장해보세요.")
            continue

        top_matches = find_similar_events(issue.get("factors", []), past_events, k=3)

        if not top_matches:
            st.caption("요인이 겹치는 과거 사건이 없어 참고할 사례가 부족합니다.")
            continue

        st.write("**유사한 과거 사건 (요인 기준, NearestNeighbors)**")
        for sim, e in top_matches:
            warn = " ⚠️ 동일 날짜에 다른 사건도 있었던 혼재 사례" if e["multi_event_day"] else ""
            st.markdown(f"- **{e['event_name']}** ({e['event_date']}) — 유사도 {sim:.0%}{warn}")
            rows = []
            for company, changes in e["stock_changes"].items():
                rows.append({
                    "기업": company,
                    "당시 최종 변동률(%)": changes["final_change_pct"],
                    "당시 최대 하락폭(%)": changes["max_drop_pct"],
                })
            st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)
