import streamlit as st
import yfinance as yf
import pandas as pd
import plotly.graph_objects as go
import plotly.express as px
from datetime import timedelta
import requests

st.set_page_config(page_title="반도체 공급망 이슈 vs 주가 분석", layout="wide")

st.title("📊 반도체 공급망 이슈 & 주가 반응 분석")
st.caption("소재·부품·공정 관련 이슈가 반도체 기업 주가에 미치는 영향을 분석합니다")

# ---------------------------
# 뉴스 API 키 - 시크릿에서 읽어오기
# ---------------------------
naver_client_id = st.secrets.get("NAVER_CLIENT_ID", "")
naver_client_secret = st.secrets.get("NAVER_CLIENT_SECRET", "")
use_news = bool(naver_client_id and naver_client_secret)

@st.cache_data
def search_naver_news(keyword, client_id, client_secret, display=30):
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

def clean_html(text):
    return text.replace("<b>", "").replace("</b>", "").replace("&quot;", '"').replace("&amp;", "&")

# ---------------------------
# 기본 제공 사건 (빠른 선택용)
# ---------------------------
DEFAULT_EVENTS = {
    "2019 일본 수출규제 (7/4)": {"date": "2019-07-04", "keyword": "반도체 수출규제"},
    "2022 미국 반도체 수출통제 (10/7)": {"date": "2022-10-07", "keyword": "반도체 수출통제"},
    "2024 대만 지진 (4/3)": {"date": "2024-04-03", "keyword": "TSMC 지진"},
    "2020 코로나19 팬데믹 선언 (3/11)": {"date": "2020-03-11", "keyword": "반도체 코로나 공급망"},
    "2021 텍사스 한파 삼성 오스틴 셧다운 (2/16)": {"date": "2021-02-16", "keyword": "삼성 오스틴 공장 정전"},
    "2023 삼성 낸드 감산 발표 (4/7)": {"date": "2023-04-07", "keyword": "삼성전자 감산"},
}

# ---------------------------
# 반도체 관련 종목 유니버스 (확장)
# ---------------------------
STOCK_UNIVERSE = {
    # 한국 - 종합/메모리
    "삼성전자": "005930.KS",
    "SK하이닉스": "000660.KS",
    "DB하이텍": "000990.KS",
    # 한국 - 소재/부품/장비
    "동진쎄미켐": "005290.KS",
    "솔브레인": "357780.KS",
    "SK머티리얼즈에어플러스": "290690.KQ",
    "원익IPS": "240810.KQ",
    "테스": "095610.KQ",
    "피에스케이": "319660.KQ",
    "한미반도체": "042700.KS",
    "이오테크닉스": "039030.KQ",
    "리노공업": "058470.KQ",
    "케이씨텍": "281820.KQ",
    "유니테스트": "086390.KQ",
    "티씨케이": "064760.KQ",
    "하나머티리얼즈": "166090.KQ",
    # 미국 - 종합/설계/파운드리
    "TSMC (미국상장)": "TSM",
    "Intel": "INTC",
    "NVIDIA": "NVDA",
    "AMD": "AMD",
    "Qualcomm": "QCOM",
    "Broadcom": "AVGO",
    "Texas Instruments": "TXN",
    "Micron": "MU",
    "Marvell": "MRVL",
    "ON Semiconductor": "ON",
    "Analog Devices": "ADI",
    "Skyworks": "SWKS",
    # 미국 - 장비
    "Applied Materials": "AMAT",
    "Lam Research": "LRCX",
    "KLA Corporation": "KLAC",
    # 네덜란드 - 장비(EUV)
    "ASML": "ASML",
    # 일본 - 소재/장비
    "Tokyo Electron": "8035.T",
    "Shin-Etsu Chemical": "4063.T",
    "Sumco": "3436.T",
    "Advantest": "6857.T",
    # 대만
    "UMC (연합미전)": "UMC",
    "ASE Technology": "ASX",
}

# ---------------------------
# 세션 상태 초기화
# ---------------------------
if "event_date" not in st.session_state:
    st.session_state.event_date = pd.to_datetime(DEFAULT_EVENTS["2019 일본 수출규제 (7/4)"]["date"])
if "event_keyword" not in st.session_state:
    st.session_state.event_keyword = DEFAULT_EVENTS["2019 일본 수출규제 (7/4)"]["keyword"]
if "event_label" not in st.session_state:
    st.session_state.event_label = "2019 일본 수출규제 (7/4)"

# ---------------------------
# 사이드바 - 사건 선택 방식
# ---------------------------
st.sidebar.header("1. 분석할 사건 정하기")
mode = st.sidebar.radio("사건 선택 방식", ["빠른 선택 (프리셋)", "뉴스 검색으로 찾기"])

if mode == "빠른 선택 (프리셋)":
    preset_name = st.sidebar.selectbox("사건 선택", list(DEFAULT_EVENTS.keys()))
    if st.sidebar.button("이 사건으로 분석하기"):
        st.session_state.event_date = pd.to_datetime(DEFAULT_EVENTS[preset_name]["date"])
        st.session_state.event_keyword = DEFAULT_EVENTS[preset_name]["keyword"]
        st.session_state.event_label = preset_name
        st.rerun()

else:
    if not use_news:
        st.sidebar.warning("뉴스 검색을 쓰려면 Secrets에 네이버 API 키 등록이 필요해요.")
    else:
        search_keyword = st.sidebar.text_input("사건 키워드로 검색", placeholder="예: 삼성 파운드리 수율")

        if search_keyword:
            news_data = search_naver_news(search_keyword, naver_client_id, naver_client_secret)

            if news_data and news_data.get("items"):
                items = news_data["items"]
                options = []
                for item in items:
                    try:
                        pub_date = pd.to_datetime(item["pubDate"]).date()
                    except Exception:
                        continue
                    title = clean_html(item["title"])
                    options.append((f"[{pub_date}] {title}", pub_date, title))

                if options:
                    labels = [o[0] for o in options]
                    selected_idx = st.sidebar.radio(
                        "관련 기사 중 사건을 대표하는 기사를 선택하세요",
                        range(len(labels)),
                        format_func=lambda i: labels[i],
                    )
                    if st.sidebar.button("이 기사 날짜로 분석하기"):
                        chosen_date, chosen_title = options[selected_idx][1], options[selected_idx][2]
                        st.session_state.event_date = pd.to_datetime(chosen_date)
                        st.session_state.event_keyword = search_keyword
                        st.session_state.event_label = f"{search_keyword} ({chosen_date})"
                        st.rerun()
                else:
                    st.sidebar.info("날짜를 파싱할 수 있는 기사가 없습니다.")
            else:
                st.sidebar.info("검색 결과가 없습니다. 다른 키워드로 시도해보세요.")

st.sidebar.markdown("---")
st.sidebar.markdown(f"**현재 선택된 사건**: {st.session_state.event_label}")
st.sidebar.markdown(f"**사건일**: {st.session_state.event_date.date()}")
st.sidebar.markdown(f"**뉴스 검색 키워드**: {st.session_state.event_keyword}")

event_date = st.session_state.event_date
event_keyword = st.session_state.event_keyword

# ---------------------------
# 사이드바 - 종목 & 기간 선택
# ---------------------------
st.sidebar.header("2. 비교할 기업 정하기")
selected_companies = st.sidebar.multiselect(
    "기업 검색 및 선택 (타이핑으로 검색 가능)",
    list(STOCK_UNIVERSE.keys()),
    default=["삼성전자", "SK하이닉스", "TSMC (미국상장)"],
)

st.sidebar.header("3. 분석 기간")
days_before = st.sidebar.slider("사건 이전 기간 (일)", 5, 60, 30)
days_after = st.sidebar.slider("사건 이후 기간 (일)", 5, 60, 30)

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

st.subheader(f"1️⃣ '{st.session_state.event_label}' 전후 주가 변동 비교 (정규화)")

fig = go.Figure()
data_dict = {}

for company in selected_companies:
    ticker = STOCK_UNIVERSE[company]
    df = get_stock_data(ticker, start_date, end_date)

    if df.empty or "Close" not in df.columns:
        st.warning(f"{company} 데이터를 가져오지 못했습니다. (티커: {ticker})")
        continue

    close = df["Close"].dropna()
    if close.empty:
        st.warning(f"{company} 종가 데이터가 없습니다.")
        continue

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
# 뉴스 트렌드
# ---------------------------
if use_news:
    st.subheader("3️⃣ 관련 뉴스 건수 추이")

    news_data = search_naver_news(event_keyword, naver_client_id, naver_client_secret, display=100)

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
                title=f"'{event_keyword}' 관련 뉴스 건수",
                labels={"date": "날짜", "count": "기사 건수"},
            )
            fig2.add_vline(x=event_date, line_dash="dash", line_color="red")
            st.plotly_chart(fig2, use_container_width=True)
        else:
            st.info("뉴스 날짜를 파싱하지 못했습니다.")
    else:
        st.info("뉴스 데이터를 가져오지 못했습니다.")
else:
    st.info("💡 뉴스 트렌드 분석을 보려면 Secrets에 네이버 API 키를 등록해주세요.")

# ---------------------------
# 원본 데이터
# ---------------------------
with st.expander("📄 원본 주가 데이터 보기"):
    for company in selected_companies:
        if company in data_dict:
            ticker = STOCK_UNIVERSE[company]
            st.write(f"**{company}** ({ticker})")
            st.dataframe(get_stock_data(ticker, start_date, end_date))
