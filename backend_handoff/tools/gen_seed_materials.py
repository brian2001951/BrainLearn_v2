"""static/materials 폴더의 실제 파일로 materials 시드 SQL을 만든다.

    python backend_handoff/tools/gen_seed_materials.py > backend_handoff/seed_materials.sql

- 분류·난이도·제목·문항 수 규칙은 mock_server.py 와 똑같다 (같은 함수를 가져와 씀).
- material_id 는 예전(v1) DB 번호와 맞춰 둔다. 예전 세션이 가리키던 자료가 그대로 이어지게.
  예전 DB에 없던 새 파일은 23번부터 붙는다.
- 자료 파일을 추가하면 이 스크립트를 다시 돌리면 된다. file_key(파일명)가 같으면 id가 유지된다.
"""
import os
import re
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, ROOT)
from mock_server import classify_material, clean_title  # noqa: E402

MATERIAL_ROOT = os.path.join(ROOT, "static", "materials")

# 예전(v1) DB의 자료 번호 ↔ 파일명. 괄호·대괄호·작은따옴표·공백만 다르고 같은 파일이다.
V1_FILES = {
    1: "(2022개정)2026년_영어I_NE능률(오선영)_3과_본문10단계 워크북 1 본문해석지_단계별.pdf",
    2: "(2022개정)2026년_영어I_NE능률(오선영)_3과_본문10단계 워크북 2 빈칸연습(우리말)_단계별.pdf",
    3: "(2022개정)2026년_영어I_NE능률(오선영)_3과_본문10단계 워크북 3 빈칸연습(영문)_단계별.pdf",
    4: "(2022개정)2026년_영어I_NE능률(오선영)_3과_본문10단계 워크북 4 해석연습_단계별.pdf",
    5: "(2022개정)2026년_영어I_NE능률(오선영)_3과_본문10단계 워크북 5 동사형 연습_단계별.pdf",
    6: "(2022개정)2026년_영어I_NE능률(오선영)_3과_본문10단계 워크북 6 어법 선택형 연습_단계별.pdf",
    7: "(2022개정)2026년_영어I_NE능률(오선영)_3과_본문10단계 워크북 7 어색한 곳 찾기 연습_단계별.pdf",
    8: "(2022개정)2026년_영어I_NE능률(오선영)_3과_본문10단계 워크북 8 순서배열 연습_단계별.pdf",
    9: "(2022개정)2026년_영어I_NE능률(오선영)_3과_본문10단계 워크북 9 영작 연습_단계별.pdf",
    10: "(2022개정)2026년_영어I_NE능률(오선영)_3과_예상문제 1회.pdf",
    11: "(2022개정)2026년_영어I_NE능률(오선영)_3과_예상문제 2회.pdf",
    12: "(2022개정)2026년_영어I_NE능률(오선영)_3과_예상문제 3회.pdf",
    13: "(2022개정)2026년_영어I_NE능률(오선영)_3과_예상문제 4회.pdf",
    14: "[본문학습] 3.Let's Live in Harmony_능률(오선영)_영어Ⅰ_step1.단어장.pdf",
    15: "[본문학습] 3.Let's Live in Harmony_능률(오선영)_영어Ⅰ_step6.영작하기.pdf",
    16: "[최다빈출 공략] 3.Let's Live in Harmony(01)_능률(오선영) 영어Ⅰ [20문제] [Q].pdf",
    17: "[최다빈출 공략] 3.Let's Live in Harmony(02)_능률(오선영) 영어Ⅰ [20문제] [Q].pdf",
    18: "[최다빈출 공략] 3.Let's Live in Harmony(03)_능률(오선영) 영어Ⅰ [20문제] [Q].pdf",
    19: "[최다오답 공략] 3.Let's Live in Harmony(01)_능률(오선영) 영어Ⅰ [20문제] [Q].pdf",
    20: "[최다오답 공략] 3.Let's Live in Harmony(02)_능률(오선영) 영어Ⅰ [20문제] [Q].pdf",
    21: "[최상위 공략] 3.Let's Live in Harmony(01)_능률(오선영) 영어Ⅰ [15문제] [Q].pdf",
    22: "[최상위 공략] 3.Let's Live in Harmony(02)_능률(오선영) 영어Ⅰ [15문제] [Q].pdf",
}


def norm(name):
    return re.sub(r"[()\[\]'\s]", "", name).lower()


def q(v):
    if v is None:
        return "NULL"
    if isinstance(v, int):
        return str(v)
    return "'" + str(v).replace("\\", "\\\\").replace("'", "''") + "'"


def main():
    v1 = {norm(f): mid for mid, f in V1_FILES.items()}
    files = []
    for root, _, names in os.walk(MATERIAL_ROOT):
        for n in sorted(names):
            if n.lower().endswith((".pdf", ".png", ".jpg", ".jpeg")):
                files.append(os.path.join(root, n))
    if not files:
        sys.exit("static/materials 에 자료 파일이 없어요")

    rows, next_id = [], max(V1_FILES) + 1
    for path in files:
        fname = os.path.basename(path)
        mid = v1.get(norm(fname))
        if mid is None:
            mid, next_id = next_id, next_id + 1
        cat, diff = classify_material(fname)
        m = re.search(r"(\d+)\s*문제", fname)
        ext = fname.lower().rsplit(".", 1)[-1]
        rel = os.path.relpath(path, ROOT).replace(os.sep, "/")
        rows.append((mid, fname, "서원고", 2, "영어", "능률(오선영)", "3.Lets_Live_in_Harmony", cat,
                     clean_title(fname), rel, "pdf" if ext == "pdf" else "image", diff,
                     int(m.group(1)) if m else None))
    rows.sort()
    matched = sum(1 for r in rows if r[0] in V1_FILES)

    out = sys.stdout
    out.write("-- BrainLearn 학습 자료 시드 (backend_handoff/tools/gen_seed_materials.py 로 생성)\n")
    out.write(f"-- 자료 {len(rows)}개 · 예전 DB 번호 유지 {matched}개\n")
    out.write("-- schema.sql 다음에 실행. 다시 실행해도 안전 (같은 file_key는 내용만 갱신).\n")
    out.write("SET NAMES utf8mb4;\nUSE brainlearn;\n\n")
    out.write("INSERT INTO materials (material_id, file_key, school, grade, subject, textbook, unit, category, "
              "title, file_path, file_type, difficulty, question_count) VALUES\n")
    out.write(",\n".join("(" + ", ".join(q(v) for v in r) + ")" for r in rows))
    cols = ["school", "grade", "subject", "textbook", "unit", "category", "title", "file_path", "file_type",
            "difficulty", "question_count"]
    out.write("\nAS new ON DUPLICATE KEY UPDATE " + ", ".join(f"{c}=new.{c}" for c in cols) + ";\n")


if __name__ == "__main__":
    main()
