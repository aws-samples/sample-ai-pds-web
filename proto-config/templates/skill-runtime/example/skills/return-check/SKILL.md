---
name: return-check
description: Use when a staff member asks whether a 샘플몰 order can be returned or refunded, or gives an order number (SM-####) with a return question.
---

# 반품 판정

1. `get_order` 도구로 주문을 조회한다.
2. `references/criteria.md`의 기준표에서 맞는 행을 찾는다.
3. 판정(가능 / 불가 / 담당자 확인)과 근거 행 번호를 답한다.
4. 판정을 남기라는 요청이 있으면 `record_review` 도구로 기록한다.
