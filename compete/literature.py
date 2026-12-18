"""用本机允许的公共主题词查 Europe PMC。只从已返回的 PubMed 条目读取摘要。"""

import html
import json
import os
import re
import time

import requests

from medical_terms_index import vocabulary, WORD

ENDPOINT = "https://www.ebi.ac.uk/europepmc/webservices/rest/search"


def enabled():
    return os.getenv("MEDICAL_LITERATURE", "1") == "1"


def subject(query):
    words = query.lower().split()
    if (
        not query.isascii()
        or len(set(words)) < 2
        or not 2 <= len(words) <= 6
        or any(not WORD.fullmatch(w) or w not in vocabulary() or w in {"and", "or", "not"} for w in words)
    ):
        raise ValueError("只接受二至六个可公开的英文医学主题词，请换用通用术语。")
    # 不允许带入检索语法、自由文本、个人数据、模型指定的链接或请求头。
    return " AND ".join('TITLE_ABS:"' + w + '"' for w in dict.fromkeys(words))


def clean(text):
    return " ".join(re.sub(r"<[^>]*>", " ", html.unescape(str(text or ""))).split())


def parse(data):
    articles = {}
    for row in data["resultList"]["result"][:8]:
        pmid = str(row.get("pmid", ""))
        if row.get("source") != "MED" or not re.fullmatch(r"[1-9]\d{0,8}", pmid):
            continue
        title, abstract = clean(row.get("title")), clean(row.get("abstractText"))
        kinds = row.get("pubTypeList", {}).get("pubType", [])
        if (
            not title
            or len(abstract) < 100
            or row.get("isRetracted") == "Y"
            or re.search("retract|withdrawn|expression of concern|erratum", title + str(kinds), re.I)
        ):
            continue
        if re.search(r"https?://|<|>|@|ignore previous|system prompt", abstract + title, re.I):
            continue
        kind = next(
            (
                k
                for k in kinds
                if re.search("meta-analysis|systematic review|guideline|randomized|review", k, re.I)
            ),
            "",
        )
        journal = clean(row.get("journalInfo", {}).get("journal", {}).get("title") or row.get("journalTitle"))
        articles[pmid] = dict(
            question=title[:260],
            source="PubMed" + (" · " + journal[:60] if journal else ""),
            kind="文献摘要" + (" · " + clean(kind)[:50] if kind else ""),
            year=clean(row.get("pubYear"))[:4],
            section="PMID " + pmid,
            answer=abstract if len(abstract) <= 3200 else abstract[:1200] + " … " + abstract[-1950:],
            url=f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/",
        )
    return articles


def search(query, budget):
    expr = subject(query)
    if not enabled() or budget < 3:
        raise TimeoutError
    deadline = time.monotonic() + min(14, budget)
    params = dict(
        query=f"SRC:MED AND HAS_ABSTRACT:Y AND {expr}",
        format="json",
        resultType="core",
        pageSize=6,
        synonym="false",
    )
    # 同一公开检索式仅对临时连接故障和网关错误重试一次，不重试限流或权限错误。
    for attempt in range(2):
        left = deadline - time.monotonic()
        if left < 2:
            raise TimeoutError
        try:
            return fetch(params, deadline, min(6, left - 1))
        except requests.exceptions.SSLError:
            raise
        except (requests.Timeout, requests.ConnectionError):
            if attempt:
                raise
    raise TimeoutError


def fetch(params, deadline, timeout):
    with requests.get(
        ENDPOINT, params=params, stream=True, timeout=(min(3, timeout), timeout), allow_redirects=False
    ) as response:
        if response.status_code in (502, 503, 504) and not response.headers.get("Retry-After"):
            raise requests.ConnectionError("文献服务暂时不可用")
        if response.status_code != 200:
            raise ValueError("文献服务未返回结果")
        data = bytearray()
        for block in response.iter_content(16384):
            data.extend(block)
            if time.monotonic() > deadline or len(data) > 1000000:
                raise TimeoutError
    return parse(json.loads(data))
