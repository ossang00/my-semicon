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
# 네이버 뉴스 검색 (제목 + 요약 모두 수집)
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
    """
    정확도순 + 최신순 결과를 합쳐서(제목 기준 중복 제거) 날짜 오름차순으로 정렬해 반환합니다.
    Solar에게 근거자료로 넘길 때도, 사람이 참고자료로 확인할 때도 이 함수 결과를 그대로 씁니다.
    """
    articles_sim = search_naver_news(keyword, client_id, client_secret, sort="sim", display=30)
    articles_date = search_naver_news(keyword, client_id, client_secret, sort="date", display=30)
    combined = {}
    for a in articles_sim + articles_date:
        combined[a["title"]] = a
    result = list(combined.values())
    result.sort(key=lambda a: a["date"])
    return result


# ---------------------------
# Solar API 호출 (JSON 구조화 출력)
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


def suggest_event_date_grounded(event_name, articles, api_key):
    """
    검색된 기사(제목+요약)를 근거자료로 제공하고, 그 안에서만 날짜를 판단하도록 요청합니다.
    모델 자체 지식이 아니라 제공된 자료에 근거하도록 강제해서 정확도를 높입니다.
    """
    if not articles:
        article_text = "(검색된 기사 없음)"
    else:
        lines = []
        for a in articles[:25]:
            lines.append(f"- 날짜: {a['date']} / 제목:
