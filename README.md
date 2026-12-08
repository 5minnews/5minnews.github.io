# 오분신문 (5min NEWS)

바빠도, 관심 없어도 5분이면 세상 돌아가는 게 보이는 아침 한 장 신문.

- 매일 아침 8시 발행 · 지난 신문 90일 보관
- 보러 가기: https://jdh0818.github.io/5min-news/

## 구조
- `index.html` — 신문 화면(모양 3가지, 글씨 크게, 공유, 지난 신문)
- `editions/YYYY-MM-DD.json` — 날짜별 신문 내용
- `editions/index.json` — 보관 중인 신문 날짜 목록
- `tools/check.py` — 신문 파일 검사·90일 정리
- `CLAUDE.md` — 매일 자동 발행 편집 지침
