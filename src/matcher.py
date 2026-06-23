import os
import pandas as pd
from config import Config
from src.cleaner import clean_song_name
from src.ai_match import ask_ai


def run_match(input_file):
    # =========================
    # 0. 前置检查
    # =========================
    if not os.path.exists(Config.PATHS["master"]):
        print("❌ 未找到数据库，请先执行【构建数据库】")
        return

    df_db = pd.read_excel(Config.PATHS["master"])
    df_db['clean'] = df_db['曲名'].apply(clean_song_name)

    # O(1)索引
    index = {
        row['clean']: row
        for _, row in df_db.iterrows()
    }

    # 输入数据
    df_input = pd.read_excel(input_file)
    input_list = df_input.iloc[:, 0].dropna().tolist()

    # =========================
    # 文件名处理（关键）
    # =========================
    base_name = os.path.splitext(os.path.basename(input_file))[0]

    # =========================
    # 结果容器
    # =========================
    matched = []
    doubt = []

    total = len(input_list)

    print("\n开始匹配...\n")

    # =========================
    # 主循环
    # =========================
    for i, name in enumerate(input_list, 1):
        print(f"\n[{i}/{total}] 当前处理: {name}")

        clean = clean_song_name(name)

        # =========================
        # ① 本地匹配（100%）
        # =========================
        if clean in index:
            print("  ✔ 本地匹配成功（100%）")

            r = index[clean].to_dict()
            r['原始输入'] = name
            r['来源'] = 'local'
            r['置信度'] = 1.0

            matched.append(r)
            continue

        print("  ✘ 本地未命中")

        # =========================
        # ② AI匹配
        # =========================
        candidates = df_db[
            df_db['曲名'].str.contains(name[:2], na=False)
        ]['曲名'].tolist()

        if not candidates:
            candidates = df_db['曲名'].tolist()

        print(f"  → AI候选数: {len(candidates)}")
        print("  → 开始AI匹配...")

        ai = ask_ai(name, candidates)

        match_name = ai.get("match") if ai else "NOT_FOUND"
        confidence = ai.get("confidence", 0) if ai else 0

        print(f"  → AI结果: {match_name} | 置信度: {confidence}")

        record = {
            "原始输入": name,
            "AI建议": match_name,
            "置信度": confidence
        }

        # 如果AI命中数据库，补充信息
        if match_name in df_db['曲名'].values:
            hit = df_db[df_db['曲名'] == match_name].iloc[0]
            record.update(hit.to_dict())

        doubt.append(record)

    # =========================
    # 排序（按置信度）
    # =========================
    doubt = sorted(doubt, key=lambda x: x.get("置信度", 0), reverse=True)

    # =========================
    # 输出
    # =========================
    out = Config.PATHS["match_output"]
    os.makedirs(out, exist_ok=True)

    matched_path = os.path.join(out, f"matched_{base_name}.xlsx")
    doubt_path = os.path.join(out, f"doubt_{base_name}.xlsx")

    if matched:
        pd.DataFrame(matched).to_excel(matched_path, index=False)

    if doubt:
        pd.DataFrame(doubt).to_excel(doubt_path, index=False)

    # =========================
    # 统计
    # =========================
    print("\n======================")
    print(" 匹配结果统计 ")
    print("======================")
    print(f"100%匹配: {len(matched)}")
    print(f"待人工确认: {len(doubt)}")

    print(f"\n✅ 输出文件:")
    print(f"  ✔ {matched_path}")
    print(f"  ✔ {doubt_path}")