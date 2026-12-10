#!/usr/bin/env python3
"""API 동작 검증. 임시 DB를 쓰므로 실제 데이터는 건드리지 않습니다.

실행: python3 test_api.py
"""
import json
import os
import sys
import tempfile
import threading
import urllib.error
import urllib.parse
import urllib.request
from http.server import ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
os.environ["ERP_DB"] = os.path.join(tempfile.mkdtemp(), "test.db")

import server  # noqa: E402

server.init_db()
httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
threading.Thread(target=httpd.serve_forever, daemon=True).start()
BASE = f"http://127.0.0.1:{httpd.server_address[1]}"

failures = []


def call(method, path, body=None):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.loads(r.read() or b"null")
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            return e.code, json.loads(raw or b"null")
        except ValueError:
            return e.code, raw


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        failures.append(msg)


# 1. 품목 등록
s, item = call("POST", "/api/items", {"code": "T001", "name": "테스트품목", "unit": "EA",
                                      "purchase_price": "500", "sale_price": "1,000", "tax_type": "면세"})
check(s == 201 and item["sale_price"] == 1000.0, "품목 등록 (금액 콤마 입력 허용)")
item_id = item["id"]

s, _ = call("POST", "/api/items", {"code": "", "name": "이름만"})
check(s == 400, "품목코드 누락 시 400")

s, _ = call("POST", "/api/items", {"code": "T001", "name": "중복"})
check(s == 409, "품목코드 중복 시 409")

# 2. 품목 수정
s, item2 = call("PUT", f"/api/items/{item_id}", {"code": "T001", "name": "테스트품목(수정)",
                                                  "unit": "BOX", "purchase_price": 600, "sale_price": 1200,
                                                  "tax_type": "면세"})
check(s == 200 and item2["name"] == "테스트품목(수정)" and item2["sale_price"] == 1200,
      "품목 수정")

# 3. 거래처 등록
s, partner = call("POST", "/api/partners", {"code": "C900", "name": "고객A"})
check(s == 201 and partner["kind"] == "매출", "거래처 등록 (구분 기본값 매출)")
partner_id = partner["id"]

s, _ = call("POST", "/api/partners", {"code": "C901", "name": "잘못됨", "kind": "기타"})
check(s == 400, "거래처 구분 값이 잘못되면 400")

s, vendor = call("POST", "/api/partners", {"code": "V900", "name": "공급처B", "kind": "매입"})
check(s == 201, "매입 거래처 등록")
vendor_id = vendor["id"]

# 4. 구매입력 (입고 +10)
s, po = call("POST", "/api/purchases", {"date": "2026-12-08", "partner_id": vendor_id, "memo": "첫 입고",
                                        "lines": [{"item_id": item_id, "qty": 10, "unit_price": 600}]})
check(s == 201 and po["doc_no"].startswith("PO-20261208-") and po["total"] == 6000,
      f"구매 전표 저장 (전표번호 {po.get('doc_no')}, 합계 {po.get('total')})")

# 5. 판매입력 (출고 -3)
s, so = call("POST", "/api/sales", {"date": "2026-12-08", "partner_id": partner_id,
                                    "lines": [{"item_id": item_id, "qty": 3, "unit_price": 1200}]})
check(s == 201 and so["doc_no"].startswith("SO-") and so["total"] == 3600,
      f"판매 전표 저장 (전표번호 {so.get('doc_no')}, 합계 {so.get('total')})")
check(len(so["lines"]) == 1 and so["lines"][0]["item_code"] == "T001", "전표 상세에 품목 줄 포함")

# 6. 재고 반영 확인 (10 - 3 = 7)
s, inv = call("GET", "/api/inventory?q=T001")
check(s == 200 and len(inv) == 1 and inv[0]["on_hand"] == 7, f"재고 계산 10-3=7 (실제 {inv[0]['on_hand'] if inv else None})")

s, inv_all = call("GET", "/api/inventory")
check(any(r["code"] == "T001" for r in inv_all), "재고 전체 목록에 품목 포함")

# 7. 판매 검증
s, _ = call("POST", "/api/sales", {"date": "2026-12-08", "partner_id": "", "lines": [{"item_id": item_id, "qty": 1}]})
check(s == 400, "거래처 미선택 시 400")

s, _ = call("POST", "/api/sales", {"date": "2026-12-08", "partner_id": partner_id, "lines": []})
check(s == 400, "품목 줄 없으면 400")

s, _ = call("POST", "/api/sales", {"date": "2026-12-08", "partner_id": partner_id,
                                   "lines": [{"item_id": item_id, "qty": 0, "unit_price": 1}]})
check(s == 400, "수량 0이면 400")

s, _ = call("POST", "/api/sales", {"date": "2026/12/08", "partner_id": partner_id,
                                   "lines": [{"item_id": item_id, "qty": 1, "unit_price": 1}]})
check(s == 400, "날짜 형식 오류 시 400")

s, _ = call("POST", "/api/sales", {"date": "2026-12-08", "partner_id": partner_id,
                                   "lines": [{"item_id": 99999, "qty": 1, "unit_price": 1}]})
check(s == 400, "없는 품목이면 400 (전표 롤백)")

# 실패한 전표가 남지 않았는지 확인
s, sales_list = call("GET", "/api/sales")
check(len(sales_list) == 1, f"실패 요청 후 판매 전표 수 1건 유지 (실제 {len(sales_list)})")

# 8. 목록/상세
s, plist = call("GET", "/api/purchases")
check(s == 200 and len(plist) == 1, "구매 전표 목록 조회")
s, detail = call("GET", f"/api/sales/{so['id']}")
check(s == 200 and detail["partner_name"] == "고객A", "판매 전표 상세 조회")
s, _ = call("GET", "/api/sales/99999")
check(s == 404, "없는 전표 조회 시 404")

s, plist2 = call("GET", "/api/partners?q=" + urllib.parse.quote("공급"))
check(s == 200 and len(plist2) == 1, "거래처 검색")

# 8-1. 판매 전표 수정 (현재 재고 10 - 3 = 7 상태에서 시작)
s, upd = call("PUT", f"/api/sales/{so['id']}", {
    "date": "2026-12-08", "partner_id": partner_id, "memo": "수량 변경",
    "lines": [{"item_id": item_id, "qty": 5, "unit_price": 1200}]})
check(s == 200 and upd["total"] == 6000 and upd["doc_no"] == so["doc_no"] and upd["memo"] == "수량 변경",
      "판매 전표 수정 (합계/적요 반영, 전표번호 유지)")
check(len(upd["lines"]) == 1 and upd["lines"][0]["qty"] == 5, "수정 후 품목 줄이 새 값으로 교체됨")
s, inv = call("GET", "/api/inventory?q=T001")
check(inv[0]["on_hand"] == 5, f"수정 후 재고 재계산 10-5=5 (실제 {inv[0]['on_hand']})")

s, _ = call("PUT", f"/api/sales/{so['id']}", {"date": "2026-12-08", "partner_id": "",
                                              "lines": [{"item_id": item_id, "qty": 1, "unit_price": 1}]})
check(s == 400, "수정 시 거래처 미선택이면 400")
s, _ = call("PUT", f"/api/sales/{so['id']}", {"date": "2026-12-08", "partner_id": partner_id,
                                              "lines": [{"item_id": 99999, "qty": 1, "unit_price": 1}]})
check(s == 400, "수정 시 없는 품목이면 400")
s, detail2 = call("GET", f"/api/sales/{so['id']}")
check(detail2["total"] == 6000 and detail2["lines"][0]["qty"] == 5, "실패한 수정은 원래 값 유지 (롤백)")
s, inv = call("GET", "/api/inventory?q=T001")
check(inv[0]["on_hand"] == 5, "실패한 수정 후에도 재고 5 유지")

s, _ = call("PUT", "/api/sales/99999", {"date": "2026-12-08", "partner_id": partner_id,
                                        "lines": [{"item_id": item_id, "qty": 1, "unit_price": 1}]})
check(s == 404, "없는 전표 수정 시 404")

# 8-2. 구매 전표 수정 후 삭제
s, po2 = call("POST", "/api/purchases", {"date": "2026-12-08", "partner_id": vendor_id,
                                         "lines": [{"item_id": item_id, "qty": 4, "unit_price": 600}]})
s, po2u = call("PUT", f"/api/purchases/{po2['id']}", {
    "date": "2026-12-08", "partner_id": vendor_id,
    "lines": [{"item_id": item_id, "qty": 6, "unit_price": 600}]})
check(s == 200 and po2u["total"] == 3600, "구매 전표 수정 (수량 4 -> 6)")
s, inv = call("GET", "/api/inventory?q=T001")
check(inv[0]["on_hand"] == 11, f"구매 수정 후 재고 10+6-5=11 (실제 {inv[0]['on_hand']})")

s, _ = call("DELETE", f"/api/purchases/{po2['id']}")
check(s == 200, "구매 전표 삭제")
s, inv = call("GET", "/api/inventory?q=T001")
check(inv[0]["on_hand"] == 5, f"구매 삭제 후 재고 되돌림 5 (실제 {inv[0]['on_hand']})")
s, _ = call("GET", f"/api/purchases/{po2['id']}")
check(s == 404, "삭제된 구매 전표 조회 시 404")
s, _ = call("DELETE", f"/api/purchases/{po2['id']}")
check(s == 404, "이미 삭제된 전표 다시 삭제하면 404")

# 8-3. 판매 전표 삭제 -> 재고 복원
s, _ = call("DELETE", f"/api/sales/{so['id']}")
check(s == 200, "판매 전표 삭제")
s, inv = call("GET", "/api/inventory?q=T001")
check(inv[0]["on_hand"] == 10, f"판매 삭제 후 재고 복원 10 (실제 {inv[0]['on_hand']})")
s, sl = call("GET", "/api/sales")
check(len(sl) == 0, "판매 전표 목록에서 제거됨")

s, _ = call("DELETE", f"/api/purchases/{po['id']}")
s, inv = call("GET", "/api/inventory?q=T001")
check(inv[0]["on_hand"] == 0, f"기초 구매 전표 삭제 후 재고 0 (실제 {inv[0]['on_hand']})")

# 10. 계정과목 / 회계 전표
s, accts = call("GET", "/api/accounts")
check(s == 200 and len(accts) >= 10, f"기본 계정과목 자동 입력 ({len(accts)}개)")
cash = next(a for a in accts if a["code"] == "1010")
sales_acc = next(a for a in accts if a["code"] == "4000")
vat_acc = next(a for a in accts if a["code"] == "2200")

s, acc_new = call("POST", "/api/accounts", {"code": "6500", "name": "접대비", "category": "비용"})
check(s == 201 and acc_new["category"] == "비용", "계정과목 추가")
s, _ = call("POST", "/api/accounts", {"code": "6501", "name": "잘못", "category": "기타"})
check(s == 400, "계정 구분이 잘못되면 400")
s, _ = call("POST", "/api/accounts", {"code": "1010", "name": "중복"})
check(s == 409, "계정코드 중복이면 409")

# 정상 전표: 현금 1,000 차변 / 상품매출 1,000 대변
s, v1 = call("POST", "/api/vouchers", {"date": "2026-12-08", "memo": "현금 매출",
                                       "lines": [{"account_id": cash["id"], "debit": 1000, "memo": "입금"},
                                                 {"account_id": sales_acc["id"], "credit": "1,000", "partner_id": partner_id}]})
check(s == 201 and v1["doc_no"].startswith("AV-20261208-") and v1["total"] == 1000,
      f"회계 전표 저장 (전표번호 {v1.get('doc_no')}, 합계 {v1.get('total')})")
check(len(v1["lines"]) == 2 and v1["lines"][1]["partner_name"] == "고객A", "전표 상세에 계정명/거래처명 포함")

# 차변 != 대변
s, _ = call("POST", "/api/vouchers", {"date": "2026-12-08", "lines": [
    {"account_id": cash["id"], "debit": 1000}, {"account_id": sales_acc["id"], "credit": 900}]})
check(s == 400, "차변과 대변이 다르면 400")
# 한 줄에 차변과 대변 동시 입력
s, _ = call("POST", "/api/vouchers", {"date": "2026-12-08", "lines": [
    {"account_id": cash["id"], "debit": 500, "credit": 500}, {"account_id": sales_acc["id"], "credit": 500}]})
check(s == 400, "한 줄에 차변과 대변을 동시에 넣으면 400")
# 줄 1개뿐
s, _ = call("POST", "/api/vouchers", {"date": "2026-12-08", "lines": [{"account_id": cash["id"], "debit": 100}]})
check(s == 400, "전표 줄이 1개뿐이면 400")
# 계정 없음 / 금액 0
s, _ = call("POST", "/api/vouchers", {"date": "2026-12-08", "lines": [
    {"account_id": 99999, "debit": 100}, {"account_id": sales_acc["id"], "credit": 100}]})
check(s == 400, "없는 계정과목이면 400")
s, _ = call("POST", "/api/vouchers", {"date": "2026-12-08", "lines": [
    {"account_id": cash["id"], "debit": 0}, {"account_id": sales_acc["id"], "credit": 0}]})
check(s == 400, "금액이 모두 0이면 400")
s, _ = call("POST", "/api/vouchers", {"date": "2026-12-08", "lines": [
    {"account_id": cash["id"], "debit": 100}, {"account_id": sales_acc["id"], "credit": 100, "partner_id": 99999}]})
check(s == 400, "없는 거래처가 붙으면 400")

# 수정
s, v1u = call("PUT", f"/api/vouchers/{v1['id']}", {"date": "2026-12-08", "memo": "금액 정정",
    "lines": [{"account_id": cash["id"], "debit": 1500}, {"account_id": vat_acc["id"], "credit": 150},
              {"account_id": sales_acc["id"], "credit": 1350}]})
check(s == 200 and v1u["total"] == 1500 and len(v1u["lines"]) == 3 and v1u["doc_no"] == v1["doc_no"],
      "회계 전표 수정 (줄 교체, 전표번호 유지)")
s, _ = call("PUT", f"/api/vouchers/{v1['id']}", {"date": "2026-12-08",
    "lines": [{"account_id": cash["id"], "debit": 10}, {"account_id": sales_acc["id"], "credit": 20}]})
check(s == 400, "수정 시 차대 불일치면 400")
s, still = call("GET", f"/api/vouchers/{v1['id']}")
check(still["total"] == 1500 and len(still["lines"]) == 3, "실패한 수정은 원래 값 유지 (롤백)")
s, _ = call("PUT", "/api/vouchers/99999", {"date": "2026-12-08", "lines": [
    {"account_id": cash["id"], "debit": 1}, {"account_id": sales_acc["id"], "credit": 1}]})
check(s == 404, "없는 전표 수정 시 404")

s, vl = call("GET", "/api/vouchers")
check(s == 200 and len(vl) == 1, "회계 전표 목록 조회")

# 삭제
s, _ = call("DELETE", f"/api/vouchers/{v1['id']}")
check(s == 200, "회계 전표 삭제")
s, _ = call("GET", f"/api/vouchers/{v1['id']}")
check(s == 404, "삭제된 전표 조회 시 404")
s, _ = call("DELETE", f"/api/vouchers/{v1['id']}")
check(s == 404, "이미 삭제된 전표 다시 삭제하면 404")

# 11. 판매 / 구매 -> 자동 회계 전표
def vouchers_from(source_no):
    _, vl = call("GET", "/api/vouchers")
    return [v for v in vl if v.get("source_no") == source_no]


s, sa = call("POST", "/api/sales", {"date": "2026-12-09", "partner_id": partner_id,
                                    "lines": [{"item_id": item_id, "qty": 2, "unit_price": 1500}]})
check(s == 201, "판매 전표 저장 (자동 전표 대상)")
auto = vouchers_from(sa["doc_no"])
check(len(auto) == 1 and auto[0]["total"] == 3000 and auto[0]["source_kind"] == "sale",
      "판매 저장 시 회계 전표 자동 생성 (합계 3000)")
s, av = call("GET", f"/api/vouchers/{auto[0]['id']}")
ar_line = next((l for l in av["lines"] if l["account_code"] == "1100"), None)
rev_line = next((l for l in av["lines"] if l["account_code"] == "4000"), None)
check(ar_line is not None and ar_line["debit"] == 3000 and ar_line["partner_id"] == partner_id,
      "자동 전표: 외상매출금 차변 3000 (거래처 연결)")
check(rev_line is not None and rev_line["credit"] == 3000, "자동 전표: 상품매출 대변 3000")

s, _ = call("PUT", f"/api/sales/{sa['id']}", {"date": "2026-12-09", "partner_id": partner_id,
                                              "lines": [{"item_id": item_id, "qty": 4, "unit_price": 1500}]})
auto = vouchers_from(sa["doc_no"])
check(s == 200 and len(auto) == 1 and auto[0]["total"] == 6000,
      "판매 수정 시 자동 전표 갱신 (중복 없이 6000)")

s, _ = call("PUT", f"/api/vouchers/{auto[0]['id']}", {"date": "2026-12-09", "lines": [
    {"account_id": cash["id"], "debit": 1}, {"account_id": sales_acc["id"], "credit": 1}]})
check(s == 400, "자동 전표는 회계전표 화면에서 수정할 수 없음")
s, _ = call("DELETE", f"/api/vouchers/{auto[0]['id']}")
check(s == 400, "자동 전표는 회계전표 화면에서 삭제할 수 없음")

s, _ = call("DELETE", f"/api/sales/{sa['id']}")
check(s == 200 and len(vouchers_from(sa["doc_no"])) == 0, "판매 삭제 시 자동 전표도 함께 삭제")

s, z = call("POST", "/api/sales", {"date": "2026-12-09", "partner_id": partner_id,
                                   "lines": [{"item_id": item_id, "qty": 1, "unit_price": 0}]})
check(s == 201 and len(vouchers_from(z["doc_no"])) == 0, "금액 0 판매는 회계 전표를 만들지 않음")
call("DELETE", f"/api/sales/{z['id']}")

s, pa = call("POST", "/api/purchases", {"date": "2026-12-09", "partner_id": vendor_id,
                                        "lines": [{"item_id": item_id, "qty": 5, "unit_price": 600}]})
pauto = vouchers_from(pa["doc_no"])
check(len(pauto) == 1 and pauto[0]["total"] == 3000, "구매 저장 시 회계 전표 자동 생성 (합계 3000)")
s, pv = call("GET", f"/api/vouchers/{pauto[0]['id']}")
inv_line = next((l for l in pv["lines"] if l["account_code"] == "1200"), None)
ap_line = next((l for l in pv["lines"] if l["account_code"] == "2100"), None)
check(inv_line is not None and inv_line["debit"] == 3000 and ap_line is not None
      and ap_line["credit"] == 3000 and ap_line["partner_id"] == vendor_id,
      "자동 전표: 상품 차변 / 외상매입금 대변 (거래처 연결)")
s, _ = call("DELETE", f"/api/purchases/{pa['id']}")
check(s == 200 and len(vouchers_from(pa["doc_no"])) == 0, "구매 삭제 시 자동 전표도 삭제")

# 12. 시산표 (2030년 1월 데이터만 사용해 다른 테스트와 섞이지 않게 함)
bank = next(a for a in accts if a["code"] == "1020")
_, v_a = call("POST", "/api/vouchers", {"date": "2030-01-01", "lines": [
    {"account_id": cash["id"], "debit": 1000}, {"account_id": sales_acc["id"], "credit": 1000}]})
_, v_b = call("POST", "/api/vouchers", {"date": "2030-01-15", "lines": [
    {"account_id": bank["id"], "debit": 300}, {"account_id": cash["id"], "credit": 300}]})
s, sa2 = call("POST", "/api/sales", {"date": "2030-01-20", "partner_id": partner_id,
                                     "lines": [{"item_id": item_id, "qty": 1, "unit_price": 200}]})
check(s == 201, "시산표 테스트용 판매 전표 (자동 전표 포함)")

def tb_row(report, code):
    return next((r for r in report["rows"] if r["code"] == code), None)

s, tb = call("GET", "/api/trial-balance?from=2030-01-01&to=2030-01-31")
check(s == 200 and tb["balanced"] is True, "전체 기간 시산표: 차변 합계 = 대변 합계")
check(tb["totals"]["debit_total"] == 1500 and tb["totals"]["credit_total"] == 1500,
      f"합계 1500 / 1500 (실제 {tb['totals']})")
cash_row = tb_row(tb, "1010")
check(cash_row["debit_total"] == 1000 and cash_row["credit_total"] == 300 and cash_row["debit_balance"] == 700
      and cash_row["credit_balance"] == 0, "현금: 차변 1000, 대변 300, 잔액 차변 700")
sales_row = tb_row(tb, "4000")
check(sales_row["credit_balance"] == 1200 and sales_row["debit_balance"] == 0, "상품매출: 대변 잔액 1200")
ar_row = tb_row(tb, "1100")
check(ar_row is not None and ar_row["debit_balance"] == 200, "자동 전표(판매)의 외상매출금 잔액 200 반영")
check(tb_row(tb, "1300") is None, "거래 없는 계정은 기본적으로 숨김")

s, tb2 = call("GET", "/api/trial-balance?from=2030-01-10&to=2030-01-31")
check(tb2["totals"]["debit_total"] == 500 and tb2["totals"]["credit_total"] == 500 and tb2["balanced"],
      "기간 조회 (1/10~1/31): 거래분만 집계, 균형 유지")
check(tb_row(tb2, "1010")["credit_total"] == 300 and tb_row(tb2, "4000")["credit_total"] == 200,
      "기간 밖 전표(1/1 현금 매출)는 제외됨")

s, tb_all = call("GET", "/api/trial-balance?from=2030-01-01&to=2030-01-31&include_zero=1")
_, accts_now = call("GET", "/api/accounts")
check(len(tb_all["rows"]) == len(accts_now), f"include_zero=1 이면 모든 계정 표시 ({len(tb_all['rows'])}개)")

s, _ = call("GET", "/api/trial-balance?from=2030-02-01&to=2030-01-01")
check(s == 400, "시작일이 종료일보다 늦으면 400")
s, _ = call("GET", "/api/trial-balance?from=2030/01/01")
check(s == 400, "날짜 형식이 잘못되면 400")

s, empty = call("GET", "/api/trial-balance?from=2031-01-01&to=2031-12-31")
check(s == 200 and empty["rows"] == [] and empty["balanced"] is True, "거래 없는 기간은 빈 시산표")

# 13. 계정원장 (섹션 12의 2030년 1월 데이터가 기초잔액이 됨)
# 현금 기초잔액: 1/1 차변 1000 - 1/15 대변 300 = 700
_, lv1 = call("POST", "/api/vouchers", {"date": "2030-02-01", "lines": [
    {"account_id": cash["id"], "debit": 500}, {"account_id": sales_acc["id"], "credit": 500}]})
_, lv2 = call("POST", "/api/vouchers", {"date": "2030-02-10", "lines": [
    {"account_id": bank["id"], "debit": 200}, {"account_id": cash["id"], "credit": 200, "memo": "이체"}]})
_, lv3 = call("POST", "/api/vouchers", {"date": "2030-03-05", "lines": [
    {"account_id": cash["id"], "debit": 100, "partner_id": partner_id},
    {"account_id": sales_acc["id"], "credit": 100}]})

s, lg = call("GET", f"/api/ledger?account_id={cash['id']}&from=2030-02-01&to=2030-03-31")
check(s == 200 and lg["account"]["code"] == "1010", "계정원장 조회 (현금)")
check(lg["opening"] == 700, f"기초잔액: 2/1 이전 현금 순잔액 700 (실제 {lg['opening']})")
check([r["balance"] for r in lg["rows"]] == [1200, 1000, 1100], "거래별 잔액 흐름 1200 → 1000 → 1100")
check(lg["closing"] == 1100 and lg["total_debit"] == 600 and lg["total_credit"] == 200,
      "기말잔액 1100, 차변 합계 600, 대변 합계 200")
check(lg["rows"][1]["memo"] == "이체" and lg["rows"][2]["partner_name"] == "고객A",
      "적요는 줄 적요 우선, 거래처 이름 표시")

s, lg2 = call("GET", f"/api/ledger?account_id={cash['id']}&from=2030-02-05&to=2030-02-28")
check(lg2["opening"] == 1200 and len(lg2["rows"]) == 1 and lg2["rows"][0]["balance"] == 1000
      and lg2["closing"] == 1000, "기간 조회: 시작일 이전 거래는 기초잔액에 합산")

# 대변 잔액 계정 (상품매출): 기초 -1200 (1/1 1000 + 1/20 자동 판매 200)
s, sl = call("GET", f"/api/ledger?account_id={sales_acc['id']}&from=2030-02-01&to=2030-03-31")
check(sl["opening"] == -1200 and [r["balance"] for r in sl["rows"]] == [-1700, -1800] and sl["closing"] == -1800,
      "대변 잔액 계정: 음수로 표시 (-1200 → -1700 → -1800)")

s, _ = call("GET", "/api/ledger?from=2030-02-01")
check(s == 400, "계정을 선택하지 않으면 400")
s, _ = call("GET", "/api/ledger?account_id=99999")
check(s == 404, "없는 계정이면 404")
s, _ = call("GET", f"/api/ledger?account_id={cash['id']}&from=2030-03-01&to=2030-02-01")
check(s == 400, "시작일이 종료일보다 늦으면 400")

# 14. 부가세 (과세 10%, 면세 0, 단가는 공급가액)
s, t2 = call("POST", "/api/items", {"code": "T002", "name": "과세품목", "unit": "EA",
                                    "purchase_price": "300", "sale_price": "1000", "tax_type": "과세"})
check(s == 201 and t2["tax_type"] == "과세", "과세 품목 등록 (tax_type 저장)")
t2_id = t2["id"]
s, _ = call("POST", "/api/items", {"code": "T003", "name": "잘못된과세", "tax_type": "잘못"})
check(s == 400, "과세구분 값이 잘못되면 400")

s, sv = call("POST", "/api/sales", {"date": "2030-04-05", "partner_id": partner_id, "lines": [
    {"item_id": t2_id, "qty": 2, "unit_price": 1000},
    {"item_id": item_id, "qty": 1, "unit_price": 500}]})
check(s == 201 and sv["supply"] == 2500 and sv["vat"] == 200 and sv["total"] == 2700,
      f"판매 과세/면세 혼합: 공급가 2500, 부가세 200, 합계 2700 (실제 {sv.get('supply')}/{sv.get('vat')}/{sv.get('total')})")
s, svd = call("GET", f"/api/sales/{sv['id']}")
check(s == 200 and sorted(l["vat"] for l in svd["lines"]) == [0, 200],
      "판매 줄별 부가세: 과세 줄 200, 면세 줄 0")
sv_v = vouchers_from(sv["doc_no"])
check(len(sv_v) == 1 and sv_v[0]["total"] == 2700, "판매 자동 전표 합계 2700")
s, svv = call("GET", f"/api/vouchers/{sv_v[0]['id']}")
ar_v = next((l for l in svv["lines"] if l["account_code"] == "1100"), None)
sales_v = next((l for l in svv["lines"] if l["account_code"] == "4000"), None)
vat_v = next((l for l in svv["lines"] if l["account_code"] == "2200"), None)
check(len(svv["lines"]) == 3 and ar_v and ar_v["debit"] == 2700
      and sales_v and sales_v["credit"] == 2500 and vat_v and vat_v["credit"] == 200,
      "판매 전표 3줄: 외상매출금 차변 2700 / 상품매출 대변 2500 / 부가세예수금 대변 200")

s, pv = call("POST", "/api/purchases", {"date": "2030-04-06", "partner_id": vendor_id, "lines": [
    {"item_id": t2_id, "qty": 3, "unit_price": 500}]})
check(s == 201 and pv["supply"] == 1500 and pv["vat"] == 150 and pv["total"] == 1650,
      "구매 과세: 공급가 1500, 부가세 150, 합계 1650")
pv_v = vouchers_from(pv["doc_no"])
s, pvd = call("GET", f"/api/vouchers/{pv_v[0]['id']}") if pv_v else (0, None)
inv_v = next((l for l in pvd["lines"] if l["account_code"] == "1200"), None) if pvd else None
inp_v = next((l for l in pvd["lines"] if l["account_code"] == "1300"), None) if pvd else None
ap_v = next((l for l in pvd["lines"] if l["account_code"] == "2100"), None) if pvd else None
check(pvd is not None and len(pvd["lines"]) == 3 and inv_v and inv_v["debit"] == 1500
      and inp_v and inp_v["debit"] == 150 and ap_v and ap_v["credit"] == 1650,
      "구매 전표 3줄: 상품 차변 1500 / 부가세대급금 차변 150 / 외상매입금 대변 1650")

s, rep = call("GET", "/api/vat?from=2030-04-01&to=2030-04-30")
check(s == 200 and rep["sales"]["supply"] == 2500 and rep["sales"]["vat"] == 200
      and rep["purchases"]["supply"] == 1500 and rep["purchases"]["vat"] == 150,
      f"부가세 신고 집계: 매출 2500/200, 매입 1500/150 (실제 {rep.get('sales')}/{rep.get('purchases')})")
check(rep["payable"] == 50 and rep["status"] == "납부", f"납부세액 50 (매출세액-매입세액) (실제 {rep.get('payable')})")
check(len(rep["sales_docs"]) == 1 and len(rep["purchase_docs"]) == 1, "부가세 신고 기간 내 전표 목록 포함")

s, tb_vat = call("GET", "/api/trial-balance?from=2030-04-01&to=2030-04-30")
check(s == 200 and tb_vat["balanced"] is True, "부가세 거래 포함 시산표 차대 균형")

# 판매 수정: 과세 1개(1000)만 남기면 세액 100으로 바뀌고 자동 전표도 3줄로 재생성되어야 함
s, sv2 = call("PUT", f"/api/sales/{sv['id']}", {"date": "2030-04-05", "partner_id": partner_id, "lines": [
    {"item_id": t2_id, "qty": 1, "unit_price": 1000}]})
check(s == 200 and sv2["supply"] == 1000 and sv2["vat"] == 100 and sv2["total"] == 1100,
      f"판매 수정 시 부가세 재계산 (1000/100/1100, 실제 {sv2.get('supply')}/{sv2.get('vat')}/{sv2.get('total')})")
sv_v2 = vouchers_from(sv["doc_no"])
check(len(sv_v2) == 1 and sv_v2[0]["total"] == 1100, "판매 수정 후 자동 전표 갱신 (중복 없이 1100)")
s, rep2 = call("GET", "/api/vat?from=2030-04-01&to=2030-04-30")
check(rep2["sales"]["vat"] == 100 and rep2["payable"] == -50 and rep2["status"] == "환급",
      f"수정 후 신고 집계: 매출세액 100, 환급 -50 (실제 {rep2.get('payable')})")

s, _ = call("GET", "/api/vat?from=2030-04-30&to=2030-04-01")
check(s == 400, "부가세 기간 시작일이 종료일보다 늦으면 400")

# 15. 재고 I 추가 메뉴: 기타입출고 / BOM / 생산 / 쇼핑몰 주문 / 재고수불부
def stock_of(code):
    _, rows = call("GET", f"/api/inventory?q={urllib.parse.quote(code)}")
    return next((r["on_hand"] for r in rows if r["code"] == code), None)


ids = {}
for code, name in [("T004", "기타입출고품"), ("T005", "완제품"), ("T006", "부품A"), ("T007", "부품B")]:
    s, it = call("POST", "/api/items", {"code": code, "name": name, "tax_type": "면세"})
    check(s == 201, f"재고 테스트 품목 {code} 등록")
    ids[code] = it["id"]

# 기타입출고
s, a1 = call("POST", "/api/adjustments", {"code": "ADJ-1", "date": "2030-05-01",
                                          "item_id": ids["T004"], "direction": "입고", "qty": 10})
check(s == 201 and a1["qty"] == 10, "기타입고 등록")
check(stock_of("T004") == 10, f"기타입고 후 재고 10 (실제 {stock_of('T004')})")
s, a2 = call("POST", "/api/adjustments", {"code": "ADJ-2", "date": "2030-05-10",
                                          "item_id": ids["T004"], "direction": "출고", "qty": 4})
check(s == 201 and stock_of("T004") == 6, f"기타출고 후 재고 6 (실제 {stock_of('T004')})")
s, _ = call("PUT", f"/api/adjustments/{a2['id']}", {"code": "ADJ-2", "date": "2030-05-10",
                                                    "item_id": ids["T004"], "direction": "출고", "qty": 5})
check(s == 200 and stock_of("T004") == 5, f"기타출고 수정 시 재고 재계산 5 (실제 {stock_of('T004')})")
s, _ = call("POST", "/api/adjustments", {"code": "ADJ-X", "date": "2030-05-10",
                                         "item_id": ids["T004"], "direction": "출고", "qty": 0})
check(s == 400, "기타입출고 수량 0이면 400")
s, _ = call("POST", "/api/adjustments", {"code": "ADJ-Y", "date": "2030-05-10",
                                         "item_id": ids["T004"], "direction": "이동", "qty": 1})
check(s == 400, "기타입출고 구분이 입고/출고가 아니면 400")
s, _ = call("POST", "/api/adjustments", {"code": "ADJ-Z", "date": "2030-05-10", "qty": 1})
check(s == 400, "기타입출고 품목 누락 시 400")
s, adj_list = call("GET", "/api/adjustments")
check(s == 200 and any(r["item_name"] == "기타입출고품" for r in adj_list), "기타입출고 목록에 품목명 포함")

# BOM 과 생산: 재고 준비 후 완제품 10개 생산 (부품A 2개, 부품B 0.5개씩 투입)
call("POST", "/api/adjustments", {"code": "ADJ-3", "date": "2030-05-01", "item_id": ids["T006"], "direction": "입고", "qty": 50})
call("POST", "/api/adjustments", {"code": "ADJ-4", "date": "2030-05-01", "item_id": ids["T007"], "direction": "입고", "qty": 10})
s, _ = call("POST", "/api/bom", {"code": "BOM-1", "item_id": ids["T005"], "component_id": ids["T006"], "qty_per": 2})
check(s == 201, "BOM 등록 (완제품-부품A 2)")
s, _ = call("POST", "/api/bom", {"code": "BOM-2", "item_id": ids["T005"], "component_id": ids["T007"], "qty_per": 0.5})
check(s == 201, "BOM 등록 (완제품-부품B 0.5)")
s, _ = call("POST", "/api/bom", {"code": "BOM-3", "item_id": ids["T005"], "component_id": ids["T005"], "qty_per": 1})
check(s == 400, "BOM 완제품과 투입재료가 같으면 400")
s, _ = call("POST", "/api/bom", {"code": "BOM-4", "item_id": ids["T005"], "component_id": ids["T006"], "qty_per": 1})
check(s == 409, "BOM 같은 완제품-재료 조합 중복이면 409")
s, _ = call("POST", "/api/bom", {"code": "BOM-5", "item_id": ids["T005"], "component_id": ids["T006"], "qty_per": 0})
check(s == 400, "BOM 투입수량 0이면 400")

s, pr = call("POST", "/api/productions", {"code": "PRD-1", "date": "2030-05-20", "item_id": ids["T005"], "qty": 10})
check(s == 201, "생산입력 등록")
check(stock_of("T005") == 10, f"생산 후 완제품 재고 10 (실제 {stock_of('T005')})")
check(stock_of("T006") == 30, f"생산 후 부품A 재고 50-20=30 (실제 {stock_of('T006')})")
check(stock_of("T007") == 5, f"생산 후 부품B 재고 10-5=5 (실제 {stock_of('T007')})")
s, _ = call("PUT", f"/api/productions/{pr['id']}", {"code": "PRD-1", "date": "2030-05-20", "item_id": ids["T005"], "qty": 4})
check(s == 200 and stock_of("T006") == 42 and stock_of("T005") == 4,
      f"생산 수량 수정 시 재료/완제품 재계산 (부품A 42, 완제품 4; 실제 {stock_of('T006')}/{stock_of('T005')})")
s, _ = call("POST", "/api/productions", {"code": "PRD-X", "date": "2030-05-20", "item_id": ids["T005"], "qty": 0})
check(s == 400, "생산수량 0이면 400")
s, pl = call("GET", "/api/productions")
check(s == 200 and pl[0]["item_name"] == "완제품", "생산 목록에 완제품명 포함")

# 재고수불부
s, lg_t6 = call("GET", f"/api/stock-ledger?item_id={ids['T006']}&from=2030-05-01&to=2030-05-31")
r6 = lg_t6["rows"][0]
check(s == 200 and r6["opening"] == 0 and r6["inbound"] == 50 and r6["outbound"] == -8 and r6["closing"] == 42,
      f"재고수불부 부품A: 기초 0, 입고 50, 출고 -8, 기말 42 (실제 {r6})")
check([d["balance"] for d in lg_t6["detail"]] == [50, 42] and lg_t6["detail"][1]["kind"] == "생산투입",
      "재고수불부 거래별 잔액 50 → 42 (생산투입)")
s, lg_t4 = call("GET", f"/api/stock-ledger?item_id={ids['T004']}&from=2030-05-05&to=2030-05-31")
r4 = lg_t4["rows"][0]
check(r4["opening"] == 10 and r4["inbound"] == 0 and r4["outbound"] == -5 and r4["closing"] == 5,
      f"재고수불부 기간 조회: 5/5 이전 입고 10 이 기초잔액 (실제 {r4})")
s, lg_all = call("GET", "/api/stock-ledger?from=2030-05-01&to=2030-05-31")
check(s == 200 and any(r["code"] == "T005" and r["closing"] == 4 for r in lg_all["rows"]),
      "재고수불부 전체 품목 조회 (완제품 기말 4)")
s, _ = call("GET", "/api/stock-ledger?from=2030-06-01&to=2030-05-01")
check(s == 400, "재고수불부 시작일이 종료일보다 늦으면 400")

# 쇼핑몰 주문 (수기 등록, 재고에는 반영되지 않음)
s, so_ = call("POST", "/api/shop_orders", {"code": "SHOP-1", "date": "2030-05-03", "mall": "자사몰",
                                           "buyer": "홍길동", "item_name": "볼펜 10개", "qty": 10,
                                           "amount": 45000, "status": "배송"})
check(s == 201 and so_["status"] == "배송", "쇼핑몰 주문 등록")
s, _ = call("POST", "/api/shop_orders", {"code": "SHOP-2", "date": "2030-05-03", "status": "취소"})
check(s == 400, "쇼핑몰 주문 상태가 잘못되면 400")
s, found = call("GET", f"/api/shop_orders?q={urllib.parse.quote('홍길동')}")
check(s == 200 and len(found) == 1, "쇼핑몰 주문 검색 (주문자)")

# 16. 나머지 메뉴: 재고 II / 관리 / 그룹웨어 / Self-Customizing
s, _ = call("POST", "/api/as_requests", {"code": "AS-1", "date": "2030-06-01", "partner_id": partner_id,
                                         "item_id": ids["T004"], "symptom": "고장", "status": "접수"})
check(s == 201, "A/S 접수 등록")
s, asl = call("GET", "/api/as_requests")
check(s == 200 and asl[0]["partner_name"] == "고객A" and asl[0]["item_name"] == "기타입출고품",
      "A/S 목록에 거래처명/품목명 포함")
s, _ = call("POST", "/api/as_requests", {"code": "AS-2", "date": "2030-06-01", "item_id": ids["T004"]})
check(s == 400, "A/S 접수는 거래처가 없으면 400")

s, _ = call("POST", "/api/serials", {"code": "SN-1", "item_id": ids["T005"], "lot_no": "L1"})
check(s == 201, "시리얼/로트 등록")
s, _ = call("POST", "/api/serials", {"code": "SN-1", "item_id": ids["T005"]})
check(s == 409, "시리얼번호 중복이면 409")
s, _ = call("POST", "/api/serials", {"code": "SN-2", "item_id": ids["T005"], "status": "분실"})
check(s == 400, "시리얼 상태 값이 잘못되면 400")

s, _ = call("POST", "/api/inspections", {"code": "QC-1", "date": "2030-06-02", "item_id": ids["T004"], "result": "불합격"})
check(s == 201, "품질검사 등록")
s, _ = call("POST", "/api/inspections", {"code": "QC-2", "date": "2030-06-02", "item_id": ids["T004"], "result": "보류"})
check(s == 400, "품질검사 결과 값이 잘못되면 400")

s, _ = call("POST", "/api/plans", {"code": "PL-1", "date": "2030-06-05", "item_id": ids["T005"], "qty": 5, "plan_type": "생산"})
check(s == 201, "계획 등록")
s, _ = call("POST", "/api/plans", {"code": "PL-2", "date": "2030-06-05", "item_id": ids["T005"], "qty": 0})
check(s == 400, "계획 수량 0이면 400")

s, so2 = call("POST", "/api/sales_orders", {"code": "ORD-1", "date": "2030-06-03", "partner_id": partner_id,
                                            "item_id": ids["T004"], "qty": 3, "amount": 9000})
check(s == 201 and so2["amount"] == 9000, "수주(오더) 등록")
check(stock_of("T004") == 5, f"수주는 재고에 반영되지 않음 (재고 5 유지, 실제 {stock_of('T004')})")

s, ex = call("POST", "/api/export_declarations", {"code": "EXP-1", "date": "2030-06-04", "partner_id": partner_id,
                                                  "currency": "USD", "amount": 1000})
check(s == 201, "수출신고 등록")
s, _ = call("POST", "/api/export_declarations", {"code": "EXP-2", "date": "2030-06-04", "partner_id": partner_id, "currency": "CNY"})
check(s == 400, "수출신고 통화가 목록에 없으면 400")

s, _ = call("POST", "/api/warehouses", {"code": "WH-1", "name": "본사창고", "zone": "A"})
check(s == 201, "창고 등록")
s, _ = call("POST", "/api/warehouses", {"code": "WH-2"})
check(s == 400, "창고명 누락 시 400")

# 급여 (근사치 공제) / 일용근로 (원천징수)
s, _ = call("POST", "/api/employees", {"code": "EMP-1", "name": "테스트직원", "base_pay": 3000000})
check(s == 201, "직원 등록")
_, emps = call("GET", "/api/employees")
e1 = next(r for r in emps if r["code"] == "EMP-1")
check(e1["pension"] == 135000 and e1["health"] == 106350 and e1["care"] == 13770 and e1["employment"] == 27000,
      f"4대보험 공제 항목 (실제 {e1['pension']}/{e1['health']}/{e1['care']}/{e1['employment']})")
check(e1["deduction"] == 282120 and e1["net_pay"] == 2717880, f"공제 합계 282120, 공제 후 2717880 (실제 {e1['deduction']}/{e1['net_pay']})")

s, dw = call("POST", "/api/daily_wages", {"code": "DW-1", "date": "2030-06-06", "name": "일용자", "job": "포장",
                                          "days": 3, "daily_rate": 200000})
check(s == 201, "일용근로 등록")
_, dws = call("GET", "/api/daily_wages")
d1 = next(r for r in dws if r["code"] == "DW-1")
check(d1["gross"] == 600000 and d1["income_tax"] == 4050 and d1["local_tax"] == 400 and d1["net_pay"] == 595550,
      f"일용 원천징수: 지급 600000, 소득세 4050, 지방세 400, 실지급 595550 (실제 {d1})")
s, _ = call("POST", "/api/daily_wages", {"code": "DW-2", "date": "2030-06-06", "name": "x", "days": 0, "daily_rate": 1})
check(s == 400, "일용근로 근무일수 0이면 400")

# 그룹웨어 / Self-Customizing 기록형 설정
for path, body, need_fail in [
    ("notices", {"code": "NT-1", "name": "공지", "date": "2030-06-01", "body": "내용"}, {"code": "NT-X"}),
    ("approvals", {"code": "AP-1", "name": "지출결의", "status": "기안"}, {"code": "AP-X", "status": "잘못"}),
    ("tasks", {"code": "TK-1", "name": "마감 준비", "status": "진행"}, {"code": "TK-X", "status": "잘못"}),
    ("customers", {"code": "CU-1", "name": "고객B", "phone": "010"}, {"code": "CU-X"}),
    ("mail_log", {"code": "ML-1", "name": "견적서", "recipient": "a@example.com"}, {"code": "ML-X"}),
    ("company", {"code": "CO-1", "name": "테스트상사", "biz_no": "123-45-67890"}, {"code": "CO-X"}),
    ("users", {"code": "user1", "name": "홍길동", "role": "관리자"}, {"code": "user2", "role": "총관리자"}),
    ("settings", {"code": "decimal", "name": "소수점 자리", "value": "0"}, {"code": "x"}),
]:
    s, created = call("POST", f"/api/{path}", body)
    check(s == 201, f"{path} 등록")
    s, lst = call("GET", f"/api/{path}")
    check(s == 200 and any(r["code"] == body["code"] for r in lst), f"{path} 목록 조회")
    s, _ = call("POST", f"/api/{path}", need_fail)
    check(s == 400, f"{path} 필수 항목/선택 값 검증 (400)")

_, notices = call("GET", "/api/notices")
nt_id = next(r["id"] for r in notices if r["code"] == "NT-1")
s, _ = call("PUT", f"/api/notices/{nt_id}", {"code": "NT-1", "name": "공지(수정)", "date": "2030-06-01"})
check(s == 200, "공유정보 수정")

# 이익관리 / 매출매입거래 (섹션 14의 2030-04 데이터 사용)
s, prof = call("GET", "/api/profit?from=2030-04-01&to=2030-04-30")
row = next((r for r in prof["rows"] if r["code"] == "T002"), None)
check(s == 200 and row is not None and row["sales_amount"] == 1000 and row["cost"] == 300
      and row["profit"] == 700 and row["margin"] == 70.0,
      f"이익관리: 판매 1000 - 원가 300 = 이익 700, 이익률 70% (실제 {row})")
s, _ = call("GET", "/api/profit?from=2030-05-01&to=2030-04-01")
check(s == 400, "이익관리 기간이 거꾸로면 400")

pcode = {p["id"]: p["code"] for p in call("GET", "/api/partners")[1]}
s, tr = call("GET", "/api/transactions?from=2030-04-01&to=2030-04-30")
prow = next((r for r in tr["rows"] if r["code"] == pcode[partner_id]), None)
vrow = next((r for r in tr["rows"] if r["code"] == pcode[vendor_id]), None)
check(s == 200 and prow is not None and prow["sales"] == 1100 and prow["receivable"] == 1300,
      f"매출매입거래: 고객A 4월 매출 1100, 외상매출 잔액 1300 (실제 {prow})")
check(vrow is not None and vrow["purchases"] == 1650 and vrow["payable"] == 1650,
      f"매출매입거래: 대한문구 4월 매입 1650, 외상매입 잔액 1650 (실제 {vrow})")

s, mt = call("GET", "/api/meta")
check(s == 200 and "bom" in mt and "employees" in mt and mt["employees"]["fields"][0] == "code",
      "메타 정보에 마스터 목록과 필드 포함")

# 17. 영업관리 / 구매관리: 주문서·발주서(재고·회계 전표 없음), 발주요청·단가요청, 판매현황·구매현황
# 2031-03 데이터만 사용해 다른 섹션과 섞이지 않게 합니다.
s, oi = call("POST", "/api/items", {"code": "OI-1", "name": "주문품목", "tax_type": "과세",
                                    "purchase_price": 400, "sale_price": 1000})
check(s == 201, "영업·구매 테스트 품목 등록")
oi_id = oi["id"]
s, oc = call("POST", "/api/partners", {"code": "OC-1", "name": "주문고객", "kind": "매출"})
oc_id = oc["id"]
s, ov = call("POST", "/api/partners", {"code": "OV-1", "name": "주문공급처", "kind": "매입"})
ov_id = ov["id"]

stock_before = stock_of("OI-1")
voucher_before = len(call("GET", "/api/vouchers")[1])

s, od = call("POST", "/api/orders", {"date": "2031-03-01", "partner_id": oc_id, "memo": "주문 테스트",
                                     "lines": [{"item_id": oi_id, "qty": 3, "unit_price": 1000}]})
check(s == 201 and od["supply"] == 3000 and od["vat"] == 300 and od["total"] == 3300,
      f"주문서 저장: 공급가액 3000 + 부가세 300 = 3300 (실제 {od})")
check(str(od.get("doc_no", "")).startswith("OD"), f"주문서 번호 OD 접두어 (실제 {od.get('doc_no')})")
check(stock_of("OI-1") == stock_before, "주문서는 재고를 바꾸지 않음")
check(len(call("GET", "/api/vouchers")[1]) == voucher_before, "주문서는 회계 전표를 만들지 않음")

s, _ = call("POST", "/api/orders", {"date": "2031-03-01", "partner_id": oc_id, "lines": []})
check(s == 400, "주문서 품목 줄이 없으면 400")

s, lst = call("GET", "/api/orders")
check(s == 200 and any(r["id"] == od["id"] for r in lst), "주문서 목록 조회")

s, od2 = call("PUT", f"/api/orders/{od['id']}", {"date": "2031-03-02", "partner_id": oc_id, "memo": "수정",
                                                 "lines": [{"item_id": oi_id, "qty": 2, "unit_price": 1000}]})
check(s == 200 and od2["total"] == 2200 and od2["doc_no"] == od["doc_no"], "주문서 수정 (번호 유지, 합계 2200)")

s, pso = call("POST", "/api/purchase-orders", {"date": "2031-03-05", "partner_id": ov_id,
                                               "lines": [{"item_id": oi_id, "qty": 5, "unit_price": 400}]})
check(s == 201 and pso["supply"] == 2000 and pso["vat"] == 200 and str(pso.get("doc_no", "")).startswith("PS"),
      f"발주서 저장: 공급가액 2000 + 부가세 200 (실제 {pso})")
check(stock_of("OI-1") == stock_before, "발주서는 재고를 바꾸지 않음")

s, _ = call("DELETE", f"/api/orders/{od2['id']}")
check(s == 200, "주문서 삭제")
s, _ = call("GET", f"/api/orders/{od2['id']}")
check(s == 404, "삭제한 주문서는 404")

# 판매·구매 전표는 재고와 현황 리포트에 반영되고, 주문서·발주서는 빠져야 함
s, _ = call("POST", "/api/sales", {"date": "2031-03-10", "partner_id": oc_id,
                                   "lines": [{"item_id": oi_id, "qty": 2, "unit_price": 1000}]})
s, _ = call("POST", "/api/purchases", {"date": "2031-03-11", "partner_id": ov_id,
                                        "lines": [{"item_id": oi_id, "qty": 5, "unit_price": 400}]})
check(stock_of("OI-1") == stock_before + 3, "판매 2 출고, 구매 5 입고 후 재고 +3")

s, rep = call("GET", "/api/sales-report?from=2031-03-01&to=2031-03-31")
row = next((r for r in rep["rows"] if r["code"] == "OI-1"), None)
check(s == 200 and row is not None and row["qty"] == 2 and row["supply"] == 2000 and row["vat"] == 200
      and row["total"] == 2200 and rep["totals"]["supply"] == 2000,
      f"판매현황: 판매 2개, 공급가액 2000, 세액 200 (주문서 제외) (실제 {row})")

s, prep = call("GET", "/api/purchase-report?from=2031-03-01&to=2031-03-31")
prow = next((r for r in prep["rows"] if r["code"] == "OI-1"), None)
check(s == 200 and prow is not None and prow["qty"] == 5 and prow["supply"] == 2000 and prow["vat"] == 200
      and prow["total"] == 2200, f"구매현황: 구매 5개, 공급가액 2000, 세액 200 (실제 {prow})")
s, _ = call("GET", "/api/sales-report?from=2031-05-01&to=2031-03-01")
check(s == 400, "판매현황 기간이 거꾸로면 400")

# 발주요청 / 단가요청 (기록형: 재고·회계에 반영하지 않음)
s, _ = call("POST", "/api/purchase_requests", {"code": "PR-1", "date": "2031-03-01", "item_id": oi_id, "qty": 10})
check(s == 201, "발주요청 등록")
s, _ = call("POST", "/api/purchase_requests", {"code": "PR-X", "date": "2031-03-01", "item_id": oi_id, "qty": 0})
check(s == 400, "발주요청 수량 0 이하 400")
s, _ = call("POST", "/api/purchase_requests", {"code": "PR-Y", "date": "2031-03-01", "item_id": oi_id,
                                               "qty": 1, "status": "잘못"})
check(s == 400, "발주요청 상태 값 검증 (400)")
s, lst = call("GET", "/api/purchase_requests")
check(s == 200 and any(r["code"] == "PR-1" and r["item_name"] == "주문품목" for r in lst),
      "발주요청 목록에 품목명 포함")

s, _ = call("POST", "/api/price_requests", {"code": "PQ-1", "date": "2031-03-02", "item_id": oi_id,
                                            "partner_id": ov_id, "price": 380})
check(s == 201, "단가요청 등록")
s, lst = call("GET", "/api/price_requests")
check(s == 200 and any(r["code"] == "PQ-1" and r["partner_name"] == "주문공급처" and r["price"] == 380
                       for r in lst), "단가요청 목록에 거래처명·단가 포함")
check(stock_of("OI-1") == stock_before + 3, "발주요청·단가요청은 재고를 바꾸지 않음")

# 18. 주문서 -> 판매 전환 (재고 출고, 회계 전표 생성, 중복 전환 차단, 판매 삭제 시 되돌림)
s, od3 = call("POST", "/api/orders", {"date": "2031-04-01", "partner_id": oc_id, "memo": "전환 테스트",
                                      "lines": [{"item_id": oi_id, "qty": 4, "unit_price": 1000}]})
check(s == 201, "전환용 주문서 등록")
stock_0 = stock_of("OI-1")
vouchers_0 = len(call("GET", "/api/vouchers")[1])

s, sale4 = call("POST", f"/api/orders/{od3['id']}/convert", {"date": "2031-04-05"})
check(s == 201 and str(sale4.get("doc_no", "")).startswith("SO") and sale4["date"] == "2031-04-05",
      f"주문서 전환: 판매 전표 생성, 날짜는 요청값 (실제 {sale4})")
check(sale4["supply"] == 4000 and sale4["vat"] == 400 and sale4["total"] == 4400,
      "전환된 판매 금액: 공급가액 4000, 세액 400")
check(len(sale4["lines"]) == 1 and sale4["lines"][0]["qty"] == 4, "전환된 판매에 품목 줄 복사")
check(sale4["memo"].startswith(f"주문서 {od3['doc_no']} 에서 전환"), "판매 적요에 주문서 번호 포함")
check(stock_of("OI-1") == stock_0 - 4, "전환 시 재고 출고 4")
check(len(call("GET", "/api/vouchers")[1]) == vouchers_0 + 1, "전환 시 회계 전표 자동 생성")

s, o3 = call("GET", f"/api/orders/{od3['id']}")
check(s == 200 and o3["sale_id"] == sale4["id"] and o3["sale_no"] == sale4["doc_no"],
      "주문서에 전환된 판매 번호 기록")

s, _ = call("POST", f"/api/orders/{od3['id']}/convert", {})
check(s == 400, "같은 주문서는 두 번 전환할 수 없음 (400)")
check(stock_of("OI-1") == stock_0 - 4, "중복 전환 시도로 재고가 바뀌지 않음")

s, _ = call("POST", "/api/orders/999999/convert", {})
check(s == 404, "없는 주문서 전환은 404")

s, sales_list = call("GET", "/api/sales")
check(any(r["id"] == sale4["id"] for r in sales_list), "전환된 판매가 판매 목록에 나타남")
s, rep2 = call("GET", "/api/sales-report?from=2031-04-01&to=2031-04-30")
r2 = next((r for r in rep2["rows"] if r["code"] == "OI-1"), None)
check(r2 is not None and r2["qty"] == 4, "판매현황에 전환된 판매 반영")

# 날짜를 생략하면 주문서 날짜를 씀
s, od4 = call("POST", "/api/orders", {"date": "2031-04-10", "partner_id": oc_id,
                                      "lines": [{"item_id": oi_id, "qty": 1, "unit_price": 1000}]})
s, sale5 = call("POST", f"/api/orders/{od4['id']}/convert", {})
check(s == 201 and sale5["date"] == "2031-04-10", "전환 날짜 생략 시 주문서 날짜 사용")
check(stock_of("OI-1") == stock_0 - 5, "두 번째 전환 후 재고 출고 누계 5")

# 판매 전표를 지우면 재고·회계 전표가 되돌아가고, 주문서는 다시 전환할 수 있음
s, _ = call("DELETE", f"/api/sales/{sale4['id']}")
check(s == 200, "전환된 판매 전표 삭제")
o3b = call("GET", f"/api/orders/{od3['id']}")[1]
check(o3b["sale_id"] is None, "판매 삭제 후 주문서의 전환 기록 해제")
check(stock_of("OI-1") == stock_0 - 1, "판매 삭제 시 그 판매의 재고 출고만 되돌림")
check(len(call("GET", "/api/vouchers")[1]) == vouchers_0 + 1, "판매 삭제 시 자동 회계 전표도 삭제 (남은 판매 1건분만)")

s, sale6 = call("POST", f"/api/orders/{od3['id']}/convert", {"date": "2031-04-06"})
check(s == 201 and stock_of("OI-1") == stock_0 - 5, "삭제 후 같은 주문서를 다시 전환할 수 있음")

# 19. 거래처등록 상세 항목 (기본 / 거래처정보 / 부가정보 탭 값, 기본값, 목록 검증)
s, pt = call("POST", "/api/partners", {
    "code": "PT-1", "name": "(유)상세테스트", "kind": "매출매입", "biz_no": "130-82-12778",
    "ceo": "김병성", "industry": "도소매", "business_type": "전자부품", "phone": "032-684-8123",
    "fax": "032-684-8125", "mobile": "010-1234-5678", "email": "a@example.com", "zip": "14550",
    "address": "경기도 부천시 원종로 64", "memo": "적요 테스트", "contact": "홍길동",
    "code_type": "사업자등록번호", "tax_partner": "PT-1", "branch_no": "0001", "use_flag": "YES",
    "bank_account": "국민 123-456", "first_date": "2030-01-02", "special_note": "특이사항",
    "building": "부천 아파트"})
check(s == 201 and pt["mobile"] == "010-1234-5678" and pt["industry"] == "도소매" and pt["use_flag"] == "YES",
      "거래처 상세 항목 저장")
s, lst = call("GET", "/api/partners")
row = next((r for r in lst if r["code"] == "PT-1"), {})
check(row.get("fax") == "032-684-8125" and row.get("bank_account") == "국민 123-456"
      and row.get("first_date") == "2030-01-02", "거래처 상세 항목 목록 조회")

s, pt2 = call("POST", "/api/partners", {"code": "PT-2", "name": "기본값 테스트"})
check(s == 201 and pt2["code_type"] == "사업자등록번호" and pt2["use_flag"] == "YES" and pt2["kind"] == "매출",
      "거래처 기본값: 코드구분 사업자등록번호, 사용 YES, 구분 매출")

s, _ = call("POST", "/api/partners", {"code": "PT-3", "name": "x", "code_type": "외계인"})
check(s == 400, "거래처코드구분에 목록 밖의 값이면 400")
s, _ = call("POST", "/api/partners", {"code": "PT-4", "name": "x", "use_flag": "MAYBE"})
check(s == 400, "사용구분에 목록 밖의 값이면 400")

s, upd = call("PUT", f"/api/partners/{pt['id']}", {"code": "PT-1", "name": "(유)상세테스트(수정)",
                                                  "use_flag": "NO", "mobile": "010-0000-0000"})
check(s == 200 and upd["use_flag"] == "NO" and upd["mobile"] == "010-0000-0000", "거래처 수정 (사용구분 NO)")

# 20. 엑셀(.xlsx) 내려받기
import io
import xml.etree.ElementTree as ET
import zipfile as zipmod

req = urllib.request.Request(BASE + "/api/xlsx", method="POST",
                             data=json.dumps({"headers": ["품목코드", "품목명", "입고단가"],
                                              "rows": [["X-1", "테스트 & <품목>", 1234.5], ["X-2", "두 번째", 7]]}).encode("utf-8"),
                             headers={"Content-Type": "application/json"})
with urllib.request.urlopen(req) as r:
    xctype = r.headers.get("Content-Type")
    xbytes = r.read()
zf_ = zipmod.ZipFile(io.BytesIO(xbytes))
sheet_xml = zf_.read("xl/worksheets/sheet1.xml").decode("utf-8")
check("spreadsheetml" in xctype and xbytes[:2] == b"PK", "엑셀 내려받기: .xlsx 응답 형식")
ET.fromstring(sheet_xml)  # 잘못된 XML이면 예외
check("테스트 &amp; &lt;품목&gt;" in sheet_xml and "두 번째" in sheet_xml, "엑셀 내용: 문자 이스케이프 처리")
check("<v>1234.5</v>" in sheet_xml and 'r="C2"' in sheet_xml, "엑셀 내용: 숫자는 숫자 셀로 기록")
check('r="A1"' in sheet_xml and "품목코드" in sheet_xml, "엑셀 헤더 행 포함")
s, _ = call("POST", "/api/xlsx", {"headers": "잘못", "rows": []})
check(s == 400, "엑셀 데이터 형식이 잘못되면 400")

# 21. 주문서 목록 (기간·진행상태·검색), 진행상태 일괄 변경, 담당자·납기일자
s, ol_p = call("POST", "/api/partners", {"code": "OL-1", "name": "목록고객", "kind": "매출"})
s, ol_i = call("POST", "/api/items", {"code": "OL-I", "name": "목록품목", "tax_type": "면세", "sale_price": 500})
_, o_a = call("POST", "/api/orders", {"date": "2032-02-01", "partner_id": ol_p["id"], "manager": "김담당",
              "due_date": "2032-02-10", "lines": [{"item_id": ol_i["id"], "qty": 2, "unit_price": 500},
                                                  {"item_id": oi_id, "qty": 1, "unit_price": 1000}]})
_, o_b = call("POST", "/api/orders", {"date": "2032-02-05", "partner_id": ol_p["id"],
              "lines": [{"item_id": ol_i["id"], "qty": 1, "unit_price": 500}]})
_, o_c = call("POST", "/api/orders", {"date": "2031-12-01", "partner_id": ol_p["id"],
              "lines": [{"item_id": ol_i["id"], "qty": 1, "unit_price": 500}]})
check(o_a["manager"] == "김담당" and o_a["due_date"] == "2032-02-10" and o_a["status"] == "미확인",
      "주문서 담당자·납기일자 저장, 기본 진행상태 미확인")

s, lst = call("GET", "/api/orders?from=2032-02-01&to=2032-02-28")
ids = {r["id"] for r in lst}
check(s == 200 and o_a["id"] in ids and o_b["id"] in ids and o_c["id"] not in ids, "주문서 목록: 기간 필터")
row = next(r for r in lst if r["id"] == o_a["id"])
check(row["first_item"] == "목록품목" and row["line_count"] == 2 and row["sale_no"] is None,
      "주문서 목록: 품목 요약, 줄 수, 생성 전표 없음")
s, by_partner = call("GET", "/api/orders?from=2032-02-01&to=2032-02-28&q=" + urllib.parse.quote("목록고객"))
check(len(by_partner) == 2, "주문서 목록: 거래처명 검색")
s, by_item = call("GET", "/api/orders?from=2032-02-01&to=2032-02-28&q=" + urllib.parse.quote("목록품목"))
check(len(by_item) == 2, "주문서 목록: 품목명 검색")
s, _ = call("GET", "/api/orders?from=2032-02-01&to=2032-02-28&status=" + urllib.parse.quote("없음"))
check(s == 400, "주문서 목록: 없는 진행상태는 400")
# 세부검색: 거래처·품목·담당자·주문번호·인쇄 여부 (AND 조건)
base = "/api/orders?from=2032-02-01&to=2032-02-28"
def q_(**kw):
    return base + "".join(f"&{k}=" + urllib.parse.quote(v) for k, v in kw.items())
s, _ = call("POST", f"/api/orders/{o_b['id']}/print", {})
check(s == 200, "세부검색 준비: 주문서 인쇄 표시")
s, d_partner = call("GET", q_(partner="목록고객"))
check(len(d_partner) == 2, "세부검색: 거래처")
s, d_item = call("GET", q_(item="목록품목"))
check(len(d_item) == 2, "세부검색: 품목")
s, d_mgr = call("GET", q_(manager="김담당"))
check([x["id"] for x in d_mgr] == [o_a["id"]], "세부검색: 담당자")
s, d_doc = call("GET", q_(doc=o_b["doc_no"]))
check([x["id"] for x in d_doc] == [o_b["id"]], "세부검색: 주문번호")
s, d_printed = call("GET", q_(printed="1"))
check({x["id"] for x in d_printed} == {o_b["id"]}, "세부검색: 인쇄 여부 (인쇄함)")
s, d_unprinted = call("GET", q_(printed="0"))
check(o_b["id"] not in {x["id"] for x in d_unprinted} and o_a["id"] in {x["id"] for x in d_unprinted},
      "세부검색: 인쇄 여부 (미인쇄)")
s, d_and = call("GET", q_(partner="목록고객", manager="김담당", printed="0"))
check([x["id"] for x in d_and] == [o_a["id"]], "세부검색: 여러 조건은 모두 만족해야 함")
s, _ = call("GET", q_(printed="9"))
check(s == 400, "세부검색: 인쇄 여부 값이 잘못되면 400")

s, r = call("POST", "/api/orders/status", {"ids": [o_a["id"], o_b["id"]], "status": "확인"})
check(s == 200 and r["updated"] == 2, "진행상태 일괄 변경 2건")
s, lst4 = call("GET", "/api/orders?from=2032-02-01&to=2032-02-28&status=" + urllib.parse.quote("확인"))
check({x["id"] for x in lst4} == {o_a["id"], o_b["id"]}, "진행상태 탭 필터 (확인)")
s, _ = call("POST", "/api/orders/status", {"ids": [o_a["id"]], "status": "잘못"})
check(s == 400, "진행상태 값 검증 (400)")
s, _ = call("POST", "/api/orders/status", {"ids": [], "status": "확인"})
check(s == 400, "진행상태 변경: 선택이 없으면 400")

s, sale_x = call("POST", f"/api/orders/{o_b['id']}/convert", {})
s, lst5 = call("GET", "/api/orders?from=2032-02-01&to=2032-02-28")
row_b = next(x for x in lst5 if x["id"] == o_b["id"])
check(row_b["status"] == "진행중(판매)" and row_b["sale_no"] == sale_x["doc_no"],
      "판매 전환 시 진행중(판매)으로 바뀌고 생성 전표 번호 표시")

s, upd = call("PUT", f"/api/orders/{o_a['id']}", {"date": "2032-02-01", "partner_id": ol_p["id"],
              "manager": "이담당", "due_date": "", "lines": [{"item_id": ol_i["id"], "qty": 2, "unit_price": 500}]})
check(s == 200 and upd["manager"] == "이담당" and upd["due_date"] == "" and upd["status"] == "확인",
      "주문서 수정: 담당자 변경, 납기일자 비움, 진행상태 유지")

# 22. 주문서 현장 정보: 거래처등록 값(건설사명·주소·담당자)을 화면에서 채우고, 주문서에 저장·수정
s, st_p = call("POST", "/api/partners", {"code": "ST-1", "name": "현장고객", "kind": "매출",
               "building": "한빛건설", "address": "서울시 강남구 1", "contact": "박현장"})
check(s == 201, "거래처 등록: 건설사명·주소·담당자 값")
s, parts_now = call("GET", "/api/partners")
row_p = next((x for x in parts_now if x["id"] == st_p["id"]), {})
check(row_p.get("building") == "한빛건설" and row_p.get("address") == "서울시 강남구 1"
      and row_p.get("contact") == "박현장", "거래처 목록에 현장 연동 값이 있음 (화면이 이 값을 씀)")

s, o_site = call("POST", "/api/orders", {"date": "2032-03-01", "partner_id": st_p["id"],
                 "site_name": "한빛건설 A동", "site_place": "1층 창고", "site_manager": "최담당",
                 "site_phone": "010-1234-5678", "lines": [{"item_id": ol_i["id"], "qty": 1, "unit_price": 500}]})
check(s == 201 and o_site["site_name"] == "한빛건설 A동" and o_site["site_place"] == "1층 창고"
      and o_site["site_manager"] == "최담당", "주문서 현장 정보 저장")
s, got_site = call("GET", f"/api/orders/{o_site['id']}")
check(got_site["site_name"] == "한빛건설 A동" and got_site["site_manager"] == "최담당"
      and got_site["site_phone"] == "010-1234-5678",
      "주문서 현장 정보 조회")
s, upd_site = call("PUT", f"/api/orders/{o_site['id']}", {"date": "2032-03-01", "partner_id": st_p["id"],
                   "site_name": "", "site_place": "2층 사무실", "site_manager": "", "site_phone": "",
                   "lines": [{"item_id": ol_i["id"], "qty": 1, "unit_price": 500}]})
check(s == 200 and upd_site["site_name"] == "" and upd_site["site_place"] == "2층 사무실"
      and upd_site["site_manager"] == "" and upd_site["site_phone"] == "", "주문서 현장 정보 수정: 비우기 가능")

# 23. 주문서 줄별 비고·비고1 저장, 수정, 판매 전표에는 비고가 없음
s, nt_o = call("POST", "/api/orders", {"date": "2032-04-01", "partner_id": st_p["id"],
               "lines": [{"item_id": ol_i["id"], "qty": 1, "unit_price": 500, "note": "A동 2층", "note2": "긴급"},
                         {"item_id": oi_id, "qty": 2, "unit_price": 1000}]})
check(s == 201 and nt_o["lines"][0]["note"] == "A동 2층" and nt_o["lines"][0]["note2"] == "긴급",
      "주문서 줄 비고·비고1 저장")
check(nt_o["lines"][1]["note"] == "" and nt_o["lines"][1]["note2"] == "",
      "비고를 안 적은 줄은 빈 값")
s, nt_upd = call("PUT", f"/api/orders/{nt_o['id']}", {"date": "2032-04-01", "partner_id": st_p["id"],
                 "lines": [{"item_id": ol_i["id"], "qty": 1, "unit_price": 500, "note": "", "note2": "변경"}]})
check(s == 200 and nt_upd["lines"][0]["note"] == "" and nt_upd["lines"][0]["note2"] == "변경",
      "주문서 수정: 비고 변경과 지우기")
s, nt_sale = call("POST", f"/api/orders/{nt_o['id']}/convert", {})
check(s == 201 and nt_sale["lines"] and "note" not in nt_sale["lines"][0],
      "주문서를 판매로 전환해도 판매 줄에는 비고 칸이 없음")

# 24. 주문서 인쇄 표시: 인쇄를 누르면 printed=1 (목록 음영), 주문서 내용은 그대로, 판매 전표는 영향 없음
s, pr_o = call("POST", "/api/orders", {"date": "2032-05-01", "partner_id": st_p["id"],
               "lines": [{"item_id": ol_i["id"], "qty": 3, "unit_price": 500, "note": "인쇄확인"}]})
check(s == 201 and pr_o.get("printed", 0) == 0, "새 주문서는 인쇄 전 상태")
s, printed_doc = call("POST", f"/api/orders/{pr_o['id']}/print", {})
check(s == 200 and printed_doc["printed"] == 1 and printed_doc["lines"][0]["note"] == "인쇄확인"
      and "item_spec" in printed_doc["lines"][0], "인쇄 표시: printed=1, 줄 내용과 규격 항목 포함")
check("partner_phone" in printed_doc and "partner_fax" in printed_doc,
      "인쇄 양식용: 거래처 전화·팩스 항목 포함")
s, lst_p = call("GET", "/api/orders?from=2032-05-01&to=2032-05-31")
row_pr = next(x for x in lst_p if x["id"] == pr_o["id"])
check(row_pr["printed"] == 1, "주문서 목록에 인쇄 표시가 나옴")
s, _ = call("POST", "/api/orders/999999/print", {})
check(s == 404, "없는 주문서 인쇄 표시는 404")

# 25. 판매 목록 (기간·검색): 판매조회 화면용, 품목명 요약과 줄 수
s, sl_s = call("POST", "/api/sales", {"date": "2032-06-01", "partner_id": st_p["id"], "memo": "판매조회확인",
               "lines": [{"item_id": ol_i["id"], "qty": 2, "unit_price": 1000},
                         {"item_id": oi_id, "qty": 1, "unit_price": 1000}]})
check(s == 201, "판매 조회 테스트용 전표 저장")
s, lst_s = call("GET", "/api/sales?from=2032-06-01&to=2032-06-30")
row_s = next((x for x in lst_s if x["id"] == sl_s["id"]), None)
check(row_s is not None and row_s["line_count"] == 2 and row_s["first_item"] == ol_i["name"],
      "판매 목록: 기간 안 전표 포함, 품목명 요약과 줄 수")
s, lst_q = call("GET", "/api/sales?from=2032-06-01&to=2032-06-30&q=" + urllib.parse.quote(ol_i["name"]))
check(any(x["id"] == sl_s["id"] for x in lst_q), "판매 목록 검색: 품목명으로 찾기")
s, lst_p2 = call("GET", "/api/sales?from=2032-06-01&to=2032-06-30&q=" + urllib.parse.quote(st_p["name"]))
check(any(x["id"] == sl_s["id"] for x in lst_p2), "판매 목록 검색: 거래처명으로 찾기")
# 조회 창 세부 조건 (거래처·품목·전표번호, 모두 만족)
base_s = "/api/sales?from=2032-06-01&to=2032-06-30"
s, d1 = call("GET", base_s + "&partner=" + urllib.parse.quote(st_p["name"]) + "&item=" + urllib.parse.quote(ol_i["name"]))
check(any(x["id"] == sl_s["id"] for x in d1), "판매 조회 창: 거래처와 품목을 함께 조건으로")
s, d2 = call("GET", base_s + "&partner=" + urllib.parse.quote("없는거래처zz"))
check(not any(x["id"] == sl_s["id"] for x in d2), "판매 조회 창: 맞지 않는 거래처는 제외")
s, d3 = call("GET", base_s + "&doc=" + urllib.parse.quote(sl_s["doc_no"]))
check([x["id"] for x in d3] == [sl_s["id"]], "판매 조회 창: 전표번호")
s, lst_n = call("GET", "/api/sales?from=2032-06-01&to=2032-06-30&q=" + urllib.parse.quote("없는검색어zz"))
check(s == 200 and not any(x["id"] == sl_s["id"] for x in lst_n), "판매 목록 검색: 맞지 않으면 제외")
s, lst_out = call("GET", "/api/sales?from=2033-01-01&to=2033-01-31")
check(s == 200 and not any(x["id"] == sl_s["id"] for x in lst_out), "판매 목록 기간: 밖의 전표는 제외")
s, lst_all = call("GET", "/api/sales")
check(s == 200 and any(x["id"] == sl_s["id"] for x in lst_all), "판매 목록: 기간 없이 부르면 최근 전표 포함")

# 26. 품목 구분 (자생산 / 외주구매): 주문서 → 구매 전환(외주구매 줄만) → 판매 전환
s, sup_p = call("POST", "/api/partners", {"code": "SUP-T1", "name": "외주공급처테스트", "kind": "매입"})
check(s == 201, "외주 공급처(매입 거래처) 등록")
s, out_i = call("POST", "/api/items", {"code": "OUT-T1", "name": "외주테스트품목", "unit": "EA",
                "purchase_price": 700, "sale_price": 1000, "source": "외주구매"})
check(s == 201 and out_i["source"] == "외주구매", "외주구매 품목 등록")
s, self_i = call("POST", "/api/items", {"code": "SELF-T1", "name": "자생테스트품목", "unit": "EA",
                 "purchase_price": 300, "sale_price": 900})
check(s == 201 and self_i["source"] == "자생산", "구분을 안 적은 품목은 자생산")
s, _ = call("POST", "/api/items", {"code": "BAD-T1", "name": "잘못된구분", "source": "직접생산"})
check(s == 400, "구분 값이 목록에 없으면 저장 안 됨")
s, ord_s = call("POST", "/api/orders", {"date": "2032-07-01", "partner_id": st_p["id"],
                "lines": [{"item_id": out_i["id"], "qty": 2, "unit_price": 1000},
                          {"item_id": self_i["id"], "qty": 1, "unit_price": 900}]})
check(s == 201, "외주·자생 품목이 섞인 주문서 저장")
s, _ = call("POST", f"/api/orders/{ord_s['id']}/convert", {})
check(s == 400, "외주구매 줄이 있으면 구매 전환 전에는 판매 전환 불가")
s, _ = call("POST", f"/api/orders/{ord_s['id']}/convert-purchase", {})
check(s == 400, "구매 전환은 공급처를 골라야 함")
s, pur = call("POST", f"/api/orders/{ord_s['id']}/convert-purchase", {"partner_id": sup_p["id"]})
check(s == 201 and len(pur["lines"]) == 1 and pur["lines"][0]["item_id"] == out_i["id"],
      "구매 전환: 외주구매 줄만 구매 전표로")
check(pur["lines"][0]["unit_price"] == 700, "구매 전환 단가는 품목의 구매단가")
s, ord_after_p = call("GET", f"/api/orders/{ord_s['id']}")
check(ord_after_p["purchase_id"] == pur["id"] and ord_after_p["purchase_no"] == pur["doc_no"],
      "주문서에 구매 전표 번호가 기록됨")
s, _ = call("POST", f"/api/orders/{ord_s['id']}/convert-purchase", {"partner_id": sup_p["id"]})
check(s == 400, "구매 전환은 한 번만 가능")
s, sale_s = call("POST", f"/api/orders/{ord_s['id']}/convert", {})
check(s == 201 and len(sale_s["lines"]) == 2, "구매 전환 후 판매 전환: 두 줄 모두 판매 전표로")
s, lst_o = call("GET", "/api/orders?from=2032-07-01&to=2032-07-31")
row_o = next(x for x in lst_o if x["id"] == ord_s["id"])
check(row_o["purchase_no"] == pur["doc_no"] and row_o["sale_no"] == sale_s["doc_no"],
      "주문서 목록에 구매·판매 전표 번호가 함께 나옴")
s, ord_self = call("POST", "/api/orders", {"date": "2032-07-02", "partner_id": st_p["id"],
                   "lines": [{"item_id": self_i["id"], "qty": 1, "unit_price": 900}]})
s, sale_self = call("POST", f"/api/orders/{ord_self['id']}/convert", {})
check(s == 201, "자생산품만 있는 주문서는 구매 없이 바로 판매 전환")
s, ord_del = call("POST", "/api/orders", {"date": "2032-07-03", "partner_id": st_p["id"],
                  "lines": [{"item_id": out_i["id"], "qty": 1, "unit_price": 1000}]})
s, pur_del = call("POST", f"/api/orders/{ord_del['id']}/convert-purchase", {"partner_id": sup_p["id"]})
s, _ = call("DELETE", f"/api/purchases/{pur_del['id']}")
s, ord_del_after = call("GET", f"/api/orders/{ord_del['id']}")
check(s == 200 and ord_del_after["purchase_id"] is None, "구매 전표를 지우면 주문서는 다시 구매 전환 가능")

# 27. 외주구매 재고 우선: 미리 산 재고가 있으면 구매 없이 출고, 모자라는 수량만 구매
def stock_of(item_id):
    s_, inv = call("GET", "/api/inventory?q=" + urllib.parse.quote("OUT-T1"))
    return next(x["on_hand"] for x in inv if x["id"] == item_id)


check(stock_of(out_i["id"]) == 0, "재고 테스트 시작: 외주 테스트 품목 재고 0")
s, pre_buy = call("POST", "/api/purchases", {"date": "2032-07-10", "partner_id": sup_p["id"],
                  "lines": [{"item_id": out_i["id"], "qty": 5, "unit_price": 700}]})
check(s == 201 and stock_of(out_i["id"]) == 5, "미리 구매: 재고 5 입고")
s, ord_have = call("POST", "/api/orders", {"date": "2032-07-11", "partner_id": st_p["id"],
                   "lines": [{"item_id": out_i["id"], "qty": 3, "unit_price": 1000}]})
s, _ = call("POST", f"/api/orders/{ord_have['id']}/convert-purchase", {"partner_id": sup_p["id"]})
check(s == 400, "재고가 충분하면 구매 전환 안 함")
s, sale_have = call("POST", f"/api/orders/{ord_have['id']}/convert", {})
check(s == 201 and stock_of(out_i["id"]) == 2, "재고가 충분하면 구매 없이 판매 전환, 재고 3 출고")
s, ord_part = call("POST", "/api/orders", {"date": "2032-07-12", "partner_id": st_p["id"],
                   "lines": [{"item_id": out_i["id"], "qty": 4, "unit_price": 1000}]})
s, _ = call("POST", f"/api/orders/{ord_part['id']}/convert", {})
check(s == 400, "재고가 모자라면 구매 전환 전에는 판매 전환 불가")
s, part_pur = call("POST", f"/api/orders/{ord_part['id']}/convert-purchase", {"partner_id": sup_p["id"]})
check(s == 201 and len(part_pur["lines"]) == 1 and part_pur["lines"][0]["qty"] == 2,
      "모자라는 2개만 구매 전표로 (재고 2 보유)")
s, ord_part_doc = call("GET", f"/api/orders/{ord_part['id']}")
check(ord_part_doc["lines"][0]["on_hand"] == 4, "주문서 줄에 현재고 표시 (구매 입고 후 재고 4)")
s, sale_part = call("POST", f"/api/orders/{ord_part['id']}/convert", {})
check(s == 201 and stock_of(out_i["id"]) == 0, "구매 후 판매 전환: 재고 0")
s, ord_no = call("POST", "/api/orders", {"date": "2032-07-13", "partner_id": st_p["id"],
                 "lines": [{"item_id": out_i["id"], "qty": 1, "unit_price": 1000}]})
s, _ = call("POST", f"/api/orders/{ord_no['id']}/convert", {})
check(s == 400, "재고 0에서 구매 없이 판매 전환은 막힘")

# 28. 회사정보: 팩스, 도장 이미지 저장·조회, 이미지가 아니면 거부
tiny_png = "data:image/png;base64," + "iVBORw0KGgo="
s, co = call("POST", "/api/company", {"code": "CO-T1", "name": "도장테스트상사", "phone": "032-000-0000",
             "fax": "032-000-0001", "stamp": tiny_png})
check(s == 201 and co["fax"] == "032-000-0001" and co["stamp"] == tiny_png, "회사정보: 팩스와 도장 저장")
s, co_list = call("GET", "/api/company")
row_co = next(x for x in co_list if x["id"] == co["id"])
check(row_co["stamp"] == tiny_png and row_co["fax"] == "032-000-0001", "회사정보 목록에 팩스와 도장이 나옴")
s, _ = call("POST", "/api/company", {"code": "CO-T2", "name": "잘못된도장", "stamp": "not-an-image"})
check(s == 400, "도장은 이미지 데이터가 아니면 저장 안 됨")
s, _ = call("POST", "/api/company", {"code": "CO-T3", "name": "큰도장", "stamp": "data:image/png;base64," + "A" * 700_000})
check(s == 400, "도장 이미지 500KB 넘으면 저장 안 됨")

# 29. 수금: 저장하면 보통예금/외상매출금 전표가 생기고, 삭제하면 전표도 함께 지워짐
import sqlite3


def db_rows(sql, args=()):
    con = sqlite3.connect(server.DB_PATH)
    con.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in con.execute(sql, args).fetchall()]
    finally:
        con.close()


def db_exec(sql, args=()):
    con = sqlite3.connect(server.DB_PATH)
    try:
        con.execute("PRAGMA foreign_keys = ON")
        con.execute(sql, args)
        con.commit()
    finally:
        con.close()


s, rc = call("POST", "/api/receipts", {"date": "2032-06-15", "partner_id": st_p["id"], "amount": 3000, "memo": "수금확인"})
check(s == 201 and rc["doc_no"] == "RC-20320615-0001" and rc["partner_name"] == st_p["name"] and rc["amount"] == 3000,
      "수금 저장: 전표번호 RC-날짜-순번과 거래처명")
s, rc2 = call("POST", "/api/receipts", {"date": "2032-06-15", "partner_id": st_p["id"], "amount": 500})
check(s == 201 and rc2["doc_no"] == "RC-20320615-0002", "수금 전표번호: 같은 날 두 번째는 0002")
vl = db_rows("SELECT a.code, l.debit, l.credit FROM vouchers v JOIN voucher_lines l ON l.voucher_id = v.id "
             "JOIN accounts a ON a.id = l.account_id WHERE v.source_kind='receipt' AND v.source_id=?", (rc["id"],))
check(sorted((x["code"], x["debit"], x["credit"]) for x in vl) == [("1020", 3000.0, 0.0), ("1100", 0.0, 3000.0)],
      "수금 전표: 보통예금(차변) / 외상매출금(대변) 3000원")
s, rl = call("GET", "/api/receipts?from=2032-06-01&to=2032-06-30")
check(s == 200 and rl["totals"]["amount"] == 3500 and any(x["id"] == rc["id"] for x in rl["rows"]),
      "수금 목록: 기간 안 수금과 합계")
s, rlp = call("GET", "/api/receipts?from=2032-06-01&to=2032-06-30&partner=" + urllib.parse.quote(st_p["name"]))
check(len(rlp["rows"]) == 2, "수금 목록: 거래처 조건")
s, _ = call("POST", "/api/receipts", {"date": "2032-06-15", "partner_id": st_p["id"], "amount": 0})
check(s == 400, "수금 저장: 0원은 거부")
s, _ = call("POST", "/api/receipts", {"date": "2032-06-15", "partner_id": "", "amount": 100})
check(s == 400, "수금 저장: 거래처 없으면 거부")
s, _ = call("POST", "/api/receipts", {"date": "2032-06-15", "partner_id": 999999, "amount": 100})
check(s == 400, "수금 저장: 없는 거래처는 거부")
s, dr = call("DELETE", f"/api/receipts/{rc2['id']}")
check(s == 200, "수금 삭제")
left = db_rows("SELECT id FROM vouchers WHERE source_kind='receipt' AND source_id=?", (rc2["id"],))
check(left == [], "수금 삭제: 전표도 함께 삭제")

# 30. 판매단가 일괄변경: 금액 더하기 / 인상 / 인하 / 빼기, 잘못된 입력 거부
def price_of(item_id):
    return next(x for x in call("GET", "/api/items")[1] if x["id"] == item_id)["sale_price"]


s, bp = call("POST", "/api/sale-price-bulk", {"mode": "add", "value": 100, "ids": [ol_i["id"]]})
check(s == 200 and bp["changed"] == 1 and price_of(ol_i["id"]) == 600, "판매단가 일괄변경: 금액 더하기 (500 → 600)")
call("POST", "/api/sale-price-bulk", {"mode": "up", "value": 10, "ids": [ol_i["id"]]})
check(price_of(ol_i["id"]) == 660, "판매단가 일괄변경: 10% 인상 (660)")
call("POST", "/api/sale-price-bulk", {"mode": "down", "value": 10, "ids": [ol_i["id"]]})
check(price_of(ol_i["id"]) == 594, "판매단가 일괄변경: 10% 인하 (594)")
call("POST", "/api/sale-price-bulk", {"mode": "sub", "value": 94, "ids": [ol_i["id"]]})
check(price_of(ol_i["id"]) == 500, "판매단가 일괄변경: 금액 빼기 (500)")
s, _ = call("POST", "/api/sale-price-bulk", {"mode": "x", "value": 1, "ids": [ol_i["id"]]})
check(s == 400, "판매단가 일괄변경: 없는 방식은 거부")
s, _ = call("POST", "/api/sale-price-bulk", {"mode": "add", "value": 1, "ids": []})
check(s == 400, "판매단가 일괄변경: 품목을 고르지 않으면 거부")
s, _ = call("POST", "/api/sale-price-bulk", {"mode": "add", "value": -1, "ids": [ol_i["id"]]})
check(s == 400, "판매단가 일괄변경: 음수 값은 거부")

# 31. 판매할인현황 / 회계미반영 / 판매일괄회계반영 / 출하
s, di = call("POST", "/api/items", {"code": "DISC-1", "name": "할인품목", "tax_type": "면세", "sale_price": 1500})
check(s == 201, "할인 테스트용 품목 저장")
s, dsale = call("POST", "/api/sales", {"date": "2032-07-10", "partner_id": st_p["id"], "memo": "할인확인",
                                        "lines": [{"item_id": di["id"], "qty": 2, "unit_price": 1000}]})
check(s == 201, "할인 테스트용 판매 전표 저장 (기준가 1500, 판매가 1000)")
s, dr = call("GET", "/api/sales-discount?from=2032-07-01&to=2032-07-31")
mine = [r for r in dr["rows"] if r["doc_no"] == dsale["doc_no"]]
check(len(mine) == 1 and mine[0]["discount"] == 1000.0 and mine[0]["rate"] == 33.3,
      "판매할인현황: 기준가보다 싸게 판 줄의 할인액(1000)과 할인율(33.3%)")
check(all(r["discount"] > 0 for r in dr["rows"]) and dr["totals"]["discount"] >= 1000,
      "판매할인현황: 할인 줄만 나오고 합계 포함")
s, un = call("GET", "/api/sales-unreflected?from=2032-07-01&to=2032-07-31")
check(not any(r["id"] == dsale["id"] for r in un["rows"]), "회계미반영: 자동 전표가 있으면 목록에 없음")
db_exec("DELETE FROM voucher_lines WHERE voucher_id IN (SELECT id FROM vouchers WHERE source_kind='sale' AND source_id=?)", (dsale["id"],))
db_exec("DELETE FROM vouchers WHERE source_kind='sale' AND source_id=?", (dsale["id"],))
s, un = call("GET", "/api/sales-unreflected?from=2032-07-01&to=2032-07-31")
row_u = next((r for r in un["rows"] if r["id"] == dsale["id"]), None)
check(row_u is not None and row_u["status"] == "미반영" and row_u["voucher_total"] == 0,
      "회계미반영: 전표가 없으면 '미반영'")
s, rf = call("POST", "/api/sales-reflect", {"ids": [dsale["id"]]})
check(s == 200 and rf["reflected"] == 1, "판매일괄회계반영: 선택한 전표 반영")
s, un = call("GET", "/api/sales-unreflected?from=2032-07-01&to=2032-07-31")
check(not any(r["id"] == dsale["id"] for r in un["rows"]), "판매일괄회계반영 뒤 미반영 목록에서 빠짐")
db_exec("UPDATE vouchers SET total = total + 1 WHERE source_kind='sale' AND source_id=?", (dsale["id"],))
s, un = call("GET", "/api/sales-unreflected?from=2032-07-01&to=2032-07-31")
row_u = next((r for r in un["rows"] if r["id"] == dsale["id"]), None)
check(row_u is not None and row_u["status"] == "금액 상이", "회계미반영: 전표 금액이 다르면 '금액 상이'")
s, _ = call("POST", "/api/sales-reflect", {"ids": []})
check(s == 400, "판매일괄회계반영: 선택 없으면 거부")
s, sh = call("GET", "/api/shipments?from=2032-07-01&to=2032-07-31")
mine_s = [r for r in sh["rows"] if r["doc_no"] == dsale["doc_no"]]
check(len(mine_s) == 1 and mine_s[0]["qty"] == 2 and mine_s[0]["item_code"] == "DISC-1",
      "출하: 판매 출고 수량이 양수로 보임 (2개)")

# 32. 판매입력에서 주문서 불러오기: 저장하면 주문서가 전환됨, 중복·거래처 다름은 거부, 판매 삭제 시 해제
s, parts_ = call("GET", "/api/partners")
other_pid = next((x["id"] for x in parts_ if x["id"] != oc_id and "매출" in x["kind"]), None)
s, od6 = call("POST", "/api/orders", {"date": "2031-05-01", "partner_id": oc_id,
                                      "lines": [{"item_id": oi_id, "qty": 2, "unit_price": 1000}]})
s, sale7 = call("POST", "/api/sales", {"date": "2031-05-02", "partner_id": oc_id, "memo": "불러오기",
                                       "source_order_ids": [od6["id"]],
                                       "lines": [{"item_id": oi_id, "qty": 2, "unit_price": 1000}]})
check(s == 201, "주문서를 불러와 판매 저장")
o6 = call("GET", f"/api/orders/{od6['id']}")[1]
check(o6["sale_id"] == sale7["id"] and o6["status"] == "진행중(판매)", "불러온 주문서가 그 판매로 전환 기록됨")
s, _ = call("POST", "/api/sales", {"date": "2031-05-03", "partner_id": oc_id,
                                   "source_order_ids": [od6["id"]],
                                   "lines": [{"item_id": oi_id, "qty": 2, "unit_price": 1000}]})
check(s == 400, "이미 전환된 주문서는 다시 불러올 수 없음 (400)")
if other_pid:
    s, _ = call("POST", "/api/sales", {"date": "2031-05-03", "partner_id": other_pid,
                                       "source_order_ids": [od6["id"]],
                                       "lines": [{"item_id": oi_id, "qty": 2, "unit_price": 1000}]})
    check(s == 400, "거래처가 다른 주문서는 불러올 수 없음 (400)")
s, _ = call("POST", "/api/sales", {"date": "2031-05-03", "partner_id": oc_id, "source_order_ids": [999999],
                                   "lines": [{"item_id": oi_id, "qty": 1, "unit_price": 1000}]})
check(s == 404, "없는 주문서 불러오기는 404")
s, _ = call("DELETE", f"/api/sales/{sale7['id']}")
check(call("GET", f"/api/orders/{od6['id']}")[1]["sale_id"] is None, "불러온 판매 삭제 시 주문서 전환 기록 해제")

# 33. 판매 위쪽 항목 (납기일자·담당자·현장 정보): 저장·수정, 주문서 전환 때 옮겨짐
hdr = {"due_date": "2031-06-10", "manager": "김담당", "site_name": "테스트현장",
       "site_place": "1층", "site_manager": "박현장", "site_phone": "010-1"}
s, sale8 = call("POST", "/api/sales", {"date": "2031-06-01", "partner_id": oc_id, **hdr,
                                       "lines": [{"item_id": oi_id, "qty": 1, "unit_price": 1000}]})
check(s == 201 and sale8["due_date"] == "2031-06-10" and sale8["manager"] == "김담당"
      and sale8["site_name"] == "테스트현장" and sale8["site_phone"] == "010-1",
      "판매 위쪽 항목 저장 (납기·담당자·현장 4칸)")
s, sale8b = call("PUT", f"/api/sales/{sale8['id']}", {"date": "2031-06-01", "partner_id": oc_id,
                                                      **{**hdr, "manager": "이담당"},
                                                      "lines": [{"item_id": oi_id, "qty": 1, "unit_price": 1000}]})
check(s == 200 and sale8b["manager"] == "이담당" and sale8b["site_name"] == "테스트현장",
      "판매 위쪽 항목 수정")
s, od7 = call("POST", "/api/orders", {"date": "2031-06-02", "partner_id": oc_id, "manager": "주문담당",
                                      "site_name": "주문현장",
                                      "lines": [{"item_id": oi_id, "qty": 1, "unit_price": 1000}]})
s, sale9 = call("POST", f"/api/orders/{od7['id']}/convert", {"date": "2031-06-03"})
check(s == 201 and sale9["manager"] == "주문담당" and sale9["site_name"] == "주문현장",
      "주문서 전환 시 담당자·현장 정보를 판매로 옮김")
call("DELETE", f"/api/sales/{sale9['id']}")
call("DELETE", f"/api/sales/{sale8['id']}")

# 34. 주문서 줄 목록 (이전 주문서 불러오기 창): 줄마다 한 행, 거래처·품목 검색, 머리 정보 포함
s, od8 = call("POST", "/api/orders", {"date": "2031-07-01", "partner_id": oc_id, "memo": "줄목록", "manager": "줄담당",
                                      "site_name": "줄현장",
                                      "lines": [{"item_id": oi_id, "qty": 2, "unit_price": 1000, "note": "줄비고"},
                                                {"item_id": oi_id, "qty": 5, "unit_price": 300}]})
s, rows8 = call("GET", "/api/order-lines?from=2031-07-01&to=2031-07-31")
mine8 = [r for r in rows8 if r["order_id"] == od8["id"]]
check(s == 200 and len(mine8) == 2, "주문서 줄 목록: 줄마다 한 행 (2줄)")
check(mine8 and mine8[0]["manager"] == "줄담당" and mine8[0]["site_name"] == "줄현장" and mine8[0]["partner_id"] == oc_id,
      "주문서 줄 목록: 거래처·담당자·현장 정보 포함")
check(any(r["note"] == "줄비고" for r in mine8), "주문서 줄 목록: 줄별 비고 포함")
s, rows8q = call("GET", f"/api/order-lines?from=2031-07-01&to=2031-07-31&q={urllib.parse.quote(od8['doc_no'])}")
check(s == 200 and len(rows8q) == 2, "주문서 줄 목록: 전표번호로 검색")
s, rows8e = call("GET", f"/api/order-lines?from=2031-07-01&to=2031-07-31&q={urllib.parse.quote('없는품목XYZ')}")
check(s == 200 and rows8e == [], "주문서 줄 목록: 맞는 줄이 없으면 빈 목록")
call("DELETE", f"/api/orders/{od8['id']}")

# 35. 판매 목록 (판매조회): 공급가액·거래유형·회계반영 여부를 함께 돌려줍니다
s, sl35 = call("POST", "/api/sales", {"date": "2031-08-01", "partner_id": partner_id, "memo": "목록표시",
                                      "lines": [{"item_id": item_id, "qty": 2, "unit_price": 1000}]})
s, rows35 = call("GET", "/api/sales?from=2031-08-01&to=2031-08-31")
mine35 = [r for r in rows35 if r["id"] == sl35["id"]]
check(s == 200 and len(mine35) == 1, "판매 목록: 저장한 전표가 조회됨")
check(mine35 and mine35[0]["supply"] == sl35["supply"] and mine35[0]["total"] == sl35["total"],
      "판매 목록: 공급가액(supply)·금액(total)이 전표와 같음")
check(mine35 and mine35[0]["tax_types"] == "면세",
      f"판매 목록: 거래유형(과세구분)이 품목(면세)과 같음 (실제 {mine35 and mine35[0]['tax_types']})")
check(mine35 and isinstance(mine35[0]["voucher_count"], int), "판매 목록: 회계 전표 개수 포함")
call("DELETE", f"/api/sales/{sl35['id']}")

# 36. 판매 전표: 출하창고 · 진행상태(미확인/확인) · 인쇄 표시
s, wh36 = call("POST", "/api/warehouses", {"code": "W36", "name": "본창고36"})
check(s == 201, "창고 기준정보 등록 (출하창고 선택용)")
s, sw = call("POST", "/api/sales", {"date": "2031-09-01", "partner_id": partner_id, "memo": "상태테스트",
                                    "warehouse_id": wh36["id"],
                                    "lines": [{"item_id": item_id, "qty": 1, "unit_price": 1000}]})
check(s == 201 and sw["warehouse_id"] == wh36["id"], "판매 저장: 출하창고 저장")
check(sw["status"] == "미확인", "판매 저장: 진행상태 기본값은 미확인")
s, sw_list = call("GET", "/api/sales?from=2031-09-01&to=2031-09-30")
mine36 = [r for r in sw_list if r["id"] == sw["id"]]
check(mine36 and mine36[0]["warehouse_name"] == "본창고36", "판매 목록: 창고명 표시")
check(mine36 and mine36[0]["printed"] == 0, "판매 목록: 처음에는 인쇄 표시 없음")
s, _ = call("POST", "/api/sales", {"date": "2031-09-01", "partner_id": partner_id, "warehouse_id": 999999,
                                   "lines": [{"item_id": item_id, "qty": 1, "unit_price": 1000}]})
check(s == 400, "판매 저장: 없는 창고는 400")
s, nowh = call("POST", "/api/sales", {"date": "2031-09-01", "partner_id": partner_id,
                                      "lines": [{"item_id": item_id, "qty": 1, "unit_price": 1000}]})
check(s == 201 and nowh["warehouse_id"] is None, "판매 저장: 창고를 비우면 지정 안 함")
s, _ = call("POST", "/api/sales/status", {"ids": [sw["id"]], "status": "확인"})
check(s == 200, "진행상태 변경 (미확인 → 확인)")
s, conf = call("GET", f"/api/sales?from=2031-09-01&to=2031-09-30&status={urllib.parse.quote('확인')}")
check(any(r["id"] == sw["id"] for r in conf) and not any(r["id"] == nowh["id"] for r in conf),
      "판매 목록: 확인 탭은 확인된 전표만")
s, unconf = call("GET", f"/api/sales?from=2031-09-01&to=2031-09-30&status={urllib.parse.quote('미확인')}")
check(any(r["id"] == nowh["id"] for r in unconf) and not any(r["id"] == sw["id"] for r in unconf),
      "판매 목록: 미확인 탭은 미확인 전표만")
s, _ = call("POST", "/api/sales/status", {"ids": [sw["id"]], "status": "결재중"})
check(s == 200, "진행상태 변경: 결재중으로 바꿀 수 있음")
s, appr = call("GET", f"/api/sales?from=2031-09-01&to=2031-09-30&status={urllib.parse.quote('결재중')}")
check(any(r["id"] == sw["id"] for r in appr) and not any(r["id"] == nowh["id"] for r in appr),
      "판매 목록: 결재중 탭은 결재중 전표만")
s, _ = call("POST", "/api/sales/status", {"ids": [sw["id"]], "status": "확인"})
check(s == 200, "진행상태 변경: 결재가 끝나면 확인으로")
s, _ = call("POST", "/api/sales/status", {"ids": [sw["id"]], "status": "없는상태"})
check(s == 400, "진행상태 변경: 없는 상태는 400")
s, _ = call("POST", "/api/sales/status", {"ids": [], "status": "확인"})
check(s == 400, "진행상태 변경: 선택 없으면 400")
s, _ = call("GET", f"/api/sales?from=2031-09-01&to=2031-09-30&status={urllib.parse.quote('엉뚱한값')}")
check(s == 400, "판매 목록: 없는 진행상태로 거르면 400")
s, pr = call("POST", f"/api/sales/{sw['id']}/print", {})
check(s == 200 and pr["printed"] == 1, "인쇄 표시: 전표에 인쇄 기록")
s, sw_list2 = call("GET", "/api/sales?from=2031-09-01&to=2031-09-30")
check(any(r["id"] == sw["id"] and r["printed"] == 1 for r in sw_list2), "판매 목록: 인쇄한 전표는 printed=1")
s, _ = call("POST", "/api/sales/999999/print", {})
check(s == 404, "인쇄 표시: 없는 전표는 404")
s, upd36 = call("PUT", f"/api/sales/{sw['id']}", {"date": "2031-09-01", "partner_id": partner_id, "memo": "상태테스트",
                                                  "warehouse_id": "", "lines": [{"item_id": item_id, "qty": 1, "unit_price": 1000}]})
check(s == 200 and upd36["warehouse_id"] is None and upd36["status"] == "확인" and upd36["printed"] == 1,
      "판매 수정: 창고만 바뀌고 진행상태·인쇄 표시는 유지")
call("DELETE", f"/api/sales/{sw['id']}")
call("DELETE", f"/api/sales/{nowh['id']}")
call("DELETE", f"/api/warehouses/{wh36['id']}")

# 9. 정적 파일
static_path = os.path.join(HERE, "static", "index.html")
if os.path.isfile(static_path):
    with urllib.request.urlopen(BASE + "/") as r:
        check(r.status == 200 and b"<html" in r.read(), "메인 페이지 제공")
    try:
        urllib.request.urlopen(BASE + "/..%2Fserver.py")
        check(False, "정적 경로 탈출 차단")
    except urllib.error.HTTPError as e:
        check(e.code == 404, "정적 경로 탈출 차단 (404)")
else:
    print("SKIP 정적 파일 테스트 (static/index.html 없음)")

# 37. 주문서 진행상태 흐름: 미확인 → 진행중(발주) → 진행중(판매) → 완료(판매 확인) 과 되돌리기
s, fl_o = call("POST", "/api/orders", {"date": "2032-08-01", "partner_id": st_p["id"],
               "lines": [{"item_id": out_i["id"], "qty": 1, "unit_price": 1000}]})
check(s == 201 and fl_o["status"] == "미확인", "주문서 저장: 미확인")
s, fl_p = call("POST", f"/api/orders/{fl_o['id']}/convert-purchase", {"partner_id": sup_p["id"]})
check(s == 201 and call("GET", f"/api/orders/{fl_o['id']}")[1]["status"] == "진행중(발주)",
      "구매 전환하면 진행중(발주)")
s, fl_s = call("POST", f"/api/orders/{fl_o['id']}/convert", {})
check(s == 201 and call("GET", f"/api/orders/{fl_o['id']}")[1]["status"] == "진행중(판매)",
      "판매 전환하면 진행중(판매)")
s, _ = call("POST", "/api/sales/status", {"ids": [fl_s["id"]], "status": "확인"})
check(call("GET", f"/api/orders/{fl_o['id']}")[1]["status"] == "진행중(판매)",
      "판매 전표를 확인만 해서는 주문서가 완료되지 않음")
s, bl = call("GET", "/api/sales-batch?from=2032-08-01&to=2032-08-31")
check(s == 200 and any(r["id"] == fl_s["id"] for r in bl["rows"]),
      "판매일괄회계반영 목록: 아직 반영하지 않은 판매가 보임")
s, rf = call("POST", "/api/sales-reflect", {"ids": [fl_s["id"]]})
check(s == 200 and rf["reflected"] == 1, "판매일괄회계반영 실행")
check(call("GET", f"/api/orders/{fl_o['id']}")[1]["status"] == "완료",
      "판매일괄회계반영 하면 연결된 주문서는 완료")
s, bl = call("GET", "/api/sales-batch?from=2032-08-01&to=2032-08-31")
check(not any(r["id"] == fl_s["id"] for r in bl["rows"]), "반영한 판매는 일괄반영 목록에서 빠짐")
s, _ = call("DELETE", f"/api/sales/{fl_s['id']}")
check(s == 200 and call("GET", f"/api/orders/{fl_o['id']}")[1]["status"] == "진행중(발주)",
      "판매 전표를 지우면 구매가 남아 있으니 진행중(발주)")
s, _ = call("DELETE", f"/api/purchases/{fl_p['id']}")
check(call("GET", f"/api/orders/{fl_o['id']}")[1]["status"] == "미확인",
      "구매 전표까지 지우면 미확인으로 돌아감")
s, _ = call("POST", "/api/orders/status", {"ids": [fl_o["id"]], "status": "진행중(판매)"})
check(s == 200, "진행상태 직접 변경: 진행중(판매) 값 허용")
s, _ = call("POST", "/api/orders/status", {"ids": [fl_o["id"]], "status": "진행중"})
check(s == 400, "옛 진행중 값은 더 이상 받지 않음 (400)")


# 38. 거래처 코드 규칙: 사업자번호(본사) + -번호(현장), 묶음 키, 현장 번호 자동 부여, 묶음으로 판매 조회
s, gh = call("POST", "/api/partners", {"code": "999-99-99999", "name": "묶음본사"})
check(s == 201 and gh["group_key"] == "999-99-99999" and gh["biz_no"] == "999-99-99999",
      "본사 코드(사업자번호): 묶음 키·사업자등록번호 자동 채움")
s, g1 = call("POST", "/api/partners", {"biz_no": "999-99-99999", "name": "묶음현장A"})
check(s == 201 and g1["code"] == "999-99-99999-1" and g1["group_key"] == "999-99-99999",
      "코드 비우면 사업자번호 아래 다음 번호 -1 자동")
s, g2 = call("POST", "/api/partners", {"biz_no": "999-99-99999", "name": "묶음현장B"})
check(s == 201 and g2["code"] == "999-99-99999-2", "다음 현장은 -2")
s, _ = call("POST", "/api/partners", {"code": "999-99-99999-7", "name": "묶음현장7"})
s, g8 = call("POST", "/api/partners", {"biz_no": "999-99-99999", "name": "묶음현장8"})
check(s == 201 and g8["code"] == "999-99-99999-8", "직접 입력한 -7 이 있으면 자동 번호는 -8")
s, _ = call("POST", "/api/partners", {"name": "코드없음"})
check(s == 400, "코드도 사업자번호도 없으면 400")
s, _ = call("POST", "/api/partners", {"biz_no": "123", "name": "잘못된번호"})
check(s == 400, "사업자번호 형식이 아니면 자동 코드 불가 (400)")
s, nb = call("POST", "/api/partners", {"code": "NB-GROUP-1", "name": "비사업자고객"})
check(s == 201 and nb["group_key"] == "", "사업자번호 형식이 아닌 거래처는 묶음 없음")
s, up = call("PUT", f"/api/partners/{g1['id']}", {"code": g1["code"], "name": "묶음현장A(수정)", "biz_no": ""})
check(s == 200 and up["group_key"] == "999-99-99999" and up["biz_no"] == "999-99-99999",
      "수정 저장해도 묶음 키 유지, 빈 사업자번호는 다시 채움")
s, gs = call("POST", "/api/sales", {"date": "2032-09-01", "partner_id": g1["id"],
                                    "lines": [{"item_id": out_i["id"], "qty": 2, "unit_price": 500}]})
s, gl = call("GET", "/api/sales?from=2032-09-01&to=2032-09-30&group=999-99-99999")
check(s == 200 and any(r["id"] == gs["id"] for r in gl),
      "판매조회 묶음 필터: 본사 사업자번호로 현장 판매가 보임")
s, gl2 = call("GET", "/api/sales?from=2032-09-01&to=2032-09-30&group=888-88-88888")
check(s == 200 and not any(r["id"] == gs["id"] for r in gl2), "다른 묶음으로 거르면 안 보임")
s, gl3 = call("GET", "/api/sales?from=2032-09-01&to=2032-09-30&group=999-99")
check(any(r["id"] == gs["id"] for r in gl3), "사업자번호 일부만 적어도 묶음으로 보임")


# 39. 거래처 삭제: 기록이 없으면 지우고, 전표 등에 쓰인 거래처는 막음
s, dp1 = call("POST", "/api/partners", {"code": "DEL-1", "name": "삭제테스트1", "kind": "매출"})
s, _ = call("DELETE", f"/api/partners/{dp1['id']}")
check(s == 200 and not any(p["id"] == dp1["id"] for p in call("GET", "/api/partners")[1]),
      "기록이 없는 거래처는 삭제됨")
s, dp2 = call("POST", "/api/partners", {"code": "DEL-2", "name": "삭제테스트2", "kind": "매출"})
s, dsale = call("POST", "/api/sales", {"date": "2032-10-01", "partner_id": dp2["id"],
                                       "lines": [{"item_id": out_i["id"], "qty": 1, "unit_price": 100}]})
s, err = call("DELETE", f"/api/partners/{dp2['id']}")
check(s == 400 and "판매 1건" in err.get("error", ""), "판매가 남아 있으면 삭제 안 되고 이유 표시")
check(any(p["id"] == dp2["id"] for p in call("GET", "/api/partners")[1]), "막힌 거래처는 그대로 남아 있음")
s, _ = call("DELETE", "/api/partners/999999")
check(s == 404, "없는 거래처 삭제는 404")


# 40. 기초등록 삭제 (품목·계정·창고): 쓰이지 않으면 삭제, 쓰이면 막음, 자동 전표 계정은 막음
s, di = call("POST", "/api/items", {"code": "DEL-ITM-1", "name": "삭제품목", "unit": "EA"})
s, _ = call("DELETE", f"/api/items/{di['id']}")
check(s == 200, "쓰이지 않은 품목은 삭제됨")
s, err = call("DELETE", f"/api/items/{out_i['id']}")
check(s == 400 and "판매" in err.get("error", ""), "판매에 쓰인 품목은 삭제 안 되고 이유 표시")
s, dacc = call("POST", "/api/accounts", {"code": "9990", "name": "삭제계정", "category": "자산"})
s, _ = call("DELETE", f"/api/accounts/{dacc['id']}")
check(s == 200, "쓰이지 않은 계정은 삭제됨")
s, accs = call("GET", "/api/accounts")
auto_acc = next((a for a in accs if a["code"] == "1100"), None)
s, err = call("DELETE", f"/api/accounts/{auto_acc['id']}") if auto_acc else (0, {})
check(s == 400 and "자동 전표" in err.get("error", ""), "판매 자동 전표 계정(1100)은 삭제 안 됨")
s, dw = call("POST", "/api/warehouses", {"code": "WH-DEL", "name": "삭제창고"})
s, _ = call("DELETE", f"/api/warehouses/{dw['id']}")
check(s == 200, "쓰이지 않은 창고는 삭제됨")
s, _ = call("DELETE", "/api/employees/1")
check(s != 200, "삭제 버튼을 열지 않은 기초등록은 삭제 안 됨")


# 41. 주문서 첨부 사진: 저장과 함께 올림, 원본 보기, 형식·내용·크기·개수 검사, 수정 중 추가·삭제, 주문서 삭제 때 함께 삭제
import base64 as _b64
PNG_B64 = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII="
def _pic(name, raw_b64, mime="image/png"):
    return {"name": name, "mime": mime, "data": "data:" + mime + ";base64," + raw_b64}
att_base = {"date": "2032-11-01", "partner_id": st_p["id"], "memo": "사진테스트",
            "lines": [{"item_id": out_i["id"], "qty": 1, "unit_price": 1000}]}
s, po = call("POST", "/api/orders", {**att_base, "attachments": [_pic("발주서1.png", PNG_B64)]})
check(s == 201 and len(po["attachments"]) == 1 and po["attachments"][0]["name"] == "발주서1.png",
      "주문서 저장 때 사진 함께 저장")
att_id = po["attachments"][0]["id"]
with urllib.request.urlopen(BASE + f"/api/order-attachments/{att_id}") as r:
    got_bytes, got_type = r.read(), r.headers.get("Content-Type")
check(got_type == "image/png" and got_bytes == _b64.b64decode(PNG_B64), "사진 보기: 원본 바이트와 형식 그대로")

bad_cases = [
    ([_pic("x.html", _b64.b64encode(b"<html>").decode(), "text/html")], "사진이 아닌 형식은 400"),
    ([_pic("가짜.png", _b64.b64encode(b"hello world").decode())], "내용이 사진이 아니면 400"),
    ([_pic("깨짐.png", "!!not base64!!")], "잘못된 base64 는 400"),
    ([_pic(f"{i}.png", PNG_B64) for i in range(21)], "한 주문서에 21장은 400"),
]
for atts, label in bad_cases:
    s, _ = call("POST", "/api/orders", {**att_base, "date": "2032-11-02", "attachments": atts})
    check(s == 400, label)
s, lst = call("GET", "/api/orders?from=2032-11-02&to=2032-11-02")
check(s == 200 and len(lst) == 0, "사진 검사에 걸리면 주문서도 저장되지 않음")

s, upd = call("PUT", f"/api/orders/{po['id']}", {**att_base, "attachments": [_pic("발주서2.png", PNG_B64)]})
check(s == 200 and len(upd["attachments"]) == 2, "수정 때 사진을 추가하면 기존 사진과 함께 남음")
s, _ = call("DELETE", f"/api/order-attachments/{att_id}")
check(s == 200, "첨부 사진 삭제")
try:
    urllib.request.urlopen(BASE + f"/api/order-attachments/{att_id}")
    check(False, "삭제한 사진은 404")
except urllib.error.HTTPError as e:
    check(e.code == 404, "삭제한 사진은 404")
s, cur = call("GET", f"/api/orders/{po['id']}")
check(len(cur["attachments"]) == 1 and cur["attachments"][0]["name"] == "발주서2.png", "삭제 후 남은 사진만 목록에 보임")
s, _ = call("DELETE", f"/api/orders/{po['id']}")
con = sqlite3.connect(server.DB_PATH)
left = con.execute("SELECT COUNT(*) FROM order_attachments WHERE order_id=?", (po["id"],)).fetchone()[0]
con.close()
check(s == 200 and left == 0, "주문서를 지우면 첨부 사진도 함께 지워짐")


httpd.shutdown()
print()
if failures:
    print(f"실패 {len(failures)}건")
    sys.exit(1)
print("모든 테스트 통과")
