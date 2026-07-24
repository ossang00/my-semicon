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
        link = item.get("link", "") or item.get("originallink", "")
        articles.append({"date": str(pub_date), "title": title, "link": link})
    return articles


def clean_html(text):
    return (text.replace("<b>", "").replace("</b>", "")
            .replace("&quot;", '"').replace("&amp;", "&"))


def search_articles_combined(keyword, client_id, client_secret):
    """정확도순 + 최신순 결과를 합쳐서 더 넓게 기사를 모읍니다 (제목 기준 중복 제거)."""
    articles_sim = search_naver_news(keyword, client_id, client_secret, sort="sim", display=30)
    articles_date = search_naver_news(keyword, client_id, client_secret, sort="date", display=30)
    combined = {}
    for a in articles_sim + articles_date:
        combined[a["title"]] = a
    return list(combined.values())


def cluster_articles_by_date(articles, gap_days=3):
    """
    기사 날짜가 gap_days 이내로 가까우면 같은 그룹으로 묶습니다.
    기사 개수가 가장 많은 그룹이 리스트 맨 앞에 오도록 정렬해서 반환합니다.
    """
    if not articles:
        return []

    sorted_articles = sorted(articles, key=lambda a: a["date"])
    clusters = []
    current = [sorted_articles[0]]

    for a in sorted_articles[1:]:
        prev_date = pd.to_datetime(current[-1]["date"])
        cur_date = pd.to_datetime(a["date"])
        if (cur_date - prev_date).days <= gap_days:
            current.append(a)
        else:
            clusters.append(current)
            current = [a]
    clusters.append(current)

    clusters.sort(key=len, reverse=True)
    return clusters


# ---------------------------
# Solar API 호출 (JSON 구조화 출력)
# ---------------------------
def call_solar_json(prompt, api_key, temperature=0.3):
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


def suggest_factors(event_name, reason, api_key):
    factor_desc = "\n".join(f"- {k}: {v}" for k, v in FACTORS.items())
    prompt = f"""사건명: {event_name}
설명: {reason}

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
(예: "이 때문에 주가가
