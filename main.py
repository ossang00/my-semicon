import streamlit as st
import yfinance as yf
import pandas as pd
import plotly.graph_objects as go
import plotly.express as px
from datetime import timedelta
import requests

st.set_page_config(page_title="반도체 공급망 이슈 vs 주가 분석", layout="wide")

st.title("📊 반도체 공급망 이슈 & 주가 반응 분석")
st.caption("소재·부품 공급망 이슈가 반도체 기업 주가에 미치는 영향을 분석합니다")

# ---------------------------
# 이벤트(사건) 정의
# ---------------------------
EVENTS = {
    "2019 일본 수출규제 (7/4)": {
        "date": "2019-07-04",
        "keyword": "반도체 수출규제",
        "description": "일본 정부가 불화수소, EUV 레지스트, 불화폴리이미드 등 3대 품목 수출규제 발표",
    },
    "2022 미국 반도체 수출통제 (10/7)": {
        "date": "2022-10-07",
        "keyword": "반도체 수출통제",
        "description": "미국 상무부, 첨단 반도체·장비 대중국 수출통제 발표",
    },
    "2024 대만 지진 (4/3)": {
        "date": "2024-04-03",
        "keyword": "TSMC 지진",
        "description": "대만 강진으로 TSMC 일부 공장 생산 차질",
    },
}

COMPANIES = {
    "삼성전자": "005930.KS",
    "SK하이닉스": "000660.KS",
    "TSMC": "TSM",
}

# ---------------------------
# 사이드바 설정
# ---------------------------
st.sidebar.header("설정")
event_name = st.sidebar.selectbox("분석할 사건 선택", list(EVENTS.keys()))
event = EVENTS[event_name]
event_date = pd.to_datetime(event["date"])

selected_companies = st.sidebar.multiselect(
    "비교할 기업 선택", list(COMPANIES.keys()), default=list(COMPANIES.keys())
)

days_before = st.sidebar.slider("사건 이전 기간 (일)", 5, 60, 30)
days_after = st.sidebar.slider("사건 이후 기간 (일)", 5, 60, 30)

st.sidebar.markdown("---")
st.sidebar.markdown(f"**선택된 사건**: {event_name}")
st.sidebar.markdown(f"**설명**: {event['description']}")

st.sidebar.markdown("---")
st.sidebar.subheader("뉴스 API (선택)")
st.sidebar.caption("developers.naver.com 에서 무료로 키 발급 가능")
naver_client_id = st.sidebar.text_input("Naver Client ID", type="password")
naver_client_secret = st.sidebar.text_input("Naver Client Secret", type="password")
use_news = bool(naver_client_id and naver_client_secret)

if not selected_companies:
    st.warning("사이드바에서 비교할 기업을 최소 1개 이상 선택해주세요.")
    st.stop()

# ---------------------------
# 주가 데이터 수집
# ---------------------------
@st.cache_data
def get_stock_data(ticker, start, end):
    df = yf.download(ticker, start=start, end=end, progress=False)
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)
    return df

start_date = event_date - timedelta(days=days_before)
end_date = event_date + timedelta(days=days_after)

st.subheader("1️⃣ 사건 전후 주가 변동 비교 (정규화)")

fig = go.Figure()
data_dict = {}

for company in selected_companies:
    ticker = COMPANIES[company]
    df = get_stock_data(ticker, start_date, end_date)

    if df.empty or "Close" not in df.columns:
        st.warning(f"{company} 데이터를 가져오지 못했습니다.")
        continue

    close = df["Close"].dropna()
    if close.empty:
        st.warning(f"{company} 종가 데이터가 없습니다.")
        continue

    # 사건일과 가장 가까운 거래일을 기준(100)으로 정규화
    idx = close.index.get_indexer([event_date], method="nearest")[0]
    base_price = close.iloc[idx]
    normalized = (close / base_price) * 100
    data_dict[company] = normalized

    fig.add_trace(go.Scatter(
        x=normalized.index, y=normalized.values,
        mode="lines", name=company
    ))

if data_dict:
    fig.add_vline(x=event_date, line_dash="dash", line_color="red",
                  annotation_text="사건 발생일", annotation_position="top")
    fig.update_layout(
        xaxis_title="날짜", yaxis_title="정규화 주가 (사건일=100)",
        hovermode="x unified", height=500,
    )
    st.plotly_chart(fig, use_container_width=True)
else:
    st.error("표시할 데이터가 없습니다.")
    st.stop()

# ---------------------------
# 변동률 요약 테이블
# ---------------------------
st.subheader("2️⃣ 사건 전후 변동률 요약")

summary_rows = []
for company, normalized in data_dict.items():
    before = normalized[normalized.index < event_date]
    after = normalized[normalized.index >= event_date]
    if len(before) == 0 or len(after) == 0:
        continue
    change_pct = after.iloc[-1] - 100
    max_drop = after.min() - 100
    summary_rows.append({
        "기업": company,
        "사건일 대비 최종 변동률(%)": round(change_pct, 2),
        "사건 후 최대 하락폭(%)": round(max_drop, 2),
    })

st.dataframe(pd.DataFrame(summary_rows), use_container_width=True)

# ---------------------------
# 뉴스 트렌드 (선택)
# ---------------------------
if use_news:
    st.subheader("3️⃣ 관련 뉴스 건수 추이")

    @st.cache_data
    def get_naver_news(keyword, client_id, client_secret, display=100):
        url = "https://openapi.naver.com/v1/search/news.json"
        headers = {
            "X-Naver-Client-Id": client_id,
            "X-Naver-Client-Secret": client_secret,
        }
        params = {"query": keyword, "display": display, "sort": "date"}
        res = requests.get(url, headers=headers, params=params, timeout=10)
        if res.status_code != 200:
            return None
        return res.json()

    news_data = get_naver_news(event["keyword"], naver_client_id, naver_client_secret)

    if news_data and news_data.get("items"):
        dates = []
        for item in news_data["items"]:
            try:
                dates.append(pd.to_datetime(item["pubDate"]).date())
            except Exception:
                continue

        if dates:
            news_df = pd.DataFrame({"date": pd.to_datetime(dates)})
            news_count = news_df.groupby("date").size().reset_index(name="count")

            fig2 = px.bar(
                news_count, x="date", y="count",
                title=f"'{event['keyword']}' 관련 뉴스 건수",
                labels={"date": "날짜", "count": "기사 건수"},
            )
            fig2.add_vline(x=event_date, line_dash="dash", line_color="red")
            st.plotly_chart(fig2, use_container_width=True)
        else:
            st.info("뉴스 날짜를 파싱하지 못했습니다.")
    else:
        st.info("뉴스 데이터를 가져오지 못했습니다. API 키를 확인해주세요.")
else:
    st.info("💡 사이드바에 네이버 뉴스 API 키를 입력하면 뉴스 트렌드 분석도 함께 볼 수 있어요.")

# ---------------------------
# 원본 데이터
# ---------------------------
with st.expander("📄 원본 주가 데이터 보기"):
    for company in selected_companies:
        if company in data_dict:
            ticker = COMPANIES[company]
            st.write(f"**{company}**")
            st.dataframe(get_stock_data(ticker, start_date, end_date))
