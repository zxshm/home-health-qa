"""固定检索词的主题命中冒烟检查，不代表模型生成能力或诊疗准确率。"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "compete"))
from medical_index import medical_index

CASES = [
    ("为什么要做新生儿筛查", "phenylketonuria newborn screening", "phenylketonuria"),
    ("喝奶胀气", "lactose intolerance gas", "lactose intolerance"),
    ("哮喘为什么会喘", "asthma airway inflammation", "asthma"),
    ("慢性肾脏病是什么", "chronic kidney disease", "chronic kidney disease"),
    ("耳朵里一直嗡嗡响", "tinnitus", "tinnitus"),
    ("睡觉会憋醒", "sleep apnea", "sleep apnea"),
    ("小麦里的麸质过敏", "celiac disease gluten", "celiac disease"),
    ("为什么会得痛风", "gout uric acid", "gout"),
    ("什么是青光眼", "glaucoma eye pressure", "glaucoma"),
    ("糖化看的是多久", "A1C blood glucose", "a1c"),
    ("桥本甲状腺炎怎么回事", "hashimoto thyroiditis", "hashimoto"),
    ("干眼是怎么回事", "dry eye syndrome", "dry eye"),
    ("骨质疏松容易骨折吗", "osteoporosis fractures", "osteoporosis"),
    ("帕金森病怎么回事", "parkinson disease dopamine", "parkinson"),
    ("那种总是单边头痛的病", "migraine headache", "migraine"),
    ("缺铁为何会贫血", "iron deficiency anemia", "anemia"),
    ("白内障会影响视力吗", "cataracts vision", "cataract"),
    ("血友病遗传吗", "hemophilia inheritance", "hemophilia"),
    ("多囊卵巢综合征是什么", "polycystic ovary syndrome", "polycystic"),
    ("乳腺癌筛查", "breast cancer screening", "breast cancer"),
]


if __name__ == "__main__":
    corpus = medical_index.corpus
    if not corpus.stats["available"]:
        raise SystemExit("请先构建英文医学索引。")
    hits = []
    for q, terms, expected in CASES:
        docs = medical_index.search_agent(q, terms)
        rank = next(
            (i for i, d in enumerate(docs, 1) if d.get("version") and expected in d["question"].lower()), 0
        )
        hits.append(rank)
        if not rank:
            print("未命中", q, [d["question"] for d in docs])
    print(
        f"固定中英文查询，英文标题首位命中 {hits.count(1)}/{len(hits)}，前四位命中 {sum(bool(i) for i in hits)}/{len(hits)}。"
    )
