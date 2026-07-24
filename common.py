import streamlit as st
import yfinance as yf
import pandas as pd
import numpy as np
import requests
import json
from datetime import timedelta
from sklearn.neighbors import NearestNeighbors

# ---------------------------
# 상수 정의
# ---------------------------
STOCKS = {
    "삼성전자": "005930.KS",
    "SK하이닉스": "000660.KS",
    "TSMC": "TSM",
    "Intel": "INTC",
    "NVIDIA": "NVDA",
    "ASML": "ASML",
    "AMD": "AMD",
    "Qualcomm": "QCOM",
    "Micron": "MU",
    "Broadcom": "AVGO",
}

FACTORS = {
    "supply": "공급 차질형",
    "policy": "정책/규제형",
    "geopolitical": "지정학적 리스크형",
    "demand": "수요/업황형",
    "tech_positive": "기술/실적 호재형",
    "incident": "사고/오염형",
}

SOLAR_API_URL = "https://api.upstage.ai/v1/chat/completions"


# ---------------------------
# 네이버 뉴스 검색
# ---------------------------
@st.cache_data
def search_naver_news(keyword, client_id, client_secret, sort="sim", display=30):
    url = "https://openapi.naver.com/v1/search/news.json"
    headers = {
        "X-Naver-Client-Id": client_id,
        "X-Naver-Client-Secret": client_secret,
    }
    params = {"query": keyword, "display": display, "sort": sort}
    res = requests.get(url, headers=headers, params=params, timeout=10)
    if res.status_code != 200:
        return []
    items = res.json().get("items", [])
    articles = []
    for item in items:
        try:
            pub_date = pd.to_datetime(item["pubDate"]).date()
        except Exception:
            continue
        title = clean_html(item["title"])
        description = clean_html(item.get("description", ""))
        link = item.get("link", "") or item.get("originallink", "")
        articles.append({"date": str(pub_date), "title": title, "description": description, "link": link})
    return articles


def clean_html(text):
    return (text.replace("<b>", "").replace("</b>", "")
            .replace("&quot;", '"').replace("&amp;", "&"))


def search_event_articles(keyword, client_id, client_secret):
    articles_sim = search_naver_news(keyword, client_id, client_secret, sort="sim", display=30)
    articles_date = search_naver_news(keyword, client_id, client_secret, sort="date", display=30)
    combined = {}
    for a in articles_sim + articles_date:
        combined[a["title"]] = a
    result = list(combined.values())
    result.sort(key=lambda a: a["date"])
    return result


# ---------------------------
# Solar API 호출 — 일반 텍스트 응답
# ---------------------------
def call_solar_text(prompt, api_key, temperature=0.2):
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    payload = {
        "model": "solar-pro2",
        "messages": [{"role": "user", "content": prompt}],
        "temperature": temperature,
    }
    try:
        res = requests.post(SOLAR_API_URL, headers=headers, json=payload, timeout=30)
        res.raise_for_status()
        return res.json()["choices"][0]["message"]["content"]
    except Exception as e:
        return f"[오류] {e}"


# ---------------------------
# Solar API 호출 — JSON 구조화 응답
# ---------------------------
def call_solar_json(prompt, api_key, temperature=0.2):
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    payload = {
        "model": "solar-pro2",
        "messages": [{"role": "user", "content": prompt}],
        "temperature": temperature,
        "response_format": {"type": "json_object"},
    }
    try:
        res = requests.post(SOLAR_API_URL, headers=headers, json=payload, timeout=30)
        res.raise_for_status()
        content = res.json()["choices"][0]["message"]["content"]
        return json.loads(content)
    except Exception as e:
        return {"error": str(e)}


# ---------------------------
# 2단계 날짜 추정: 1) 자유 답변 받기 → 2) 그 답변에서 날짜만 추출
# ---------------------------
def get_event_date_answer(event_name, articles, api_key):
    """
    1단계: Solar에게 자유롭게 답변하도록 요청 (JSON 강제 없음).
    검색된 기사가 있으면 참고자료로 같이 주되, 모델 자체 지식도 함께 활용하도록 안내합니다.
    """
    if articles:
        lines = [f"- 날짜: {a['date']} / 제목: {a['title']}" for a in articles[:20]]
        article_context = "\n\n참고로 검색된 관련 기사 목록입니다 (있다면 참고하되, 없거나 관련 없어도 알고 있는 지식으로 답변하세요):\n" + "\n".join(lines)
    else:
        article_context = ""

    prompt = f""""{event_name}" 사건이 정확히 언제 발생했는지 알려주세요.
알고 있는 지식을 바탕으로 최대한 구체적인 날짜(연-월-일)를 답변해주세요.
정확한 일자까지는 모르더라도 아는 범위까지 답변하고, 얼마나 확신하는지도 말해주세요.
{article_context}"""

    return call_solar_text(prompt, api_key)


def extract_date_from_answer(answer_text, api_key):
    """
    2단계: 1단계의 자유 답변 텍스트에서 날짜와 확신도만 뽑아냅니다.
    이 단계는 '추론'이 아니라 '추출'이라 JSON 강제가 오히려 안정적으로 작동합니다.
    """
    prompt = f"""다음은 어떤 사건의 발생일에 대한 답변입니다:

---
{answer_text}
---

위 답변에서 언급된 사건 발생 날짜를 추출해주세요.
- 정확한 연-월-일이 나와있으면 그대로, 월까지만 나와있으면 일은 01로 채워서 표시하세요.
- 날짜를 특정할 수 없다고 답변했다면 date를 null로 표시하세요.
- 답변에서 스스로 표현한 확신 정도를 confidence로 판단하세요 (high/medium/low).

다음 JSON 형식으로만 답변하세요:
{{"date": "YYYY-MM-DD 또는 null", "confidence": "high 또는 medium 또는 low"}}"""

    return call_solar_json(prompt, api_key)


def suggest_factors(event_name, api_key):
    factor_desc = "\n".join(f"- {k}: {v}" for k, v in FACTORS.items())
    prompt = f"""사건명: {event_name}

이 사건을 아래 요인 카테고리 중 해당하는 것(1개 이상, 복수 선택 가능)으로 분류해주세요.
{factor_desc}

다음 JSON 형식으로만 답변하세요:
{{"factors": ["key1", "key2"]}}"""

    result = call_solar_json(prompt, api_key)
    return result.get("factors", []) if "error" not in result else []


def discover_related_events(seed_keyword, api_key):
    prompt = f""""{seed_keyword}"와 관련해서, 반도체 산업(공급망, 정책, 지정학, 수요, 기술, 사고 등)에
영향을 준 과거 사건 10개를 폭넓게 제시해주세요.

직접적으로 비슷하지 않아도 반도체 대형주 주가에 영향을 줬을 법한 사건이면 포함하세요
(예: 특정 기업의 공장 사고, 수출 규제, 상장/실적 이벤트, 지정학적 리스크 등 다양한 종류).

다음 JSON 형식으로만 답변하세요, 정확히 10개를 제시하세요:
{{"events": [{{"name": "사건명", "approx_date": "YYYY-MM 또는 YYYY-MM-DD", "reason": "왜 관련있는지 한 줄"}}]}}"""

    result = call_solar_json(prompt, api_key)
    return result.get("events", []) if "error" not in result else []


def discover_todays_issues(articles_text, today_str, api_key):
    stock_list = ", ".join(STOCKS.keys())
    prompt = f"""오늘은 {today_str}입니다. 아래는 최근 3일간 수집된 반도체 관련 뉴스 제목 목록입니다.

이 목록에서 반도체 대형주({stock_list}) 주가에 영향을 줄 수 있는 서로 다른 이슈를 최대 5개까지 추려주세요.

중요: 사건의 사실관계와 성격만 설명하세요. 이미 일어난 주가 반응이나 시장의 해석
(예: "이 때문에 주가가 올랐다/떨어졌다")은 절대 포함하지 마세요.

뉴스 제목 목록:
{articles_text}

다음 JSON 형식으로만 답변하세요:
{{"issues": [{{"name": "이슈명", "date": "YYYY-MM-DD", "factors": ["supply","policy","geopolitical","demand","tech_positive","incident"] 중 해당하는 것, "description": "사실관계 한두 문장 (주가 반응 언급 금지)"}}]}}"""

    result = call_solar_json(prompt, api_key)
    return result.get("issues", []) if "error" not in result else []


# ---------------------------
# 주가 분석
# ---------------------------
@st.cache_data
def get_stock_data(ticker, start, end):
    df = yf.download(ticker, start=start, end=end, progress=False)
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)
    return df


def analyze_stocks(companies, event_date, days_before, days_after):
    start_date = event_date - timedelta(days=days_before)
    end_date = event_date + timedelta(days=days_after)
    normalized_dict = {}
    summary_rows = []

    for company in companies:
        ticker = STOCKS[company]
        df = get_stock_data(ticker, start_date, end_date)
        if df.empty or "Close" not in df.columns:
            continue
        close = df["Close"].dropna()
        if close.empty:
            continue
        idx = close.index.get_indexer([event_date], method="nearest")[0]
        base_price = close.iloc[idx]
        normalized = (close / base_price) * 100
        normalized_dict[company] = normalized

        before = normalized[normalized.index < event_date]
        after = normalized[normalized.index >= event_date]
        if len(before) == 0 or len(after) == 0:
            continue
        summary_rows.append({
            "기업": company,
            "final_change_pct": round(after.iloc[-1] - 100, 2),
            "max_drop_pct": round(after.min() - 100, 2),
        })

    return normalized_dict, summary_rows


# ---------------------------
# 유사 사건 탐색 (NearestNeighbors)
# ---------------------------
def find_similar_events(issue_factors, past_events, k=3):
    if not past_events:
        return []

    keys = list(FACTORS.keys())

    def to_vector(factors):
        return [1 if k in factors else 0 for k in keys]

    X = np.array([to_vector(e["factors"]) for e in past_events])
    query = np.array([to_vector(issue_factors)])

    valid_idx = [i for i, row in enumerate(X) if row.sum() > 0]
    if not valid_idx or query.sum() == 0:
        return []

    X_valid = X[valid_idx]
    n_neighbors = min(k, len(valid_idx))

    model = NearestNeighbors(n_neighbors=n_neighbors, metric="jaccard", algorithm="brute")
    model.fit(X_valid)
    distances, indices = model.kneighbors(query)

    results = []
    for dist, idx in zip(distances[0], indices[0]):
        similarity = 1 - dist
        if similarity > 0:
            original_event = past_events[valid_idx[idx]]
            results.append((similarity, original_event))

    return results


# ---------------------------
# 이벤트 DB (지금은 session_state, 나중에 Supabase로 교체 예정)
# ---------------------------
def init_event_db():
    if "event_db" not in st.session_state:
        st.session_state.event_db = []


def save_event(event_name, event_date_str, factors, summary_rows):
    init_event_db()
    stock_changes = {
        row["기업"]: {"final_change_pct": row["final_change_pct"], "max_drop_pct": row["max_drop_pct"]}
        for row in summary_rows
    }
    entry = {
        "event_name": event_name,
        "event_date": event_date_str,
        "factors": factors,
        "stock_changes": stock_changes,
        "multi_event_day": False,
    }
    st.session_state.event_db.append(entry)

    date_counts = {}
    for e in st.session_state.event_db:
        date_counts[e["event_date"]] = date_counts.get(e["event_date"], 0) + 1
    for e in st.session_state.event_db:
        e["multi_event_day"] = date_counts[e["event_date"]] > 1


def load_events():
    init_event_db()
    return st.session_state.event_db
