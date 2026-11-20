"""
서원고 2학년 영어 자료 일괄 등록 (MySQL).

지원하는 폴더 구조 (둘 중 아무거나 OK):

(A) 카테고리 하위 폴더 구조:
    static/materials/서원고/2학년/영어/3.Lets_Live_in_Harmony/
        본문학습/*.pdf
        최다빈출/*.pdf
        최다오답/*.pdf
        최상위/*.pdf

(B) 파일명 prefix 구조 (네 스크린샷처럼):
    static/materials/서원고/2학년/영어/3.Lets_Live_in_Harmony/
        [본문학습] 3.Lets Live in Harmony_능률(...).pdf
        [최다빈출 공략] 3.Lets Live in Harmony(01)_...pdf
        [최다오답 공략] 3.Lets Live in Harmony(01)_...pdf
        [최상위 공략] 3.Lets Live in Harmony(01)_...pdf
        (2022개정)2026년_영어I_NE능률(오선영)_3과_*.hwp 등

(B) 방식이면 파일명 prefix [...]에서 카테고리를 자동 추출합니다.
"""

import os
import re
import db

BASE_REL = "static/materials/서원고/2학년/영어"
BASE_ABS = os.path.join(os.getcwd(), BASE_REL)

CATEGORY_DIFF = {
    '본문학습': 1,
    '최다빈출': 2,
    '최다오답': 3,
    '최상위':   4,
}

# 파일명 prefix → 카테고리 매핑
PREFIX_PATTERNS = [
    (re.compile(r'^\[본문학습\]'),       '본문학습'),
    (re.compile(r'^\[최다빈출\s*공략\]'), '최다빈출'),
    (re.compile(r'^\[최다오답\s*공략\]'), '최다오답'),
    (re.compile(r'^\[최상위\s*공략\]'),   '최상위'),
]


def detect_category_from_filename(fname):
    for pat, cat in PREFIX_PATTERNS:
        if pat.match(fname):
            return cat
    return None


def clean_title(fname, category):
    """파일명에서 prefix 제거 → 보기 좋은 title"""
    name = os.path.splitext(fname)[0]
    name = re.sub(r'^\[[^\]]+\]\s*', '', name)
    return name.strip()


def import_all():
    if not os.path.exists(BASE_ABS):
        print(f"[ERR] 폴더 없음: {BASE_ABS}")
        print("      static/materials/서원고/2학년/영어/<단원>/ 에 자료 배치 필요")
        return

    cnt = 0

    # 단원 폴더 순회
    for unit in sorted(os.listdir(BASE_ABS)):
        unit_path = os.path.join(BASE_ABS, unit)
        if not os.path.isdir(unit_path):
            continue

        # 단원 폴더 안을 재귀적으로 훑기
        for root, _, files in os.walk(unit_path):
            for fname in sorted(files):
                if not fname.lower().endswith(('.pdf', '.png', '.jpg', '.hwp')):
                    continue

                # 카테고리 결정
                # 1순위: 부모 폴더명이 카테고리면 사용
                parent = os.path.basename(root)
                category = parent if parent in CATEGORY_DIFF else None
                # 2순위: 파일명 prefix
                if not category:
                    category = detect_category_from_filename(fname)
                # 3순위: 본문학습 fallback
                if not category:
                    category = '본문학습'

                full_path = os.path.join(root, fname)
                rel_path = os.path.relpath(full_path, os.getcwd()).replace('\\', '/')
                ext = fname.lower().rsplit('.', 1)[-1]
                ftype = {'pdf': 'pdf', 'hwp': 'hwp'}.get(ext, 'image')

                mid = db.insert_material(
                    school='서원고', grade=2, subject='영어',
                    textbook='능률(오선영)',
                    unit=unit,
                    category=category,
                    title=clean_title(fname, category),
                    file_path=rel_path,
                    file_type=ftype,
                    difficulty=CATEGORY_DIFF.get(category, 2),
                )
                if mid:
                    cnt += 1
                    print(f"  + [{category}] {fname}")

    print(f"\n[OK] {cnt}건 등록 완료")


if __name__ == '__main__':
    db.init_db()
    import_all()
