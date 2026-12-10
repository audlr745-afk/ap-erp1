#!/usr/bin/env python3
"""간단한 ERP 서버 (Python 표준 라이브러리만 사용: http.server + sqlite3).

실행:
    python3 server.py            # 빈 DB로 시작
    python3 server.py --seed     # 샘플 품목/거래처 함께 입력
접속:
    http://127.0.0.1:8000
"""
import base64
import io
import json
import math
import mimetypes
import os
import re
import sqlite3
import sys
import traceback
from contextlib import contextmanager
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import zipfile
from urllib.parse import parse_qs, urlparse
from xml.sax.saxutils import escape as xml_escape

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.environ.get("ERP_DB", os.path.join(BASE_DIR, "data", "erp.db"))
STATIC_DIR = os.path.join(BASE_DIR, "static")
HOST = os.environ.get("HOST", "127.0.0.1")
PORT = int(os.environ.get("PORT", "8000"))
VAT_RATE = 0.1  # 부가세율 (과세 품목에만 적용)

SCHEMA = """
CREATE TABLE IF NOT EXISTS items (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    code           TEXT NOT NULL UNIQUE,
    name           TEXT NOT NULL,
    spec           TEXT NOT NULL DEFAULT '',
    unit           TEXT NOT NULL DEFAULT 'EA',
    category       TEXT NOT NULL DEFAULT '',
    purchase_price REAL NOT NULL DEFAULT 0,
    sale_price     REAL NOT NULL DEFAULT 0,
    memo           TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS partners (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    code     TEXT NOT NULL UNIQUE,
    name     TEXT NOT NULL,
    kind     TEXT NOT NULL DEFAULT '매출',
    biz_no   TEXT NOT NULL DEFAULT '',
    ceo      TEXT NOT NULL DEFAULT '',
    phone    TEXT NOT NULL DEFAULT '',
    address  TEXT NOT NULL DEFAULT '',
    memo     TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS sales (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    doc_no     TEXT,
    date       TEXT NOT NULL,
    partner_id INTEGER NOT NULL REFERENCES partners(id),
    total      REAL NOT NULL DEFAULT 0,
    memo       TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS sale_lines (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    sale_id    INTEGER NOT NULL REFERENCES sales(id) ON DELETE CASCADE,
    item_id    INTEGER NOT NULL REFERENCES items(id),
    qty        REAL NOT NULL,
    unit_price REAL NOT NULL,
    amount     REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS purchases (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    doc_no     TEXT,
    date       TEXT NOT NULL,
    partner_id INTEGER NOT NULL REFERENCES partners(id),
    total      REAL NOT NULL DEFAULT 0,
    memo       TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS purchase_lines (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    purchase_id INTEGER NOT NULL REFERENCES purchases(id) ON DELETE CASCADE,
    item_id     INTEGER NOT NULL REFERENCES items(id),
    qty         REAL NOT NULL,
    unit_price  REAL NOT NULL,
    amount      REAL NOT NULL
);
-- 재고 이동 원장: 구매 입고는 +, 판매 출고는 -. 현재고 = SUM(qty)
CREATE TABLE IF NOT EXISTS stock_moves (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    item_id  INTEGER NOT NULL REFERENCES items(id),
    qty      REAL NOT NULL,
    ref_type TEXT NOT NULL,
    ref_id   INTEGER NOT NULL,
    date     TEXT NOT NULL
);
-- 계정과목 (차변/대변에 쓰는 계정 목록)
CREATE TABLE IF NOT EXISTS accounts (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    code     TEXT NOT NULL UNIQUE,
    name     TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT '자산',
    memo     TEXT NOT NULL DEFAULT ''
);
-- 회계 전표 헤더 (차변 합계 = 대변 합계)
CREATE TABLE IF NOT EXISTS vouchers (
    id     INTEGER PRIMARY KEY AUTOINCREMENT,
    doc_no TEXT,
    date   TEXT NOT NULL,
    total  REAL NOT NULL DEFAULT 0,
    memo   TEXT NOT NULL DEFAULT '',
    source_kind TEXT,      -- 'sale' | 'purchase' 이면 자동 생성 전표
    source_id   INTEGER,  -- 원본 판매/구매 전표 id
    source_no   TEXT      -- 원본 전표번호 (표시용)
);
CREATE TABLE IF NOT EXISTS voucher_lines (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    voucher_id INTEGER NOT NULL REFERENCES vouchers(id) ON DELETE CASCADE,
    account_id INTEGER NOT NULL REFERENCES accounts(id),
    partner_id INTEGER REFERENCES partners(id),
    debit      REAL NOT NULL DEFAULT 0,
    credit     REAL NOT NULL DEFAULT 0,
    memo       TEXT NOT NULL DEFAULT ''
);
"""

ITEM_SOURCES = ["자생산", "외주구매", "반제품"]  # 품목 구분: 외주구매품은 주문서→구매→판매, 나머지는 주문서→판매

MASTERS = {
    "items": {
        "table": "items",
        "fields": ["code", "name", "spec", "unit", "category", "tax_type", "purchase_price", "sale_price", "memo",
                   "source"],
        "numeric": ["purchase_price", "sale_price"],
        "required": {"code": "품목코드", "name": "품목명"},
        "search": ["code", "name"],
        "choices": {"tax_type": ["과세", "면세", "영세"], "source": ITEM_SOURCES},
    },
    "partners": {
        "table": "partners",
        "fields": ["code", "name", "kind", "biz_no", "ceo", "phone", "address", "memo",
                   "email", "mobile", "fax", "zip", "industry", "business_type", "contact",
                   "code_type", "tax_partner", "branch_no", "use_flag", "bank_account",
                   "first_date", "special_note", "building", "group_key"],
        "numeric": [],
        "required": {"name": "거래처명"},
        "prepare": lambda clean, rec_id: prepare_partner(clean, rec_id),  # 함수는 아래에 정의되어 지연 호출
        "search": ["code", "name", "biz_no", "group_key"],
        "choices": {"kind": ["매출", "매입", "매출매입"],
                    "code_type": ["사업자등록번호", "비사업자(내국인)", "비사업자(외국인)"],
                    "use_flag": ["YES", "NO"]},
    },
    "accounts": {
        "table": "accounts",
        "fields": ["code", "name", "category", "memo"],
        "numeric": [],
        "required": {"code": "계정코드", "name": "계정과목명"},
        "search": ["code", "name"],
        "choices": {"category": ["자산", "부채", "자본", "수익", "비용"]},
    },
}

# ---------- 재고 I 추가 메뉴: 기타입출고 / BOM / 생산 / 쇼핑몰 주문 ----------
CODE = "TEXT NOT NULL UNIQUE"
NOTE = "TEXT NOT NULL DEFAULT ''"
NUM = "REAL NOT NULL DEFAULT 0"
DATE = "TEXT NOT NULL"
ITEM_REF = "INTEGER NOT NULL REFERENCES items(id)"
EXTRA_DDL = []  # 추가 테이블 생성문 (init_db 에서 실행)


def _master(table, label, cols, **opts):
    """기록형 마스터를 등록합니다. 컬럼 목록으로 테이블을 만들고, 검증/목록 설정을 MASTERS 에 넣습니다."""
    spec = {
        "table": table, "label": label, "fields": [c for c, _ in cols],
        "numeric": [], "required": {"code": "코드"}, "search": ["code"],
        "choices": {}, "dates": [], "positive": {}, "list_sql": None, "validate": None,
    }
    extra = opts.pop("extra_ddl", "")
    spec.update(opts)
    body = ", ".join(f"{c} {d}" for c, d in cols)
    if extra:
        body += ", " + extra
    EXTRA_DDL.append(f"CREATE TABLE IF NOT EXISTS {table} (id INTEGER PRIMARY KEY AUTOINCREMENT, {body});")
    MASTERS[table] = spec


def check_bom(clean):
    if clean["item_id"] == clean["component_id"]:
        raise ApiError(400, "완제품과 투입재료가 같을 수 없습니다.")


# 기타입출고: 입고(+) / 출고(-) 로 재고에 반영됩니다.
_master(
    "adjustments", "기타입출고",
    [("code", CODE), ("date", DATE), ("item_id", ITEM_REF),
     ("direction", "TEXT NOT NULL DEFAULT '입고'"), ("qty", NUM), ("memo", NOTE)],
    numeric=["item_id", "qty"],
    required={"code": "번호", "item_id": "품목"},
    choices={"direction": ["입고", "출고"]},
    dates=["date"],
    positive={"qty": "수량"},
    list_sql="SELECT t.*, i.name AS item_name FROM adjustments t JOIN items i ON i.id = t.item_id",
)

# BOM: 완제품 1개를 만들 때 투입되는 재료와 수량
_master(
    "bom", "BOM 등록",
    [("code", CODE), ("item_id", ITEM_REF), ("component_id", ITEM_REF), ("qty_per", NUM), ("memo", NOTE)],
    numeric=["item_id", "component_id", "qty_per"],
    required={"code": "BOM 번호", "item_id": "완제품", "component_id": "투입재료"},
    positive={"qty_per": "투입수량"},
    validate=check_bom,
    list_sql=(
        "SELECT t.*, p.name AS item_name, c.name AS component_name FROM bom t "
        "JOIN items p ON p.id = t.item_id JOIN items c ON c.id = t.component_id"
    ),
    extra_ddl="UNIQUE (item_id, component_id)",
)

# 생산입력: 완제품을 수량만큼 입고하고, BOM 에 따라 재료를 출고합니다.
_master(
    "productions", "생산입력",
    [("code", CODE), ("date", DATE), ("item_id", ITEM_REF), ("qty", NUM), ("memo", NOTE)],
    numeric=["item_id", "qty"],
    required={"code": "생산번호", "item_id": "완제품"},
    dates=["date"],
    positive={"qty": "생산수량"},
    list_sql="SELECT t.*, i.name AS item_name FROM productions t JOIN items i ON i.id = t.item_id",
)

# 쇼핑몰 주문: 수기 등록 전용 (외부 쇼핑몰 연동은 없습니다. 재고에는 반영되지 않습니다.)
_master(
    "shop_orders", "쇼핑몰 주문",
    [("code", CODE), ("date", DATE), ("mall", NOTE), ("buyer", NOTE), ("item_name", NOTE),
     ("qty", NUM), ("amount", NUM), ("status", "TEXT NOT NULL DEFAULT '접수'"), ("memo", NOTE)],
    numeric=["qty", "amount"],
    required={"code": "주문번호"},
    choices={"status": ["접수", "배송", "완료"]},
    dates=["date"],
    search=["code", "buyer", "item_name"],
)


# ---------- 나머지 메뉴: 재고 II / 관리 / 그룹웨어 / Self-Customizing (기록형) ----------
PARTNER_REF = "INTEGER NOT NULL REFERENCES partners(id)"


def _floor10(x):
    """10원 미만 절사. 부동소수점 오차를 줄이려고 먼저 소수 넷째 자리에서 반올림합니다."""
    return float(math.floor(round(x, 4) / 10) * 10)


def derive_payroll(r):
    """월 급여 공제 (근사치): 국민연금 4.5%, 건강보험 3.545%, 장기요양 = 건강보험료 × 12.95%, 고용보험 0.9%.
    소득세와 지방소득세는 간이세액표가 없어 반영하지 않습니다."""
    base = r["base_pay"]
    pension = _floor10(base * 0.045)
    health = _floor10(base * 0.03545)
    care = _floor10(health * 0.1295)
    employment = _floor10(base * 0.009)
    deduction = pension + health + care + employment
    return {"pension": pension, "health": health, "care": care, "employment": employment,
            "deduction": deduction, "net_pay": base - deduction}


def derive_daily(r):
    """일용근로: 일당 15만원을 공제한 금액에 원천징수 2.7% (6% × 근로소득세액공제 45%), 지방소득세는 그 10%."""
    gross = r["days"] * r["daily_rate"]
    taxable = r["days"] * max(0.0, r["daily_rate"] - 150000)
    income_tax = _floor10(taxable * 0.027)
    local_tax = _floor10(income_tax * 0.1)
    return {"gross": gross, "income_tax": income_tax, "local_tax": local_tax,
            "net_pay": gross - income_tax - local_tax}


_ITEM_JOIN = "JOIN items i ON i.id = t.item_id"
_PARTNER_JOIN = "JOIN partners p ON p.id = t.partner_id"

# 재고 II
_master(
    "as_requests", "A/S 접수",
    [("code", CODE), ("date", DATE), ("partner_id", PARTNER_REF), ("item_id", ITEM_REF),
     ("symptom", NOTE), ("status", "TEXT NOT NULL DEFAULT '접수'"), ("memo", NOTE)],
    numeric=["partner_id", "item_id"],
    required={"code": "접수번호", "partner_id": "거래처", "item_id": "품목"},
    dates=["date"], choices={"status": ["접수", "처리중", "완료"]},
    list_sql=f"SELECT t.*, p.name AS partner_name, i.name AS item_name FROM as_requests t {_PARTNER_JOIN} {_ITEM_JOIN}",
)
_master(
    "serials", "시리얼/로트",
    [("code", CODE), ("item_id", ITEM_REF), ("lot_no", NOTE), ("status", "TEXT NOT NULL DEFAULT '재고'"), ("memo", NOTE)],
    numeric=["item_id"], required={"code": "시리얼번호", "item_id": "품목"},
    choices={"status": ["재고", "출고"]}, search=["code", "lot_no"],
    list_sql=f"SELECT t.*, i.name AS item_name FROM serials t {_ITEM_JOIN}",
)
_master(
    "inspections", "품질검사",
    [("code", CODE), ("date", DATE), ("item_id", ITEM_REF), ("lot_no", NOTE),
     ("result", "TEXT NOT NULL DEFAULT '합격'"), ("inspector", NOTE), ("memo", NOTE)],
    numeric=["item_id"], required={"code": "검사번호", "item_id": "품목"},
    dates=["date"], choices={"result": ["합격", "불합격"]}, search=["code", "lot_no"],
    list_sql=f"SELECT t.*, i.name AS item_name FROM inspections t {_ITEM_JOIN}",
)
_master(
    "plans", "생산/구매 계획",
    [("code", CODE), ("date", DATE), ("item_id", ITEM_REF), ("qty", NUM),
     ("plan_type", "TEXT NOT NULL DEFAULT '생산'"), ("status", "TEXT NOT NULL DEFAULT '계획'"), ("memo", NOTE)],
    numeric=["item_id", "qty"], required={"code": "계획번호", "item_id": "품목"},
    dates=["date"], positive={"qty": "계획수량"},
    choices={"plan_type": ["생산", "구매"], "status": ["계획", "완료"]},
    list_sql=f"SELECT t.*, i.name AS item_name FROM plans t {_ITEM_JOIN}",
)
# 수주(오더): 주문 접수 기록입니다. 출고 전표와 연결되지 않으므로 재고에는 반영되지 않습니다.
_master(
    "sales_orders", "수주(오더)",
    [("code", CODE), ("date", DATE), ("partner_id", PARTNER_REF), ("item_id", ITEM_REF),
     ("qty", NUM), ("amount", NUM), ("status", "TEXT NOT NULL DEFAULT '접수'"), ("memo", NOTE)],
    numeric=["partner_id", "item_id", "qty", "amount"],
    required={"code": "수주번호", "partner_id": "거래처", "item_id": "품목"},
    dates=["date"], positive={"qty": "수량"}, choices={"status": ["접수", "출고", "완료"]},
    list_sql=f"SELECT t.*, p.name AS partner_name, i.name AS item_name FROM sales_orders t {_PARTNER_JOIN} {_ITEM_JOIN}",
)
# 수출신고: 신고 기록입니다 (관세청 전자신고는 연동하지 않습니다).
_master(
    "export_declarations", "수출신고",
    [("code", CODE), ("date", DATE), ("partner_id", PARTNER_REF), ("currency", "TEXT NOT NULL DEFAULT 'USD'"),
     ("amount", NUM), ("status", "TEXT NOT NULL DEFAULT '신고'"), ("memo", NOTE)],
    numeric=["partner_id", "amount"], required={"code": "신고번호", "partner_id": "거래처"},
    dates=["date"], choices={"currency": ["USD", "EUR", "JPY", "KRW"], "status": ["신고", "수리", "선적"]},
    list_sql=f"SELECT t.*, p.name AS partner_name FROM export_declarations t {_PARTNER_JOIN}",
)
# WMS: 창고 기준정보입니다. 창고별 재고 관리는 아직 없습니다.
_master(
    "warehouses", "창고/로케이션",
    [("code", CODE), ("name", NOTE), ("zone", NOTE), ("memo", NOTE)],
    required={"code": "창고코드", "name": "창고명"},
)

# 관리: 급여 / 일용근로
_master(
    "employees", "직원/급여",
    [("code", CODE), ("name", NOTE), ("dept", NOTE), ("position", NOTE), ("base_pay", NUM),
     ("hire_date", NOTE), ("memo", NOTE)],
    numeric=["base_pay"], required={"code": "사번", "name": "이름"}, derive=derive_payroll,
)
_master(
    "daily_wages", "일용근로",
    [("code", CODE), ("date", DATE), ("name", NOTE), ("job", NOTE), ("days", NUM), ("daily_rate", NUM), ("memo", NOTE)],
    numeric=["days", "daily_rate"], required={"code": "번호", "name": "성명"},
    dates=["date"], positive={"days": "근무일수", "daily_rate": "일당"}, derive=derive_daily,
)

# 그룹웨어 (단일 사용자 기록. 여러 사람이 보는 결재·메일 발송은 없습니다)
_master(
    "notices", "공유정보",
    [("code", CODE), ("date", DATE), ("name", NOTE), ("writer", NOTE), ("body", NOTE), ("memo", NOTE)],
    required={"code": "번호", "name": "제목"}, dates=["date"],
)
_master(
    "approvals", "전자결재 문서",
    [("code", CODE), ("date", DATE), ("name", NOTE), ("drafter", NOTE),
     ("status", "TEXT NOT NULL DEFAULT '기안'"), ("memo", NOTE)],
    required={"code": "문서번호", "name": "제목"}, dates=["date"],
    choices={"status": ["기안", "결재중", "승인", "반려"]},
)
_master(
    "tasks", "업무",
    [("code", CODE), ("date", DATE), ("name", NOTE), ("owner", NOTE),
     ("status", "TEXT NOT NULL DEFAULT '진행'"), ("memo", NOTE)],
    required={"code": "업무번호", "name": "업무명"}, dates=["date"], choices={"status": ["진행", "완료"]},
)
_master(
    "customers", "고객",
    [("code", CODE), ("name", NOTE), ("contact", NOTE), ("phone", NOTE), ("email", NOTE), ("memo", NOTE)],
    required={"code": "고객코드", "name": "고객명"},
)
# 공용메일: 메일을 보내는 기능은 없고, 보낸 내용을 기록으로 남깁니다.
_master(
    "mail_log", "메일 기록",
    [("code", CODE), ("date", DATE), ("name", NOTE), ("recipient", NOTE), ("body", NOTE), ("memo", NOTE)],
    required={"code": "메일번호", "name": "제목"}, dates=["date"],
)

# Self-Customizing: 회사 정보 / 사용자 / 환경설정 (로그인은 없어 사용자는 기록만 합니다)
COMPANY_COLUMNS = [("fax", NOTE), ("stamp", NOTE)]  # 팩스, 도장 이미지 (data URL)


def check_company(clean):
    stamp = clean.get("stamp", "")
    if stamp and not stamp.startswith("data:image/"):
        raise ApiError(400, "도장은 이미지 파일(PNG, JPEG, GIF)이어야 합니다.")
    if len(stamp) > 700_000:  # 약 500KB 이미지
        raise ApiError(400, "도장 이미지는 500KB 이하만 올릴 수 있습니다.")


_master(
    "company", "회사정보",
    [("code", CODE), ("name", NOTE), ("biz_no", NOTE), ("ceo", NOTE), ("address", NOTE), ("phone", NOTE)]
    + COMPANY_COLUMNS + [("memo", NOTE)],
    required={"code": "회사코드", "name": "상호"}, validate=check_company,
)
_master(
    "users", "사용자",
    [("code", CODE), ("name", NOTE), ("dept", NOTE), ("role", "TEXT NOT NULL DEFAULT '사용자'"), ("memo", NOTE)],
    required={"code": "아이디", "name": "이름"}, choices={"role": ["관리자", "사용자"]},
)
_master(
    "settings", "환경설정",
    [("code", CODE), ("name", NOTE), ("value", NOTE), ("memo", NOTE)],
    required={"code": "키", "name": "항목"},
)

# 영업·구매 요청 기록 (재고·회계에는 반영하지 않습니다)
_master(
    "purchase_requests", "발주요청",
    [("code", CODE), ("date", DATE), ("item_id", ITEM_REF), ("qty", NUM),
     ("status", "TEXT NOT NULL DEFAULT '요청'"), ("memo", NOTE)],
    numeric=["item_id", "qty"], required={"code": "요청번호", "item_id": "품목"},
    dates=["date"], positive={"qty": "요청수량"}, choices={"status": ["요청", "승인", "발주완료"]},
    list_sql=f"SELECT t.*, i.name AS item_name FROM purchase_requests t {_ITEM_JOIN}",
)
_master(
    "price_requests", "단가요청",
    [("code", CODE), ("date", DATE), ("item_id", ITEM_REF), ("partner_id", PARTNER_REF),
     ("price", NUM), ("status", "TEXT NOT NULL DEFAULT '요청'"), ("memo", NOTE)],
    numeric=["item_id", "partner_id", "price"],
    required={"code": "요청번호", "item_id": "품목", "partner_id": "거래처"},
    dates=["date"], choices={"status": ["요청", "회신", "확정"]},
    list_sql=(f"SELECT t.*, i.name AS item_name, p.name AS partner_name FROM price_requests t "
              f"{_ITEM_JOIN} {_PARTNER_JOIN}"),
)


# 주문서 / 발주서: 품목 줄과 세액을 가지지만 재고와 회계 전표는 만들지 않는 문서입니다.
def _doc_ddl(table, lines, fk):
    return [
        f"CREATE TABLE IF NOT EXISTS {table} (id INTEGER PRIMARY KEY AUTOINCREMENT, doc_no TEXT, "
        "date TEXT NOT NULL, partner_id INTEGER NOT NULL REFERENCES partners(id), "
        "supply REAL NOT NULL DEFAULT 0, vat REAL NOT NULL DEFAULT 0, total REAL NOT NULL DEFAULT 0, "
        "memo TEXT NOT NULL DEFAULT '');",
        f"CREATE TABLE IF NOT EXISTS {lines} (id INTEGER PRIMARY KEY AUTOINCREMENT, "
        f"{fk} INTEGER NOT NULL REFERENCES {table}(id) ON DELETE CASCADE, "
        "item_id INTEGER NOT NULL REFERENCES items(id), qty REAL NOT NULL, unit_price REAL NOT NULL, "
        "amount REAL NOT NULL, vat REAL NOT NULL DEFAULT 0);",
    ]


EXTRA_DDL.extend(_doc_ddl("customer_orders", "customer_order_lines", "order_id"))
# 수금 (외상매출금 회수): 수금 저장 시 보통예금(차변) / 외상매출금(대변, 거래처) 전표를 만듭니다.
EXTRA_DDL.append(
    "CREATE TABLE IF NOT EXISTS receipts (id INTEGER PRIMARY KEY AUTOINCREMENT, doc_no TEXT, "
    "date TEXT NOT NULL, partner_id INTEGER NOT NULL REFERENCES partners(id), "
    "amount REAL NOT NULL DEFAULT 0, memo TEXT NOT NULL DEFAULT '');"
)
EXTRA_DDL.extend(_doc_ddl("purchase_orders", "purchase_order_lines", "purchase_order_id"))
# 주문서 첨부 사진 (업체 발주서 등): 주문서를 지우면 함께 지웁니다
EXTRA_DDL.append(
    "CREATE TABLE IF NOT EXISTS order_attachments (id INTEGER PRIMARY KEY AUTOINCREMENT, "
    "order_id INTEGER NOT NULL REFERENCES customer_orders(id) ON DELETE CASCADE, "
    "name TEXT NOT NULL DEFAULT '', mime TEXT NOT NULL, size INTEGER NOT NULL DEFAULT 0, "
    "data BLOB NOT NULL, created TEXT NOT NULL DEFAULT (datetime('now','localtime')));"
)


DOCUMENTS = {
    "sale": {"table": "sales", "lines": "sale_lines", "fk": "sale_id", "prefix": "SO", "sign": -1},
    "purchase": {"table": "purchases", "lines": "purchase_lines", "fk": "purchase_id", "prefix": "PO", "sign": 1},
    # sign 0: 재고에 반영하지 않는 문서 (주문·발주)
    "order": {"table": "customer_orders", "lines": "customer_order_lines", "fk": "order_id", "prefix": "OD", "sign": 0},
    "purchase_order": {"table": "purchase_orders", "lines": "purchase_order_lines",
                       "fk": "purchase_order_id", "prefix": "PS", "sign": 0},
}
DOC_ROUTES = {
    "sales": "sale", "purchases": "purchase",
    "orders": "order", "purchase-orders": "purchase_order",
}

SAMPLE_ITEMS = [
    ("P001", "볼펜(검정)", "0.5mm", "BOX", "문구", 3000, 4500),
    ("P002", "A4 용지", "80g 500매", "REAM", "문구", 4000, 5500),
    ("P003", "노트북 파우치", "13인치", "EA", "잡화", 8000, 12000),
]
SAMPLE_PARTNERS = [
    ("C001", "하나상사", "매출"),
    ("V001", "대한문구", "매입"),
    ("B001", "미래유통", "매출매입"),
]
# 기본 계정과목 (샘플). 화면의 계정과목 메뉴에서 수정/추가할 수 있습니다.
DEFAULT_ACCOUNTS = [
    ("1010", "현금", "자산"),
    ("1020", "보통예금", "자산"),
    ("1100", "외상매출금", "자산"),
    ("1200", "상품", "자산"),
    ("1300", "부가세대급금", "자산"),
    ("2100", "외상매입금", "부채"),
    ("2200", "부가세예수금", "부채"),
    ("3000", "자본금", "자본"),
    ("4000", "상품매출", "수익"),
    ("5000", "매출원가", "비용"),
    ("6100", "임차료", "비용"),
    ("6200", "복리후생비", "비용"),
    ("6300", "소모품비", "비용"),
    ("6400", "여비교통비", "비용"),
]


class ApiError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status
        self.message = message


@contextmanager
def db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    with db() as c:
        c.executescript(SCHEMA + "\n".join(EXTRA_DDL))
    migrate_vouchers()
    migrate_tax()
    migrate_order_link()
    migrate_item_source()
    migrate_company_columns()
    migrate_partner_columns()
    migrate_partner_group()
    seed_accounts()


# 거래처 상세 항목 (이카운트 거래처등록 화면 기준). 예전 DB에는 컬럼이 없으므로 추가합니다.
PARTNER_COLUMNS = [
    ("email", "TEXT NOT NULL DEFAULT ''"),
    ("mobile", "TEXT NOT NULL DEFAULT ''"),
    ("fax", "TEXT NOT NULL DEFAULT ''"),
    ("zip", "TEXT NOT NULL DEFAULT ''"),
    ("industry", "TEXT NOT NULL DEFAULT ''"),
    ("business_type", "TEXT NOT NULL DEFAULT ''"),
    ("contact", "TEXT NOT NULL DEFAULT ''"),
    ("code_type", "TEXT NOT NULL DEFAULT '사업자등록번호'"),
    ("tax_partner", "TEXT NOT NULL DEFAULT ''"),
    ("branch_no", "TEXT NOT NULL DEFAULT ''"),
    ("use_flag", "TEXT NOT NULL DEFAULT 'YES'"),
    ("bank_account", "TEXT NOT NULL DEFAULT ''"),
    ("first_date", "TEXT NOT NULL DEFAULT ''"),
    ("special_note", "TEXT NOT NULL DEFAULT ''"),
    ("building", "TEXT NOT NULL DEFAULT ''"),
    ("group_key", "TEXT NOT NULL DEFAULT ''"),  # 묶음 기준: 거래처코드 앞 10자리(사업자번호). 본사·현장이 같은 값
]


def migrate_company_columns():
    """회사정보 팩스·도장 컬럼 추가 (예전 DB에는 없습니다)."""
    with db() as c:
        cols = {r["name"] for r in c.execute("PRAGMA table_info(company)").fetchall()}
        for name, ddl in COMPANY_COLUMNS:
            if name not in cols:
                c.execute(f"ALTER TABLE company ADD COLUMN {name} {ddl}")


def migrate_partner_columns():
    with db() as c:
        cols = {r["name"] for r in c.execute("PRAGMA table_info(partners)").fetchall()}
        for name, ddl in PARTNER_COLUMNS:
            if name not in cols:
                c.execute(f"ALTER TABLE partners ADD COLUMN {name} {ddl}")


# 거래처코드 규칙: 사업자등록번호(000-00-00000) 가 본사 코드이고, 현장은 그 뒤에 -번호 를 붙입니다.
PARTNER_CODE_RE = re.compile(r"^(\d{3}-\d{2}-\d{5})(?:-(\d+))?$")


def partner_base(code):
    """거래처코드(또는 사업자등록번호)에서 묶음 기준인 사업자번호를 뽑습니다. 규칙에 맞지 않으면 None."""
    m = PARTNER_CODE_RE.match(str(code or "").strip())
    return m.group(1) if m else None


def next_partner_code(c, base):
    """사업자번호 아래의 다음 현장 코드를 만듭니다 (-1, -2, ... 중 가장 큰 번호 + 1)."""
    top = 0
    for r in c.execute("SELECT code FROM partners WHERE code LIKE ?", (base + "-%",)).fetchall():
        m = re.match(re.escape(base) + r"-(\d+)$", r["code"])
        if m:
            top = max(top, int(m.group(1)))
    return f"{base}-{top + 1}"


def prepare_partner(clean, rec_id=None):
    """거래처 저장 전 처리: 코드가 비었으면 사업자번호 아래 다음 현장 코드를 붙이고,
    묶음 키와 사업자등록번호(비었을 때)를 코드 기준으로 맞춥니다."""
    with db() as c:
        if not clean["code"]:
            base = partner_base(clean["biz_no"])
            if base is None:
                raise ApiError(400, "거래처코드 또는 사업자등록번호(000-00-00000)를 입력하세요.")
            clean["code"] = next_partner_code(c, base)
    base = partner_base(clean["code"])
    clean["group_key"] = base or ""
    if base and not clean["biz_no"]:
        clean["biz_no"] = base


# 삭제 가능한 기초등록 마스터 (그 밖의 화면은 삭제 버튼이 없습니다)
DELETABLE_MASTERS = {"items", "partners", "accounts", "warehouses"}
# 삭제를 막을 때 남아 있는 기록의 이름
MASTER_REF_LABELS = {
    "sales": "판매", "sale_lines": "판매", "purchases": "구매", "purchase_lines": "구매",
    "customer_orders": "주문서", "order_lines": "주문서", "receipts": "수금", "voucher_lines": "회계전표",
    "stock_moves": "재고 이동", "bom": "BOM", "productions": "생산", "adjustments": "기타이동",
}


def delete_master_record(name, rec_id):
    """기초등록 기록 삭제. 다른 기록(전표·재고 이동 등)이 가리키면 지우지 않고 어디에 남아 있는지 알려 줍니다."""
    table = MASTERS[name]["table"]
    with db() as c:
        row = c.execute(f"SELECT * FROM {table} WHERE id=?", (rec_id,)).fetchone()
        if row is None:
            raise ApiError(404, "대상을 찾을 수 없습니다.")
        if name == "accounts" and row["code"] in AUTO_ACCOUNT_CODES:
            raise ApiError(400, f"계정 {row['code']}은(는) 판매·구매 자동 전표에 쓰이므로 삭제할 수 없습니다.")
        used = []
        for t in [r["name"] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]:
            cols = [fk["from"] for fk in c.execute(f"PRAGMA foreign_key_list({t})").fetchall() if fk["table"] == table]
            if not cols or t == table:
                continue
            where = " OR ".join(f'"{col}"=?' for col in cols)
            n = c.execute(f"SELECT COUNT(*) FROM {t} WHERE {where}", [rec_id] * len(cols)).fetchone()[0]
            if n:
                used.append(f"{MASTER_REF_LABELS.get(t, t)} {n}건")
        if used:
            msg = f"이 기록이 쓰이고 있어 삭제할 수 없습니다 ({', '.join(used)})."
            if name == "partners":
                msg += " 거래처 정보에서 사용구분을 NO로 바꾸면 사용을 중단할 수 있습니다."
            raise ApiError(400, msg)
        c.execute(f"DELETE FROM {table} WHERE id=?", (rec_id,))
        code = row["code"] if "code" in row.keys() else ""
    return {"deleted": code}


def migrate_partner_group():
    """기존 거래처: 묶음 키를 코드에서 채우고, 사업자등록번호가 빈 현장에는 같은 사업자번호를 넣습니다 (이미 있는 값은 그대로 둡니다)."""
    with db() as c:
        for r in c.execute("SELECT id, code, biz_no FROM partners").fetchall():
            base = partner_base(r["code"])
            biz = r["biz_no"] or ""
            if base and not biz:
                biz = base
            c.execute("UPDATE partners SET group_key=?, biz_no=? WHERE id=?", (base or "", biz, r["id"]))


def sync_order_status(c, order_id):
    """주문서 진행상태를 연결된 전표에 맞춥니다: 연결된 판매가 판매일괄회계반영되면 완료, 판매만 연결되면 진행중(판매),
    구매만 연결되면 진행중(발주). 연결이 모두 사라지면 미확인으로 돌아갑니다 (확인은 사람이 정한 상태라 그대로 둡니다)."""
    row = c.execute(
        "SELECT o.sale_id, o.purchase_id, o.status, s.reflected AS sale_reflected "
        "FROM customer_orders o LEFT JOIN sales s ON s.id = o.sale_id WHERE o.id=?",
        (order_id,),
    ).fetchone()
    if row is None:
        return
    if row["sale_id"]:
        new = "완료" if row["sale_reflected"] else "진행중(판매)"
    elif row["purchase_id"]:
        new = "진행중(발주)"
    elif row["status"] in ORDER_IN_PROGRESS:
        new = "미확인"
    else:
        new = row["status"]
    c.execute("UPDATE customer_orders SET status=? WHERE id=?", (new, order_id))


def migrate_order_link():
    """주문서 추가 컬럼: 전환된 판매 번호, 진행상태, 납기일자, 담당자."""
    with db() as c:
        line_cols = {r["name"] for r in c.execute("PRAGMA table_info(customer_order_lines)").fetchall()}
        for name in ("note", "note2"):  # 줄별 비고, 비고1
            if name not in line_cols:
                c.execute(f"ALTER TABLE customer_order_lines ADD COLUMN {name} TEXT NOT NULL DEFAULT ''")
        cols = {r["name"] for r in c.execute("PRAGMA table_info(customer_orders)").fetchall()}
        for name, ddl in ORDER_COLUMNS:
            if name not in cols:
                c.execute(f"ALTER TABLE customer_orders ADD COLUMN {name} {ddl}")
        # 판매입력도 주문서와 같은 위쪽 항목 (납기일자·담당자·현장 정보)을 씁니다
        scols = {r["name"] for r in c.execute("PRAGMA table_info(sales)").fetchall()}
        for name, ddl in HEADER_COLUMNS + SALE_COLUMNS:
            if name not in scols:
                c.execute(f"ALTER TABLE sales ADD COLUMN {name} {ddl}")
        # 판매일괄회계반영 여부: 예전 판매는 이미 회계 전표가 있으니 반영된 것으로 봅니다
        if "reflected" not in {r["name"] for r in c.execute("PRAGMA table_info(sales)").fetchall()}:
            c.execute("ALTER TABLE sales ADD COLUMN reflected INTEGER NOT NULL DEFAULT 0")
            c.execute("UPDATE sales SET reflected = 1 WHERE id IN (SELECT source_id FROM vouchers WHERE source_kind='sale')")
        # 전표로 전환된 주문서는 연결된 전표 기준으로 맞춥니다, 연결이 없는 옛 '진행중'은 미확인으로
        for row in c.execute("SELECT id FROM customer_orders WHERE sale_id IS NOT NULL OR purchase_id IS NOT NULL").fetchall():
            sync_order_status(c, row["id"])
        c.execute("UPDATE customer_orders SET status='미확인' WHERE status='진행중'")


# 미확인 → 진행중(발주: 구매 전표로 전환) → 진행중(판매: 판매 전표로 전환) → 완료(연결된 판매가 확인되면)
ORDER_STATUSES = ["미확인", "확인", "진행중(발주)", "진행중(판매)", "완료"]
ORDER_IN_PROGRESS = ("진행중(발주)", "진행중(판매)", "완료")
ORDER_COLUMNS = [
    ("sale_id", "INTEGER REFERENCES sales(id)"),
    ("purchase_id", "INTEGER REFERENCES purchases(id)"),  # 외주구매 품목을 구매 전표로 전환한 번호
    ("status", "TEXT NOT NULL DEFAULT '미확인'"),
    ("due_date", "TEXT NOT NULL DEFAULT ''"),
    ("manager", "TEXT NOT NULL DEFAULT ''"),
    # 거래처를 고르면 거래처등록 값을 채우는 현장 정보 (수정 가능)
    ("site_name", "TEXT NOT NULL DEFAULT ''"),
    ("site_place", "TEXT NOT NULL DEFAULT ''"),
    ("site_manager", "TEXT NOT NULL DEFAULT ''"),
    ("site_phone", "TEXT NOT NULL DEFAULT ''"),
    ("printed", "INTEGER NOT NULL DEFAULT 0"),  # 인쇄를 눌렀는지 (목록에서 음영으로 표시)
]
HEADER_COLUMNS = [c for c in ORDER_COLUMNS if c[0] in {"due_date", "manager", "site_name", "site_place", "site_manager", "site_phone"}]
# 판매 전표: 진행상태(판매조회 탭), 인쇄 표시, 출하창고 (창고 기준정보)
SALE_STATUSES = ["미확인", "결재중", "확인"]  # 미확인 → 결재중(결재 올림) → 확인(결재 끝)
SALE_COLUMNS = [
    ("status", "TEXT NOT NULL DEFAULT '미확인'"),
    ("printed", "INTEGER NOT NULL DEFAULT 0"),
    ("warehouse_id", "INTEGER"),
]


def list_order_lines(qs):
    """주문서 줄 목록 (주문서입력의 '이전 주문서 불러오기' 창): 줄마다 한 행.
    기간(from, to)과 검색어(q: 거래처·전표번호·품목코드·품목명·규격)로 거르고, 최근 2000줄을 돌려줍니다.
    각 행에 주문서 머리 정보(거래처·담당자·현장 정보)를 함께 담아, 불러올 때 쓸 수 있게 합니다."""
    d_from, d_to = _period(qs)
    q = (qs.get("q") or [""])[0].strip()
    where = ["d.date BETWEEN ? AND ?"]
    args = [d_from, d_to]
    if q:
        like = f"%{q}%"
        where.append("(p.name LIKE ? OR d.doc_no LIKE ? OR i.code LIKE ? OR i.name LIKE ? OR i.spec LIKE ?)")
        args += [like] * 5
    sql = (
        "SELECT l.id, l.item_id, l.qty, l.unit_price, l.amount, l.vat, l.note, l.note2, "
        "d.id AS order_id, d.doc_no, d.date, d.partner_id, d.memo, d.manager, d.site_name, d.site_place, "
        "d.site_manager, d.site_phone, d.sale_id, p.name AS partner_name, "
        "i.code AS item_code, i.name AS item_name, i.spec AS item_spec, i.unit "
        "FROM customer_order_lines l JOIN customer_orders d ON d.id = l.order_id "
        "JOIN partners p ON p.id = d.partner_id JOIN items i ON i.id = l.item_id "
        f"WHERE {' AND '.join(where)} ORDER BY d.date DESC, d.id DESC, l.id LIMIT 2000"
    )
    with db() as c:
        return [dict(r) for r in c.execute(sql, args).fetchall()]


def list_orders(qs):
    """주문서 목록: 기간, 진행상태, 빠른검색(q)과 세부검색(거래처·품목·담당자·주문번호·인쇄 여부)으로 거르고 최근 500건을 돌려줍니다."""
    d_from, d_to = _period(qs)

    def text(name):
        return (qs.get(name) or [""])[0].strip()

    status = text("status")
    q = text("q")
    partner, item, manager, doc_no = text("partner"), text("item"), text("manager"), text("doc")
    printed = text("printed")
    where = ["d.date BETWEEN ? AND ?"]
    args = [d_from, d_to]
    if status:
        if status not in ORDER_STATUSES:
            raise ApiError(400, "진행상태 값이 올바르지 않습니다.")
        where.append("d.status = ?")
        args.append(status)
    if q:
        like = f"%{q}%"
        where.append(
            "(p.name LIKE ? OR d.doc_no LIKE ? OR EXISTS (SELECT 1 FROM customer_order_lines l "
            "JOIN items i ON i.id = l.item_id WHERE l.order_id = d.id AND i.name LIKE ?))"
        )
        args += [like, like, like]
    if partner:
        where.append("p.name LIKE ?")
        args.append(f"%{partner}%")
    if item:
        where.append(
            "EXISTS (SELECT 1 FROM customer_order_lines l JOIN items i ON i.id = l.item_id "
            "WHERE l.order_id = d.id AND i.name LIKE ?)"
        )
        args.append(f"%{item}%")
    if manager:
        where.append("d.manager LIKE ?")
        args.append(f"%{manager}%")
    if doc_no:
        where.append("d.doc_no LIKE ?")
        args.append(f"%{doc_no}%")
    if printed:
        if printed not in ("0", "1"):
            raise ApiError(400, "인쇄 여부 값이 올바르지 않습니다.")
        where.append("d.printed = ?")
        args.append(int(printed))
    sql = (
        "SELECT d.id, d.doc_no, d.date, d.due_date, d.manager, d.status, d.total, d.memo, d.sale_id, d.printed, "
        "p.name AS partner_name, s.doc_no AS sale_no, pu.doc_no AS purchase_no, "
        "(SELECT i.name FROM customer_order_lines l JOIN items i ON i.id = l.item_id "
        " WHERE l.order_id = d.id ORDER BY l.id LIMIT 1) AS first_item, "
        "(SELECT COUNT(*) FROM customer_order_lines l WHERE l.order_id = d.id) AS line_count "
        "FROM customer_orders d JOIN partners p ON p.id = d.partner_id "
        "LEFT JOIN sales s ON s.id = d.sale_id LEFT JOIN purchases pu ON pu.id = d.purchase_id "
        f"WHERE {' AND '.join(where)} ORDER BY d.date DESC, d.id DESC LIMIT 500"
    )
    with db() as c:
        return [dict(r) for r in c.execute(sql, args).fetchall()]


def set_order_status(data):
    """선택한 주문서들의 진행상태를 한 번에 바꿉니다."""
    status = str(data.get("status") or "").strip()
    if status not in ORDER_STATUSES:
        raise ApiError(400, "진행상태 값이 올바르지 않습니다.")
    ids = [i for i in (to_int(x) for x in (data.get("ids") or [])) if i]
    if not ids:
        raise ApiError(400, "주문서를 선택하세요.")
    with db() as c:
        updated = 0
        for order_id in ids:
            updated += c.execute("UPDATE customer_orders SET status=? WHERE id=?", (status, order_id)).rowcount
    return {"updated": updated}


def set_sale_status(data):
    """선택한 판매 전표들의 진행상태(미확인/확인)를 한 번에 바꿉니다."""
    status = str(data.get("status") or "").strip()
    if status not in SALE_STATUSES:
        raise ApiError(400, "진행상태 값이 올바르지 않습니다.")
    ids = [i for i in (to_int(x) for x in (data.get("ids") or [])) if i]
    if not ids:
        raise ApiError(400, "전표를 선택하세요.")
    with db() as c:
        updated = 0
        for sale_id in ids:
            updated += c.execute("UPDATE sales SET status=? WHERE id=?", (status, sale_id)).rowcount
            for row in c.execute("SELECT id FROM customer_orders WHERE sale_id=?", (sale_id,)).fetchall():
                sync_order_status(c, row["id"])
    return {"updated": updated}


def mark_sale_printed(sale_id):
    """판매 전표 인쇄 표시: 목록에서 그 줄을 음영으로 보여 줍니다. 전표 내용은 바꾸지 않습니다."""
    with db() as c:
        cur = c.execute("UPDATE sales SET printed=1 WHERE id=?", (sale_id,))
        if cur.rowcount == 0:
            raise ApiError(404, "전표를 찾을 수 없습니다.")
    return get_document("sale", sale_id)


def migrate_vouchers():
    """예전 버전으로 만든 DB에 자동 전표용 컬럼을 추가합니다."""
    with db() as c:
        cols = {r["name"] for r in c.execute("PRAGMA table_info(vouchers)").fetchall()}
        for name, ddl in (("source_kind", "TEXT"), ("source_id", "INTEGER"), ("source_no", "TEXT")):
            if name not in cols:
                c.execute(f"ALTER TABLE vouchers ADD COLUMN {name} {ddl}")


TAX_COLUMNS = [
    ("items", "tax_type", "TEXT NOT NULL DEFAULT '과세'"),
    ("sale_lines", "vat", "REAL NOT NULL DEFAULT 0"),
    ("purchase_lines", "vat", "REAL NOT NULL DEFAULT 0"),
    ("sales", "supply", "REAL NOT NULL DEFAULT 0"),
    ("sales", "vat", "REAL NOT NULL DEFAULT 0"),
    ("purchases", "supply", "REAL NOT NULL DEFAULT 0"),
    ("purchases", "vat", "REAL NOT NULL DEFAULT 0"),
]


def migrate_item_source():
    """품목 구분 컬럼을 추가합니다. 기존 품목은 자생산으로 봅니다."""
    with db() as c:
        cols = {r["name"] for r in c.execute("PRAGMA table_info(items)").fetchall()}
        if "source" not in cols:
            c.execute("ALTER TABLE items ADD COLUMN source TEXT NOT NULL DEFAULT '자생산'")


def migrate_tax():
    """부가세 기능용 컬럼을 추가합니다. 기존 전표는 공급가액 = 합계, 부가세 = 0 으로 봅니다."""
    with db() as c:
        for table, col, ddl in TAX_COLUMNS:
            cols = {r["name"] for r in c.execute(f"PRAGMA table_info({table})").fetchall()}
            if col in cols:
                continue
            c.execute(f"ALTER TABLE {table} ADD COLUMN {col} {ddl}")
            if col == "supply":
                c.execute(f"UPDATE {table} SET supply = total")


def seed_accounts():
    """계정과목이 하나도 없을 때만 기본 계정을 넣습니다."""
    with db() as c:
        if c.execute("SELECT COUNT(*) FROM accounts").fetchone()[0]:
            return
        c.executemany("INSERT INTO accounts (code, name, category) VALUES (?,?,?)", DEFAULT_ACCOUNTS)


def seed_sample():
    with db() as c:
        has_items = c.execute("SELECT COUNT(*) FROM items").fetchone()[0]
        has_partners = c.execute("SELECT COUNT(*) FROM partners").fetchone()[0]
        if has_items or has_partners:
            return
        c.executemany(
            "INSERT INTO items (code, name, spec, unit, category, purchase_price, sale_price) VALUES (?,?,?,?,?,?,?)",
            SAMPLE_ITEMS,
        )
        c.executemany("INSERT INTO partners (code, name, kind) VALUES (?,?,?)", SAMPLE_PARTNERS)


# ---------- 값 변환 / 검증 ----------
def to_num(v):
    if v is None or str(v).strip() == "":
        return 0.0
    try:
        return float(str(v).replace(",", "").strip())
    except ValueError:
        raise ApiError(400, f"숫자 형식이 올바르지 않습니다: {v}")


def to_int(v):
    if v is None or str(v).strip() == "":
        return 0
    try:
        return int(float(str(v)))
    except ValueError:
        raise ApiError(400, "숫자 형식이 올바르지 않습니다.")


def parse_date(v):
    if not v:
        return date.today().isoformat()
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(v)):
        raise ApiError(400, "날짜 형식은 YYYY-MM-DD 입니다.")
    return str(v)


# ---------- 기초등록 (품목 / 거래처) ----------
def list_master(name, q):
    spec = MASTERS[name]
    sql = spec.get("list_sql") or f"SELECT t.* FROM {spec['table']} t"
    args = []
    if q:
        sql += " WHERE " + " OR ".join(f"t.{f} LIKE ?" for f in spec["search"])
        args = [f"%{q}%"] * len(spec["search"])
    sql += " ORDER BY t.code"
    with db() as c:
        rows = [dict(r) for r in c.execute(sql, args).fetchall()]
    if spec.get("derive"):  # 계산 항목 (급여 공제 등). 저장하지 않고 목록에만 붙입니다.
        for r in rows:
            r.update(spec["derive"](r))
    return rows


def save_master(name, data, rec_id=None):
    spec = MASTERS[name]
    clean = {}
    for f in spec["fields"]:
        v = data.get(f)
        clean[f] = to_num(v) if f in spec["numeric"] else ("" if v is None else str(v).strip())
    if spec.get("prepare"):
        spec["prepare"](clean, rec_id)
    for f, label in spec["required"].items():
        if not clean[f]:
            raise ApiError(400, f"{label}은(는) 필수 항목입니다.")
    for f, allowed in spec.get("choices", {}).items():
        if not clean[f]:
            clean[f] = allowed[0]
        elif clean[f] not in allowed:
            raise ApiError(400, f"{f} 값이 올바르지 않습니다.")
    for f in spec.get("dates", []):
        clean[f] = parse_date(clean[f])
    for f, label in spec.get("positive", {}).items():
        if clean[f] <= 0:
            raise ApiError(400, f"{label}은(는) 0보다 커야 합니다.")
    if spec.get("validate"):
        spec["validate"](clean)

    fields = spec["fields"]
    vals = [clean[f] for f in fields]
    with db() as c:
        if rec_id is None:
            marks = ", ".join("?" for _ in fields)
            cur = c.execute(
                f"INSERT INTO {spec['table']} ({', '.join(fields)}) VALUES ({marks})", vals
            )
            rec_id = cur.lastrowid
        else:
            sets = ", ".join(f"{f}=?" for f in fields)
            cur = c.execute(f"UPDATE {spec['table']} SET {sets} WHERE id=?", vals + [rec_id])
            if cur.rowcount == 0:
                raise ApiError(404, "대상을 찾을 수 없습니다.")
        row = c.execute(f"SELECT * FROM {spec['table']} WHERE id=?", (rec_id,)).fetchone()
    return dict(row)


# ---------- 전표 (판매 / 구매) ----------
def parse_document(data):
    """전표 입력값을 검증하고 정규화합니다. DB에는 아직 쓰지 않습니다."""
    partner_id = to_int(data.get("partner_id"))
    if not partner_id:
        raise ApiError(400, "거래처를 선택하세요.")
    raw_lines = data.get("lines") or []
    if not raw_lines:
        raise ApiError(400, "품목을 한 줄 이상 입력하세요.")
    d = parse_date(data.get("date"))
    memo = str(data.get("memo") or "").strip()

    lines = []
    line_notes = []
    for ln in raw_lines:
        item_id = to_int(ln.get("item_id"))
        qty = to_num(ln.get("qty"))
        price = to_num(ln.get("unit_price"))
        if not item_id:
            raise ApiError(400, "품목을 선택하세요.")
        if qty <= 0:
            raise ApiError(400, "수량은 0보다 커야 합니다.")
        lines.append((item_id, qty, price, qty * price))
        line_notes.append((str(ln.get("note") or "").strip(), str(ln.get("note2") or "").strip()))
    total = sum(x[3] for x in lines)
    return {"partner_id": partner_id, "date": d, "memo": memo, "lines": lines, "total": total,
            "line_notes": line_notes}


def vat_for(amount, tax_type):
    """공급가액의 부가세. 과세만 부가세율을 적용하고 면세·영세는 0 입니다. 원 단위 반올림."""
    if tax_type != "과세":
        return 0.0
    return float(math.floor(amount * VAT_RATE + 0.5))


def write_document(c, kind, doc_id, p):
    """전표 헤더, 품목 줄, 재고 원장을 기록합니다. doc_id 가 None 이면 새 전표입니다.

    품목의 과세구분으로 줄마다 부가세를 계산하고, 전표는 공급가액 / 부가세 / 합계를 저장합니다.
    수정 시에는 기존 품목 줄과 재고 원장을 지운 뒤 새 값으로 다시 씁니다.
    호출한 쪽의 트랜잭션 안에서 실행해야 실패 시 함께 롤백됩니다.
    """
    doc = DOCUMENTS[kind]
    if not c.execute("SELECT 1 FROM partners WHERE id=?", (p["partner_id"],)).fetchone():
        raise ApiError(400, "거래처를 찾을 수 없습니다.")

    priced = []
    for item_id, qty, price, amount in p["lines"]:
        item = c.execute("SELECT tax_type FROM items WHERE id=?", (item_id,)).fetchone()
        if item is None:
            raise ApiError(400, "품목을 찾을 수 없습니다.")
        priced.append((item_id, qty, price, amount, vat_for(amount, item["tax_type"])))
    supply = round(sum(x[3] for x in priced), 2)
    vat = round(sum(x[4] for x in priced), 2)
    total = round(supply + vat, 2)

    if doc_id is None:
        cur = c.execute(
            f"INSERT INTO {doc['table']} (date, partner_id, supply, vat, total, memo) VALUES (?,?,?,?,?,?)",
            (p["date"], p["partner_id"], supply, vat, total, p["memo"]),
        )
        doc_id = cur.lastrowid
        doc_no = f"{doc['prefix']}-{p['date'].replace('-', '')}-{doc_id:05d}"
        c.execute(f"UPDATE {doc['table']} SET doc_no=? WHERE id=?", (doc_no, doc_id))
    else:
        cur = c.execute(
            f"UPDATE {doc['table']} SET date=?, partner_id=?, supply=?, vat=?, total=?, memo=? WHERE id=?",
            (p["date"], p["partner_id"], supply, vat, total, p["memo"], doc_id),
        )
        if cur.rowcount == 0:
            raise ApiError(404, "전표를 찾을 수 없습니다.")
        c.execute(f"DELETE FROM {doc['lines']} WHERE {doc['fk']}=?", (doc_id,))
        c.execute("DELETE FROM stock_moves WHERE ref_type=? AND ref_id=?", (kind, doc_id))

    notes = p.get("line_notes") or [("", "")] * len(priced)
    for idx, (item_id, qty, price, amount, line_vat) in enumerate(priced):
        cols = f"({doc['fk']}, item_id, qty, unit_price, amount, vat"
        vals = [doc_id, item_id, qty, price, amount, line_vat]
        if kind == "order":  # 주문서 줄의 비고 두 칸
            cols += ", note, note2"
            vals += list(notes[idx])
        c.execute(
            f"INSERT INTO {doc['lines']} {cols}) VALUES ({','.join('?' * len(vals))})",
            vals,
        )
        if doc["sign"]:  # 견적·주문·발주는 재고 원장에 기록하지 않습니다
            c.execute(
                "INSERT INTO stock_moves (item_id, qty, ref_type, ref_id, date) VALUES (?,?,?,?,?)",
                (item_id, doc["sign"] * qty, kind, doc_id, p["date"]),
            )
    return doc_id


def _save_order_fields(c, doc_id, data, table="customer_orders"):
    """주문서·판매 위쪽 항목: 납기일자(선택), 담당자(자유 입력), 현장 정보 4칸."""
    due = str(data.get("due_date") or "").strip()
    due = parse_date(due) if due else ""
    manager = str(data.get("manager") or "").strip()
    site = [str(data.get(k) or "").strip() for k in ("site_name", "site_place", "site_manager", "site_phone")]
    c.execute(
        f"UPDATE {table} SET due_date=?, manager=?, site_name=?, site_place=?, site_manager=?, site_phone=? "
        "WHERE id=?",
        (due, manager, *site, doc_id),
    )


def _save_sale_fields(c, doc_id, data):
    """판매 전표의 출하창고 저장. 비워 두면 지정하지 않은 것입니다."""
    raw = data.get("warehouse_id")
    wh = None if raw in (None, "") else to_int(raw)
    if wh is not None and c.execute("SELECT 1 FROM warehouses WHERE id=?", (wh,)).fetchone() is None:
        raise ApiError(400, "출하창고를 찾을 수 없습니다.")
    c.execute("UPDATE sales SET warehouse_id=? WHERE id=?", (wh, doc_id))


# ---------- 주문서 첨부 사진 ----------
ATTACH_MAX_BYTES = 10 * 1024 * 1024  # 한 장당 10MB
ATTACH_MAX_PER_ORDER = 20
# 허용 형식과 파일 머리(시그니처): 이름이나 type 만 믿지 않고 실제 내용을 확인합니다
ATTACH_SIGNATURES = {
    "image/png": lambda b: b.startswith(b"\x89PNG\r\n\x1a\n"),
    "image/jpeg": lambda b: b.startswith(b"\xff\xd8\xff"),
    "image/gif": lambda b: b.startswith((b"GIF87a", b"GIF89a")),
    "image/webp": lambda b: b[:4] == b"RIFF" and b[8:12] == b"WEBP",
}


def _decode_attachment(a):
    """요청의 첨부 한 장(data: 주소 또는 base64)을 (형식, 바이트)로 바꿉니다. 사진이 아니면 거절합니다."""
    raw = str(a.get("data") or "")
    mime = str(a.get("mime") or "").lower()
    if raw.startswith("data:"):
        head, _, raw = raw.partition(",")
        mime = head[5:].split(";")[0].lower() or mime
    if mime not in ATTACH_SIGNATURES:
        raise ApiError(400, "사진 파일(png, jpg, gif, webp)만 첨부할 수 있습니다.")
    try:
        blob = base64.b64decode(raw, validate=True)
    except (ValueError, TypeError):
        raise ApiError(400, "첨부 파일을 읽을 수 없습니다.")
    if not blob:
        raise ApiError(400, "빈 파일은 첨부할 수 없습니다.")
    if len(blob) > ATTACH_MAX_BYTES:
        raise ApiError(400, "사진 한 장은 10MB 이하여야 합니다.")
    if not ATTACH_SIGNATURES[mime](blob):
        raise ApiError(400, "사진 파일 내용이 형식과 맞지 않습니다.")
    return mime, blob


def _save_order_attachments(c, order_id, data):
    items = data.get("attachments") or []
    if not isinstance(items, list):
        raise ApiError(400, "첨부 형식이 올바르지 않습니다.")
    if not items:
        return
    count = c.execute("SELECT COUNT(*) FROM order_attachments WHERE order_id=?", (order_id,)).fetchone()[0]
    if count + len(items) > ATTACH_MAX_PER_ORDER:
        raise ApiError(400, f"주문서 한 건에는 사진을 {ATTACH_MAX_PER_ORDER}장까지 붙일 수 있습니다.")
    for a in items:
        if not isinstance(a, dict):
            raise ApiError(400, "첨부 형식이 올바르지 않습니다.")
        mime, blob = _decode_attachment(a)
        c.execute(
            "INSERT INTO order_attachments (order_id, name, mime, size, data) VALUES (?, ?, ?, ?, ?)",
            (order_id, str(a.get("name") or "")[:200], mime, len(blob), sqlite3.Binary(blob)),
        )


def order_attachment_blob(att_id):
    with db() as c:
        row = c.execute("SELECT mime, data, name FROM order_attachments WHERE id=?", (att_id,)).fetchone()
    if row is None:
        raise ApiError(404, "첨부 사진을 찾을 수 없습니다.")
    return row["mime"], bytes(row["data"]), row["name"]


def delete_order_attachment(att_id):
    with db() as c:
        cur = c.execute("DELETE FROM order_attachments WHERE id=?", (att_id,))
        if cur.rowcount == 0:
            raise ApiError(404, "첨부 사진을 찾을 수 없습니다.")
    return {"deleted": att_id}


def create_document(kind, data):
    p = parse_document(data)
    # 판매입력에서 주문서를 불러와 저장하면 그 주문서를 전환된 것으로 기록합니다.
    # 이미 전환된 주문서이거나 거래처가 다르면 저장하지 않습니다 (같은 주문서를 두 번 팔지 못하게).
    source_ids = []
    if kind == "sale":
        source_ids = sorted({to_int(x) for x in (data.get("source_order_ids") or []) if to_int(x)})
    with db() as c:
        for oid in source_ids:
            row = c.execute("SELECT partner_id, sale_id FROM customer_orders WHERE id=?", (oid,)).fetchone()
            if row is None:
                raise ApiError(404, "주문서를 찾을 수 없습니다.")
            if row["sale_id"]:
                raise ApiError(400, "이미 판매 전표로 전환된 주문서입니다.")
            if row["partner_id"] != p["partner_id"]:
                raise ApiError(400, "주문서의 거래처와 판매 전표의 거래처가 다릅니다.")
        doc_id = write_document(c, kind, None, p)
        for oid in source_ids:
            c.execute("UPDATE customer_orders SET sale_id=? WHERE id=?", (doc_id, oid))
            sync_order_status(c, oid)
        if kind in ("order", "sale"):
            _save_order_fields(c, doc_id, data, DOCUMENTS[kind]["table"])
        if kind == "order":
            _save_order_attachments(c, doc_id, data)
        if kind == "sale":
            _save_sale_fields(c, doc_id, data)
        sync_auto_voucher(c, kind, doc_id)
    return get_document(kind, doc_id)


def update_document(kind, doc_id, data):
    p = parse_document(data)
    with db() as c:
        write_document(c, kind, doc_id, p)
        if kind in ("order", "sale"):
            _save_order_fields(c, doc_id, data, DOCUMENTS[kind]["table"])
        if kind == "order":
            _save_order_attachments(c, doc_id, data)
        if kind == "sale":
            _save_sale_fields(c, doc_id, data)
        sync_auto_voucher(c, kind, doc_id)
    return get_document(kind, doc_id)


def mark_order_printed(order_id):
    """주문서 인쇄 표시: 목록에서 그 줄을 음영으로 보여 줍니다. 주문서 내용은 바꾸지 않습니다."""
    with db() as c:
        cur = c.execute("UPDATE customer_orders SET printed=1 WHERE id=?", (order_id,))
        if cur.rowcount == 0:
            raise ApiError(404, "주문서를 찾을 수 없습니다.")
    return get_document("order", order_id)


def convert_order(order_id, data):
    """주문서를 판매 전표로 바꿉니다. 거래처·품목 줄·단가를 옮기고, 재고와 회계 전표를 함께 만듭니다.

    날짜는 요청에 없으면 주문서 날짜를 씁니다. 주문서에는 전환된 판매 전표 번호(sale_id)를 기록해
    같은 주문서를 두 번 전환하지 못하게 합니다. 하나의 트랜잭션으로 처리합니다.
    """
    with db() as c:
        order = c.execute("SELECT * FROM customer_orders WHERE id=?", (order_id,)).fetchone()
        if order is None:
            raise ApiError(404, "주문서를 찾을 수 없습니다.")
        if order["sale_id"]:
            raise ApiError(400, "이미 판매 전표로 전환된 주문서입니다.")
        # 외주구매 품목은 재고에서 먼저 출고합니다. 재고가 모자라면 구매 전환으로 부족분을 사야 합니다.
        for item_id, (name, qty) in outsourced_need(c, order_id).items():
            stock = on_hand(c, item_id)
            if stock < qty:
                raise ApiError(
                    400,
                    f"재고가 부족합니다: {name} 필요 {qty:g}, 현재고 {stock:g}. 구매 전환으로 부족분을 먼저 구매하세요.",
                )
        rows = c.execute(
            "SELECT item_id, qty, unit_price FROM customer_order_lines WHERE order_id=? ORDER BY id",
            (order_id,),
        ).fetchall()
        memo = f"주문서 {order['doc_no']} 에서 전환" + (f" · {order['memo']}" if order["memo"] else "")
        p = parse_document({
            "date": data.get("date") or order["date"],
            "partner_id": order["partner_id"],
            "memo": memo,
            "lines": [{"item_id": r["item_id"], "qty": r["qty"], "unit_price": r["unit_price"]} for r in rows],
        })
        sale_id = write_document(c, "sale", None, p)
        # 주문서의 위쪽 항목(담당자·현장 정보 등)도 판매 전표로 옮깁니다
        c.execute(
            "UPDATE sales SET due_date=?, manager=?, site_name=?, site_place=?, site_manager=?, site_phone=? WHERE id=?",
            (order["due_date"], order["manager"], order["site_name"], order["site_place"],
             order["site_manager"], order["site_phone"], sale_id),
        )
        sync_auto_voucher(c, "sale", sale_id)
        c.execute("UPDATE customer_orders SET sale_id=? WHERE id=?", (sale_id, order_id))
        sync_order_status(c, order_id)
    return get_document("sale", sale_id)


def convert_order_purchase(order_id, data):
    """주문서의 외주구매 품목을 구매 전표로 바꿉니다. 공급처는 요청에서 고르고, 단가는 품목의 구매단가를 씁니다.

    주문서에는 구매 전표 번호(purchase_id)를 기록해 두 번 전환하지 못하게 합니다. 자생산 품목은 구매 전표를 만들지 않습니다.
    """
    partner_id = to_int(data.get("partner_id"))
    if not partner_id:
        raise ApiError(400, "구매 전표의 공급처를 선택하세요.")
    with db() as c:
        order = c.execute("SELECT * FROM customer_orders WHERE id=?", (order_id,)).fetchone()
        if order is None:
            raise ApiError(404, "주문서를 찾을 수 없습니다.")
        if order["purchase_id"]:
            raise ApiError(400, "이미 구매 전표로 전환된 주문서입니다.")
        need = outsourced_need(c, order_id)
        if not need:
            raise ApiError(400, "외주구매 품목이 없습니다. 구매 전환할 줄이 없습니다.")
        # 재고가 있으면 그만큼 빼고, 모자라는 수량만 구매합니다
        short = []
        for item_id, (name, qty) in need.items():
            lack = qty - on_hand(c, item_id)
            if lack > 0:
                price = c.execute("SELECT purchase_price FROM items WHERE id=?", (item_id,)).fetchone()[0]
                short.append({"item_id": item_id, "qty": lack, "unit_price": price})
        if not short:
            raise ApiError(400, "외주구매 품목은 재고가 충분해서 구매할 수량이 없습니다. 바로 판매로 전환하세요.")
        memo = f"주문서 {order['doc_no']} 에서 전환 (외주구매 부족분)" + (f" · {order['memo']}" if order["memo"] else "")
        p = parse_document({
            "date": data.get("date") or order["date"],
            "partner_id": partner_id,
            "memo": memo,
            "lines": short,
        })
        purchase_id = write_document(c, "purchase", None, p)
        sync_auto_voucher(c, "purchase", purchase_id)
        c.execute("UPDATE customer_orders SET purchase_id=? WHERE id=?", (purchase_id, order_id))
        sync_order_status(c, order_id)
    return get_document("purchase", purchase_id)


def delete_document(kind, doc_id):
    doc = DOCUMENTS[kind]
    with db() as c:
        if not c.execute(f"SELECT 1 FROM {doc['table']} WHERE id=?", (doc_id,)).fetchone():
            raise ApiError(404, "전표를 찾을 수 없습니다.")
        link_col = {"sale": "sale_id", "purchase": "purchase_id"}.get(kind)
        linked_orders = []
        if link_col:  # 전환된 전표가 사라지면 주문서는 다시 전환할 수 있는 상태가 됩니다
            linked_orders = [r["id"] for r in c.execute(f"SELECT id FROM customer_orders WHERE {link_col}=?", (doc_id,)).fetchall()]
            c.execute(f"UPDATE customer_orders SET {link_col}=NULL WHERE {link_col}=?", (doc_id,))
            for oid in linked_orders:
                sync_order_status(c, oid)
        c.execute("DELETE FROM stock_moves WHERE ref_type=? AND ref_id=?", (kind, doc_id))
        c.execute(f"DELETE FROM {doc['lines']} WHERE {doc['fk']}=?", (doc_id,))
        c.execute(f"DELETE FROM {doc['table']} WHERE id=?", (doc_id,))
        delete_auto_voucher(c, kind, doc_id)
    return {"deleted": doc_id}


# ---------- 회계 전표 (차변 / 대변) ----------
def parse_voucher(data):
    d = parse_date(data.get("date"))
    memo = str(data.get("memo") or "").strip()
    raw_lines = data.get("lines") or []
    if len(raw_lines) < 2:
        raise ApiError(400, "전표는 최소 2줄(차변과 대변)이 필요합니다.")

    lines = []
    for ln in raw_lines:
        account_id = to_int(ln.get("account_id"))
        partner_id = to_int(ln.get("partner_id")) or None
        debit = round(to_num(ln.get("debit")), 2)
        credit = round(to_num(ln.get("credit")), 2)
        if not account_id:
            raise ApiError(400, "계정과목을 선택하세요.")
        if debit < 0 or credit < 0:
            raise ApiError(400, "금액은 음수일 수 없습니다.")
        if (debit == 0) == (credit == 0):
            raise ApiError(400, "한 줄에는 차변 또는 대변 중 한쪽에만 금액을 입력하세요.")
        lines.append((account_id, partner_id, debit, credit, str(ln.get("memo") or "").strip()))

    total_debit = round(sum(x[2] for x in lines), 2)
    total_credit = round(sum(x[3] for x in lines), 2)
    if total_debit != total_credit:
        raise ApiError(
            400, f"차변 합계({total_debit:,.0f})와 대변 합계({total_credit:,.0f})가 맞지 않습니다."
        )
    return {"date": d, "memo": memo, "lines": lines, "total": total_debit}


def write_voucher(c, vid, p):
    """전표 헤더와 줄을 기록합니다. vid 가 None 이면 새 전표입니다."""
    if vid is None:
        cur = c.execute(
            "INSERT INTO vouchers (date, total, memo) VALUES (?,?,?)", (p["date"], p["total"], p["memo"])
        )
        vid = cur.lastrowid
        doc_no = f"AV-{p['date'].replace('-', '')}-{vid:05d}"
        c.execute("UPDATE vouchers SET doc_no=? WHERE id=?", (doc_no, vid))
    else:
        cur = c.execute(
            "UPDATE vouchers SET date=?, total=?, memo=? WHERE id=?", (p["date"], p["total"], p["memo"], vid)
        )
        if cur.rowcount == 0:
            raise ApiError(404, "전표를 찾을 수 없습니다.")
        c.execute("DELETE FROM voucher_lines WHERE voucher_id=?", (vid,))

    for account_id, partner_id, debit, credit, memo in p["lines"]:
        if not c.execute("SELECT 1 FROM accounts WHERE id=?", (account_id,)).fetchone():
            raise ApiError(400, "계정과목을 찾을 수 없습니다.")
        if partner_id and not c.execute("SELECT 1 FROM partners WHERE id=?", (partner_id,)).fetchone():
            raise ApiError(400, "거래처를 찾을 수 없습니다.")
        c.execute(
            "INSERT INTO voucher_lines (voucher_id, account_id, partner_id, debit, credit, memo) VALUES (?,?,?,?,?,?)",
            (vid, account_id, partner_id, debit, credit, memo),
        )
    return vid


def create_voucher(data):
    p = parse_voucher(data)
    with db() as c:
        vid = write_voucher(c, None, p)
    return get_voucher(vid)


def update_voucher(vid, data):
    p = parse_voucher(data)
    with db() as c:
        assert_manual_voucher(c, vid)
        write_voucher(c, vid, p)
    return get_voucher(vid)


def delete_voucher(vid):
    with db() as c:
        assert_manual_voucher(c, vid)
        if not c.execute("SELECT 1 FROM vouchers WHERE id=?", (vid,)).fetchone():
            raise ApiError(404, "전표를 찾을 수 없습니다.")
        c.execute("DELETE FROM voucher_lines WHERE voucher_id=?", (vid,))
        c.execute("DELETE FROM vouchers WHERE id=?", (vid,))
    return {"deleted": vid}


def get_voucher(vid):
    with db() as c:
        head = c.execute("SELECT * FROM vouchers WHERE id=?", (vid,)).fetchone()
        if head is None:
            raise ApiError(404, "전표를 찾을 수 없습니다.")
        lines = c.execute(
            "SELECT l.id, l.account_id, l.partner_id, l.debit, l.credit, l.memo, "
            "a.code AS account_code, a.name AS account_name, COALESCE(p.name, '') AS partner_name "
            "FROM voucher_lines l "
            "JOIN accounts a ON a.id = l.account_id "
            "LEFT JOIN partners p ON p.id = l.partner_id "
            "WHERE l.voucher_id = ? ORDER BY l.id",
            (vid,),
        ).fetchall()
    return {**dict(head), "lines": [dict(r) for r in lines]}


def list_vouchers():
    with db() as c:
        rows = c.execute(
            "SELECT id, doc_no, date, total, memo, source_kind, source_no FROM vouchers "
            "ORDER BY date DESC, id DESC LIMIT 200"
        ).fetchall()
    return [dict(r) for r in rows]


def get_document(kind, doc_id):
    doc = DOCUMENTS[kind]
    # 주문서는 전환된 판매 전표 번호를 함께 보여 줍니다
    sale_no = (
        ", (SELECT doc_no FROM sales WHERE id = d.sale_id) AS sale_no"
        ", (SELECT doc_no FROM purchases WHERE id = d.purchase_id) AS purchase_no"
        if kind == "order" else ""
    )
    with db() as c:
        head = c.execute(
            f"SELECT d.*, p.name AS partner_name, p.phone AS partner_phone, p.fax AS partner_fax, "
            f"p.biz_no AS partner_biz_no, p.ceo AS partner_ceo, p.address AS partner_address{sale_no} "
            f"FROM {doc['table']} d "
            "JOIN partners p ON p.id = d.partner_id WHERE d.id = ?",
            (doc_id,),
        ).fetchone()
        if head is None:
            raise ApiError(404, "전표를 찾을 수 없습니다.")
        lines = c.execute(
            f"SELECT l.id, l.item_id, l.qty, l.unit_price, l.amount, l.vat, "
            f"i.code AS item_code, i.name AS item_name, i.spec AS item_spec, i.unit, i.tax_type, i.source AS item_source"
            + (", l.note, l.note2" if kind == "order" else "") +
            f" FROM {doc['lines']} l JOIN items i ON i.id = l.item_id "
            f"WHERE l.{doc['fk']} = ? ORDER BY l.id",
            (doc_id,),
        ).fetchall()
        rows = [dict(r) for r in lines]
        if kind == "order":  # 주문서 줄마다 현재고를 함께 보여 줍니다 (외주구매 재고 확인용)
            for r in rows:
                r["on_hand"] = on_hand(c, r["item_id"])
    with db() as c:
        atts = [dict(r) for r in c.execute(
            "SELECT id, name, mime, size FROM order_attachments WHERE order_id=? ORDER BY id", (doc_id,)
        ).fetchall()] if kind == "order" else []
    return {**dict(head), "lines": rows, "attachments": atts}


def list_documents(kind, qs=None):
    """전표 목록. 기간(from, to)과 검색어(q: 거래처·전표번호·품목명)로 거를 수 있습니다. 없으면 최근 500건."""
    doc = DOCUMENTS[kind]
    qs = qs or {}
    lines, fk = doc["lines"], doc["fk"]
    where, args = [], []
    if any(k in qs for k in ("from", "to", "q", "partner", "item", "doc", "status", "group")):
        d_from, d_to = _period(qs)
        where.append("d.date BETWEEN ? AND ?")
        args += [d_from, d_to]
        q = (qs.get("q") or [""])[0].strip()
        if q:
            like = f"%{q}%"
            where.append(
                f"(p.name LIKE ? OR d.doc_no LIKE ? OR EXISTS (SELECT 1 FROM {lines} l "
                f"JOIN items i ON i.id = l.item_id WHERE l.{fk} = d.id AND i.name LIKE ?))"
            )
            args += [like, like, like]
        # 조회 창의 세부 조건 (모두 만족해야 함)
        partner = (qs.get("partner") or [""])[0].strip()
        if partner:
            where.append("p.name LIKE ?")
            args.append(f"%{partner}%")
        # 거래처 묶음: 사업자번호(본사와 그 현장들). 일부만 적어도 됩니다
        group = (qs.get("group") or [""])[0].strip()
        if group:
            where.append("p.group_key LIKE ?")
            args.append(f"%{group}%")
        item = (qs.get("item") or [""])[0].strip()
        if item:
            where.append(f"EXISTS (SELECT 1 FROM {lines} l JOIN items i ON i.id = l.item_id "
                         f"WHERE l.{fk} = d.id AND i.name LIKE ?)")
            args.append(f"%{item}%")
        doc_no = (qs.get("doc") or [""])[0].strip()
        if doc_no:
            where.append("d.doc_no LIKE ?")
            args.append(f"%{doc_no}%")
        status = (qs.get("status") or [""])[0].strip()
        if kind == "sale" and status:
            if status not in SALE_STATUSES:
                raise ApiError(400, "진행상태 값이 올바르지 않습니다.")
            where.append("d.status = ?")
            args.append(status)
    sql = (
        "SELECT d.id, d.doc_no, d.date, d.supply, d.total, d.memo, p.name AS partner_name, "
        f"(SELECT i.name FROM {lines} l JOIN items i ON i.id = l.item_id "
        f" WHERE l.{fk} = d.id ORDER BY l.id LIMIT 1) AS first_item, "
        f"(SELECT COUNT(*) FROM {lines} l WHERE l.{fk} = d.id) AS line_count, "
        # 거래유형: 품목의 과세구분(과세·면세·영세) 목록 / 회계 전표가 만들어졌는지 (kind 는 DOCUMENTS 의 고정 키)
        f"(SELECT GROUP_CONCAT(DISTINCT i.tax_type) FROM {lines} l JOIN items i ON i.id = l.item_id "
        f" WHERE l.{fk} = d.id) AS tax_types, "
        f"(SELECT COUNT(*) FROM vouchers v WHERE v.source_kind = '{kind}' AND v.source_id = d.id) AS voucher_count"
        + (", d.status, d.printed, d.warehouse_id, (SELECT w.name FROM warehouses w WHERE w.id = d.warehouse_id) AS warehouse_name"
           if kind == "sale" else "")
        + " "
        f"FROM {doc['table']} d JOIN partners p ON p.id = d.partner_id "
    )
    if where:
        sql += "WHERE " + " AND ".join(where) + " "
    sql += "ORDER BY d.date DESC, d.id DESC LIMIT 500"
    with db() as c:
        rows = c.execute(sql, args).fetchall()
    return [dict(r) for r in rows]


# ---------- 판매 / 구매 -> 회계 전표 자동 생성 ----------
# 자동 전표 계정 짝 (계정코드 기준). 계정과목 메뉴에서 해당 코드가 있어야 합니다.
AUTO_ACCOUNTS = {
    # 판매: 외상매출금(차변, 합계, 거래처) / 상품매출(대변, 공급가액) / 부가세예수금(대변, 부가세)
    "sale": {"main_code": "1100", "main_side": "debit", "supply_code": "4000", "vat_code": "2200",
             "label": "판매"},
    # 구매: 상품(차변, 공급가액) / 부가세대급금(차변, 부가세) / 외상매입금(대변, 합계, 거래처)
    "purchase": {"main_code": "2100", "main_side": "credit", "supply_code": "1200", "vat_code": "1300",
                 "label": "구매"},
}
AUTO_ACCOUNT_CODES = {v[k] for v in AUTO_ACCOUNTS.values() for k in ("main_code", "supply_code", "vat_code")}


def account_id_by_code(c, code):
    row = c.execute("SELECT id FROM accounts WHERE code=?", (code,)).fetchone()
    if row is None:
        raise ApiError(400, f"자동 전표에 쓸 계정({code})이 없습니다. 계정과목을 확인하세요.")
    return row["id"]


def _remove_voucher_rows(c, vid):
    c.execute("DELETE FROM voucher_lines WHERE voucher_id=?", (vid,))
    c.execute("DELETE FROM vouchers WHERE id=?", (vid,))


def assert_manual_voucher(c, vid):
    row = c.execute("SELECT source_kind FROM vouchers WHERE id=?", (vid,)).fetchone()
    if row is not None and row["source_kind"]:
        raise ApiError(400, "판매/구매 전표에서 자동으로 만들어진 전표입니다. 원본 전표에서 수정하거나 삭제하세요.")


def delete_auto_voucher(c, kind, doc_id):
    for r in c.execute("SELECT id FROM vouchers WHERE source_kind=? AND source_id=?", (kind, doc_id)).fetchall():
        _remove_voucher_rows(c, r["id"])


def sync_auto_voucher(c, kind, doc_id):
    """판매/구매 전표 내용으로 회계 전표를 만들거나 갱신합니다. 금액이 0이면 만들지 않습니다."""
    if kind not in AUTO_ACCOUNTS:  # 견적·주문·발주는 회계 전표를 만들지 않습니다
        return
    cfg = AUTO_ACCOUNTS[kind]
    doc = DOCUMENTS[kind]
    head = c.execute(
        f"SELECT doc_no, date, partner_id, supply, vat, total FROM {doc['table']} WHERE id=?", (doc_id,)
    ).fetchone()
    if head is None:
        raise ApiError(404, "전표를 찾을 수 없습니다.")

    total = round(head["total"], 2)
    supply = round(head["supply"], 2)
    vat = round(head["vat"], 2)
    existing = [r["id"] for r in c.execute(
        "SELECT id FROM vouchers WHERE source_kind=? AND source_id=? ORDER BY id", (kind, doc_id)
    ).fetchall()]
    if total == 0:
        delete_auto_voucher(c, kind, doc_id)
        return

    partner = head["partner_id"]
    opposite = "credit" if cfg["main_side"] == "debit" else "debit"  # 공급가액·부가세는 반대편
    # (계정, 거래처, 차변, 대변, 적요) 목록. 금액이 0인 줄은 만들지 않습니다.
    raw = [
        (cfg["main_code"], partner, cfg["main_side"], total),
        (cfg["supply_code"], None, opposite, supply),
        (cfg["vat_code"], None, opposite, vat),
    ]
    lines = []
    for code, partner_id, side, amount in raw:
        if amount == 0:
            continue
        acc = account_id_by_code(c, code)
        lines.append((acc, partner_id, amount if side == "debit" else 0.0, amount if side == "credit" else 0.0, ""))
    debit_sum = round(sum(x[2] for x in lines), 2)
    credit_sum = round(sum(x[3] for x in lines), 2)
    if debit_sum != credit_sum:
        raise ApiError(400, "자동 전표의 차변과 대변이 맞지 않습니다. 부가세 계산을 확인하세요.")
    p = {
        "date": head["date"],
        "memo": f"{head['doc_no']} {cfg['label']} 자동전표",
        "total": total,
        "lines": lines,
    }

    for extra in existing[1:]:  # 중복으로 남은 자동 전표는 정리
        _remove_voucher_rows(c, extra)
    if existing:
        vid = write_voucher(c, existing[0], p)
    else:
        vid = write_voucher(c, None, p)
    c.execute(
        "UPDATE vouchers SET source_kind=?, source_id=?, source_no=? WHERE id=?",
        (kind, doc_id, head["doc_no"], vid),
    )


# ---------- 시산표 (계정별 차변/대변 합계와 잔액) ----------
def trial_balance(qs):
    def qv(name, default):
        return (qs.get(name) or [""])[0].strip() or default

    d_from = parse_date(qv("from", "1900-01-01"))
    d_to = parse_date(qv("to", "9999-12-31"))
    if d_from > d_to:
        raise ApiError(400, "시작일이 종료일보다 늦습니다.")
    include_zero = qv("include_zero", "0") == "1"

    # 기간 안의 전표 줄만 골라 계정별로 합산합니다 (계정은 모두 포함, 거래가 없으면 0).
    sql = (
        "SELECT a.id, a.code, a.name, a.category, "
        "COALESCE(SUM(x.debit), 0) AS debit_total, COALESCE(SUM(x.credit), 0) AS credit_total "
        "FROM accounts a "
        "LEFT JOIN (SELECT l.account_id, l.debit, l.credit FROM voucher_lines l "
        "           JOIN vouchers v ON v.id = l.voucher_id WHERE v.date BETWEEN ? AND ?) x "
        "ON x.account_id = a.id "
        "GROUP BY a.id ORDER BY a.code"
    )
    with db() as c:
        raw = [dict(r) for r in c.execute(sql, (d_from, d_to)).fetchall()]

    rows = []
    for r in raw:
        dt = round(r["debit_total"], 2)
        ct = round(r["credit_total"], 2)
        if not include_zero and dt == 0 and ct == 0:
            continue
        net = round(dt - ct, 2)
        rows.append({
            "account_id": r["id"],
            "code": r["code"],
            "name": r["name"],
            "category": r["category"],
            "debit_total": dt,
            "credit_total": ct,
            "debit_balance": max(net, 0),
            "credit_balance": max(-net, 0),
        })

    keys = ["debit_total", "credit_total", "debit_balance", "credit_balance"]
    totals = {k: round(sum(x[k] for x in rows), 2) for k in keys}
    return {
        "from": d_from,
        "to": d_to,
        "rows": rows,
        "totals": totals,
        "balanced": totals["debit_total"] == totals["credit_total"],
    }


# ---------- 계정원장 (계정 하나의 거래 내역과 잔액 흐름) ----------
def account_ledger(qs):
    def qv(name, default=""):
        return (qs.get(name) or [""])[0].strip() or default

    account_id = to_int(qv("account_id"))
    if not account_id:
        raise ApiError(400, "계정과목을 선택하세요.")
    d_from = parse_date(qv("from", "1900-01-01"))
    d_to = parse_date(qv("to", "9999-12-31"))
    if d_from > d_to:
        raise ApiError(400, "시작일이 종료일보다 늦습니다.")

    with db() as c:
        acc_row = c.execute("SELECT id, code, name, category FROM accounts WHERE id=?", (account_id,)).fetchone()
        if acc_row is None:
            raise ApiError(404, "계정과목을 찾을 수 없습니다.")
        acc = dict(acc_row)
        # 기간 시작 전까지의 순잔액 (차변 - 대변)
        before = c.execute(
            "SELECT COALESCE(SUM(l.debit), 0) - COALESCE(SUM(l.credit), 0) AS net "
            "FROM voucher_lines l JOIN vouchers v ON v.id = l.voucher_id "
            "WHERE l.account_id = ? AND v.date < ?",
            (account_id, d_from),
        ).fetchone()["net"]
        raw = c.execute(
            "SELECT v.id AS voucher_id, v.doc_no, v.date, v.memo AS voucher_memo, l.memo AS line_memo, "
            "l.debit, l.credit, COALESCE(p.name, '') AS partner_name "
            "FROM voucher_lines l JOIN vouchers v ON v.id = l.voucher_id "
            "LEFT JOIN partners p ON p.id = l.partner_id "
            "WHERE l.account_id = ? AND v.date BETWEEN ? AND ? "
            "ORDER BY v.date, v.id, l.id",
            (account_id, d_from, d_to),
        ).fetchall()

    opening = round(before, 2)
    balance = opening
    rows = []
    for r in raw:
        dr = round(r["debit"], 2)
        cr = round(r["credit"], 2)
        balance = round(balance + dr - cr, 2)
        rows.append({
            "date": r["date"],
            "voucher_id": r["voucher_id"],
            "doc_no": r["doc_no"],
            "memo": r["line_memo"] or r["voucher_memo"],
            "partner_name": r["partner_name"],
            "debit": dr,
            "credit": cr,
            "balance": balance,  # 양수 = 차변 잔액, 음수 = 대변 잔액
        })
    return {
        "account": acc,
        "from": d_from,
        "to": d_to,
        "opening": opening,
        "rows": rows,
        "total_debit": round(sum(x["debit"] for x in rows), 2),
        "total_credit": round(sum(x["credit"] for x in rows), 2),
        "closing": balance,
    }


# ---------- 부가세 신고 집계 (기간 내 매출세액 - 매입세액) ----------
def vat_report(qs):
    def qv(name, default):
        return (qs.get(name) or [""])[0].strip() or default

    d_from = parse_date(qv("from", "1900-01-01"))
    d_to = parse_date(qv("to", "9999-12-31"))
    if d_from > d_to:
        raise ApiError(400, "시작일이 종료일보다 늦습니다.")

    def documents(c, table):
        return [dict(r) for r in c.execute(
            f"SELECT d.id, d.doc_no, d.date, d.supply, d.vat, d.total, p.name AS partner_name "
            f"FROM {table} d JOIN partners p ON p.id = d.partner_id "
            f"WHERE d.date BETWEEN ? AND ? ORDER BY d.date, d.id",
            (d_from, d_to),
        ).fetchall()]

    with db() as c:
        sales = documents(c, "sales")
        purchases = documents(c, "purchases")

    def summary(docs):
        return {
            "count": len(docs),
            "supply": round(sum(x["supply"] for x in docs), 2),
            "vat": round(sum(x["vat"] for x in docs), 2),
        }

    s_sum = summary(sales)
    p_sum = summary(purchases)
    payable = round(s_sum["vat"] - p_sum["vat"], 2)
    return {
        "from": d_from,
        "to": d_to,
        "sales": s_sum,
        "purchases": p_sum,
        "payable": payable,  # 양수 = 납부할 세액, 음수 = 환급받을 세액
        "status": "납부" if payable > 0 else ("환급" if payable < 0 else "없음"),
        "sales_docs": sales,
        "purchase_docs": purchases,
    }


# ---------- 재고 ----------
# 재고 흐름 전체: 판매/구매 원장 + 기타입출고 + 생산(완제품 입고, BOM 재료 출고).
# 각 원본 테이블에서 바로 계산하므로, 전표를 지우거나 고치면 재고도 자동으로 맞춰집니다.
STOCK_FLOW_SQL = """
SELECT item_id, qty, date, ref_type AS kind, ref_id AS ref FROM stock_moves
UNION ALL
SELECT item_id, CASE direction WHEN '입고' THEN qty ELSE -qty END, date, 'adjust', id FROM adjustments
UNION ALL
SELECT item_id, qty, date, 'production', id FROM productions
UNION ALL
SELECT b.component_id, -(p.qty * b.qty_per), p.date, 'production_in', p.id
FROM productions p JOIN bom b ON b.item_id = p.item_id
"""


def on_hand(c, item_id):
    """품목의 현재고 (재고현황과 같은 계산)."""
    row = c.execute(
        f"SELECT COALESCE(SUM(m.qty), 0) FROM ({STOCK_FLOW_SQL}) m WHERE m.item_id = ?", (item_id,)
    ).fetchone()
    return row[0]


def outsourced_need(c, order_id):
    """주문서의 외주구매 품목별 필요 수량 {item_id: (품목명, 수량 합계)}."""
    need = {}
    for r in c.execute(
        "SELECT i.id, i.name, SUM(l.qty) AS qty FROM customer_order_lines l "
        "JOIN items i ON i.id = l.item_id WHERE l.order_id = ? AND i.source = '외주구매' "
        "GROUP BY i.id ORDER BY MIN(l.id)",
        (order_id,),
    ).fetchall():
        need[r["id"]] = (r["name"], r["qty"])
    return need


def inventory(q):
    sql = (
        "SELECT i.id, i.code, i.name, i.spec, i.unit, i.category, i.sale_price, "
        "COALESCE(SUM(m.qty), 0) AS on_hand "
        f"FROM items i LEFT JOIN ({STOCK_FLOW_SQL}) m ON m.item_id = i.id"
    )
    args = []
    if q:
        sql += " WHERE i.code LIKE ? OR i.name LIKE ?"
        args = [f"%{q}%", f"%{q}%"]
    sql += " GROUP BY i.id ORDER BY i.code"
    with db() as c:
        return [dict(r) for r in c.execute(sql, args).fetchall()]


# ---------- 재고수불부 (품목별 기초 / 입고 / 출고 / 기말, 품목을 고르면 거래별 잔액) ----------
STOCK_KIND_LABEL = {
    "sale": "판매출고", "purchase": "구매입고", "adjust": "기타입출고",
    "production": "생산입고", "production_in": "생산투입",
}


def _period(qs):
    def qv(name, default):
        return (qs.get(name) or [""])[0].strip() or default

    d_from = parse_date(qv("from", "1900-01-01"))
    d_to = parse_date(qv("to", "9999-12-31"))
    if d_from > d_to:
        raise ApiError(400, "시작일이 종료일보다 늦습니다.")
    return d_from, d_to


def stock_ledger(qs):
    d_from, d_to = _period(qs)
    item_id = to_int((qs.get("item_id") or [""])[0])
    where = "WHERE i.id = ?" if item_id else ""
    args = [d_from, d_from, d_to, d_from, d_to] + ([item_id] if item_id else [])
    sql = (
        "SELECT i.id, i.code, i.name, i.unit, "
        "COALESCE(SUM(CASE WHEN m.date < ? THEN m.qty ELSE 0 END), 0) AS opening, "
        "COALESCE(SUM(CASE WHEN m.date BETWEEN ? AND ? AND m.qty > 0 THEN m.qty ELSE 0 END), 0) AS inbound, "
        "COALESCE(SUM(CASE WHEN m.date BETWEEN ? AND ? AND m.qty < 0 THEN m.qty ELSE 0 END), 0) AS outbound "
        f"FROM items i LEFT JOIN ({STOCK_FLOW_SQL}) m ON m.item_id = i.id {where} "
        "GROUP BY i.id ORDER BY i.code"
    )
    with db() as c:
        rows = []
        for r in c.execute(sql, args).fetchall():
            r = dict(r)
            r["closing"] = round(r["opening"] + r["inbound"] + r["outbound"], 2)
            rows.append(r)
        detail = []
        if item_id and rows:
            balance = round(rows[0]["opening"], 2)
            moves = c.execute(
                f"SELECT m.date, m.qty, m.kind FROM ({STOCK_FLOW_SQL}) m "
                "WHERE m.item_id = ? AND m.date BETWEEN ? AND ? ORDER BY m.date, m.kind, m.ref",
                (item_id, d_from, d_to),
            ).fetchall()
            for m in moves:
                balance = round(balance + m["qty"], 2)
                detail.append({
                    "date": m["date"],
                    "kind": STOCK_KIND_LABEL.get(m["kind"], m["kind"]),
                    "inbound": m["qty"] if m["qty"] > 0 else 0,
                    "outbound": m["qty"] if m["qty"] < 0 else 0,
                    "balance": balance,
                })
    return {"from": d_from, "to": d_to, "rows": rows, "detail": detail}


# ---------- 이익관리: 품목별 판매금액 - (판매수량 × 구매단가) ----------
def profit_report(qs):
    d_from, d_to = _period(qs)
    sql = (
        "SELECT i.id, i.code, i.name, i.purchase_price, "
        "SUM(l.qty) AS qty, SUM(l.amount) AS sales_amount "
        "FROM sale_lines l JOIN sales s ON s.id = l.sale_id JOIN items i ON i.id = l.item_id "
        "WHERE s.date BETWEEN ? AND ? GROUP BY i.id ORDER BY i.code"
    )
    with db() as c:
        raw = [dict(r) for r in c.execute(sql, (d_from, d_to)).fetchall()]
    rows = []
    for r in raw:
        cost = round(r["qty"] * r["purchase_price"], 2)
        profit = round(r["sales_amount"] - cost, 2)
        r.update({
            "cost": cost,
            "profit": profit,
            "margin": round(profit / r["sales_amount"] * 100, 1) if r["sales_amount"] else 0.0,
        })
        rows.append(r)
    totals = {k: round(sum(x[k] for x in rows), 2) for k in ("sales_amount", "cost", "profit")}
    return {"from": d_from, "to": d_to, "rows": rows, "totals": totals}


# ---------- 매출매입거래: 거래처별 기간 매출/매입 합계와 외상 잔액 (잔액은 기간 종료일 기준 누계) ----------
def transactions_report(qs):
    d_from, d_to = _period(qs)

    def by_partner(c, sql, args):
        return {r["partner_id"]: r["amt"] for r in c.execute(sql, args).fetchall()}

    with db() as c:
        sales = by_partner(c, "SELECT partner_id, SUM(total) AS amt FROM sales "
                              "WHERE date BETWEEN ? AND ? GROUP BY partner_id", (d_from, d_to))
        purchases = by_partner(c, "SELECT partner_id, SUM(total) AS amt FROM purchases "
                                  "WHERE date BETWEEN ? AND ? GROUP BY partner_id", (d_from, d_to))
        receivable = by_partner(
            c,
            "SELECT l.partner_id, SUM(l.debit - l.credit) AS amt FROM voucher_lines l "
            "JOIN accounts a ON a.id = l.account_id JOIN vouchers v ON v.id = l.voucher_id "
            "WHERE a.code = '1100' AND l.partner_id IS NOT NULL AND v.date <= ? GROUP BY l.partner_id",
            (d_to,),
        )
        payable = by_partner(
            c,
            "SELECT l.partner_id, SUM(l.credit - l.debit) AS amt FROM voucher_lines l "
            "JOIN accounts a ON a.id = l.account_id JOIN vouchers v ON v.id = l.voucher_id "
            "WHERE a.code = '2100' AND l.partner_id IS NOT NULL AND v.date <= ? GROUP BY l.partner_id",
            (d_to,),
        )
        partners = [dict(r) for r in c.execute("SELECT id, code, name, kind FROM partners ORDER BY code").fetchall()]

    keys = ("sales", "purchases", "receivable", "payable")
    rows = []
    for p in partners:
        row = {"code": p["code"], "name": p["name"], "kind": p["kind"],
               "sales": round(sales.get(p["id"], 0), 2), "purchases": round(purchases.get(p["id"], 0), 2),
               "receivable": round(receivable.get(p["id"], 0), 2), "payable": round(payable.get(p["id"], 0), 2)}
        if any(row[k] for k in keys):
            rows.append(row)
    totals = {k: round(sum(r[k] for r in rows), 2) for k in keys}
    return {"from": d_from, "to": d_to, "rows": rows, "totals": totals}


# ---------- 판매현황 / 구매현황: 기간 안의 품목별 수량·공급가액·세액·합계 ----------
def item_flow_report(qs, kind):
    d_from, d_to = _period(qs)
    doc = DOCUMENTS[kind]
    sql = (
        "SELECT i.code, i.name, SUM(l.qty) AS qty, SUM(l.amount) AS supply, SUM(l.vat) AS vat "
        f"FROM {doc['lines']} l JOIN {doc['table']} d ON d.id = l.{doc['fk']} "
        "JOIN items i ON i.id = l.item_id "
        "WHERE d.date BETWEEN ? AND ? GROUP BY i.id ORDER BY i.code"
    )
    with db() as c:
        rows = [dict(r) for r in c.execute(sql, (d_from, d_to)).fetchall()]
    for r in rows:
        r["total"] = round(r["supply"] + r["vat"], 2)
    keys = ("qty", "supply", "vat", "total")
    totals = {k: round(sum(r[k] for r in rows), 2) for k in keys}
    return {"from": d_from, "to": d_to, "rows": rows, "totals": totals}


# ---------- 엑셀(.xlsx) 내려받기: 표준 라이브러리로 만듭니다 ----------
XLSX_MAX_ROWS = 100000


def _xlsx_col(i):
    s = ""
    i += 1
    while i:
        i, rem = divmod(i - 1, 26)
        s = chr(65 + rem) + s
    return s


class _XlsxStyles:
    """셀 서식(글꼴·배경색·테두리·정렬·숫자 서식)을 cellXfs 번호로 모아 styles.xml 을 만듭니다."""

    def __init__(self):
        self.fonts = [(11, False)]
        self.fills = []
        self.xfs = [(0, 0, 0, None, 0, False)]
        self.index = {self.xfs[0]: 0}

    def _font(self, size, bold):
        key = (size, bold)
        if key not in self.fonts:
            self.fonts.append(key)
        return self.fonts.index(key)

    def _fill(self, color):
        if not color:
            return 0
        if color not in self.fills:
            self.fills.append(color)
        return 2 + self.fills.index(color)

    def xf(self, style, num_fmt=0):
        key = (
            self._font(style.get("sz", 11), bool(style.get("b"))),
            self._fill(style.get("bg")),
            1 if style.get("border") else 0,
            style.get("h"),
            num_fmt,
            bool(style.get("wrap")),
        )
        if key not in self.index:
            self.index[key] = len(self.xfs)
            self.xfs.append(key)
        return self.index[key]

    def xml(self):
        fonts = []
        for size, bold in self.fonts:
            fonts.append(("<b/>" if bold else "") + f'<sz val="{size}"/><name val="Calibri"/><family val="2"/>')
        fills = ['<fill><patternFill patternType="none"/></fill>', '<fill><patternFill patternType="gray125"/></fill>']
        for color in self.fills:
            fills.append(f'<fill><patternFill patternType="solid"><fgColor rgb="FF{color}"/><bgColor indexed="64"/></patternFill></fill>')
        thin = '<left style="thin"><color auto="1"/></left><right style="thin"><color auto="1"/></right>'
        thin += '<top style="thin"><color auto="1"/></top><bottom style="thin"><color auto="1"/></bottom>'
        xfs = []
        for font, fill, border, align, num_fmt, wrap in self.xfs:
            attrs = f'numFmtId="{num_fmt}" fontId="{font}" fillId="{fill}" borderId="{border}" xfId="0"'
            if num_fmt:
                attrs += ' applyNumberFormat="1"'
            if font:
                attrs += ' applyFont="1"'
            if fill:
                attrs += ' applyFill="1"'
            if border:
                attrs += ' applyBorder="1"'
            if align or wrap:
                al = f'<alignment vertical="center"'
                if align:
                    al += f' horizontal="{align}"'
                if wrap:
                    al += ' wrapText="1"'
                xfs.append(f'<xf {attrs} applyAlignment="1">{al}/></xf>')
            else:
                xfs.append(f"<xf {attrs}/>")
        head = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        return (
            head
            + '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            + f'<fonts count="{len(fonts)}">' + "".join(f"<font>{f}</font>" for f in fonts) + "</fonts>"
            + f'<fills count="{len(fills)}">' + "".join(fills) + "</fills>"
            + '<borders count="2"><border><left/><right/><top/><bottom/><diagonal/></border>'
            + f"<border>{thin}<diagonal/></border></borders>"
            + '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
            + f'<cellXfs count="{len(xfs)}">' + "".join(xfs) + "</cellXfs>"
            + '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>'
            + "</styleSheet>"
        )


def _xlsx_int_list(value, name, lo, hi, count):
    if not isinstance(value, list) or len(value) != count:
        raise ApiError(400, f"엑셀 {name} 형식이 올바르지 않습니다.")
    out = []
    for v in value:
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or not (lo <= v <= hi):
            raise ApiError(400, f"엑셀 {name} 형식이 올바르지 않습니다.")
        out.append(v)
    return out


def build_xlsx(headers, rows, cols=None, merges=None, heights=None):
    """헤더와 행을 .xlsx 파일 바이트로 만듭니다. 숫자는 숫자 셀, 나머지는 문자열 셀로 씁니다.
    행의 칸은 값 그대로 쓰거나 {"v": 값, "s": 서식} 으로 씁니다. 서식 키: b(굵게), sz(글자 크기), bg(배경색 hex),
    border(테두리), h(left|center|right), wrap(줄바꿈). cols: 열 너비 목록(글자 수), merges: [행1, 열1, 행2, 열2] 목록 (0부터, 행 목록 기준)."""
    if not isinstance(headers, list) or not isinstance(rows, list):
        raise ApiError(400, "엑셀 데이터 형식이 올바르지 않습니다.")
    if len(rows) > XLSX_MAX_ROWS:
        raise ApiError(400, f"한 번에 내려받을 수 있는 행은 {XLSX_MAX_ROWS}개까지입니다.")
    styles = _XlsxStyles()
    grid = ([headers] if headers else []) + rows
    offset = 1 if headers else 0
    xml_rows = []
    width = 0
    for r_no, row in enumerate(grid, 1):
        if not isinstance(row, list):
            raise ApiError(400, "엑셀 데이터 형식이 올바르지 않습니다.")
        width = max(width, len(row))
        cells = []
        for c_no, cell in enumerate(row):
            if isinstance(cell, dict):
                v, st = cell.get("v"), cell.get("s") or {}
            else:
                v, st = cell, {}
            ref = f"{_xlsx_col(c_no)}{r_no}"
            is_number = isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
            if is_number:
                num_fmt = 3 if float(v).is_integer() else 4
                s_idx = styles.xf(st, num_fmt)
                cells.append(f'<c r="{ref}" s="{s_idx}"><v>{v}</v></c>')
            else:
                text = "" if v is None else str(v)
                s_idx = styles.xf(st)
                if not text:
                    if s_idx:
                        cells.append(f'<c r="{ref}" s="{s_idx}"/>')
                    continue
                cells.append(f'<c r="{ref}" s="{s_idx}" t="inlineStr"><is><t xml:space="preserve">{xml_escape(text)}</t></is></c>')
        ht_attr = ""
        h_idx = r_no - 1 - offset
        if heights and 0 <= h_idx < len(heights):
            (h_val,) = _xlsx_int_list([heights[h_idx]], "행 높이", 1, 409, 1)
            ht_attr = f' ht="{h_val}" customHeight="1"'
        xml_rows.append(f'<row r="{r_no}"{ht_attr}>' + "".join(cells) + "</row>")
    head = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    col_xml = ""
    if cols:
        if not isinstance(cols, list) or len(cols) > 256:
            raise ApiError(400, "엑셀 열 너비 형식이 올바르지 않습니다.")
        col_xml = "<cols>" + "".join(
            f'<col min="{i}" max="{i}" width="{_xlsx_int_list([w], "열 너비", 1, 255, 1)[0]}" customWidth="1"/>'
            for i, w in enumerate(cols, 1)
        ) + "</cols>"
    merge_xml = ""
    if merges:
        if not isinstance(merges, list) or len(merges) > 5000:
            raise ApiError(400, "엑셀 병합 형식이 올바르지 않습니다.")
        refs = []
        for m in merges:
            r1, c1, r2, c2 = _xlsx_int_list(m, "병합", 0, 16383, 4)
            if r1 > r2 or c1 > c2:
                raise ApiError(400, "엑셀 병합 형식이 올바르지 않습니다.")
            refs.append(f"{_xlsx_col(int(c1))}{int(r1) + 1 + offset}:{_xlsx_col(int(c2))}{int(r2) + 1 + offset}")
        merge_xml = f'<mergeCells count="{len(refs)}">' + "".join(f'<mergeCell ref="{r}"/>' for r in refs) + "</mergeCells>"
    sheet = (
        head
        + '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        + '<sheetPr><pageSetUpPr fitToPage="1"/></sheetPr>'
        + col_xml
        + "<sheetData>" + "".join(xml_rows) + "</sheetData>"
        + merge_xml
        + '<pageMargins left="0.4" right="0.4" top="0.5" bottom="0.5" header="0.3" footer="0.3"/>'
        + '<pageSetup paperSize="9" orientation="portrait" fitToWidth="1" fitToHeight="0"/>'
        + "</worksheet>"
    )
    parts = {
        "[Content_Types].xml": head
        + '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        + '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        + '<Default Extension="xml" ContentType="application/xml"/>'
        + '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        + '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        + '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
        + "</Types>",
        "_rels/.rels": head
        + '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        + '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
        + "</Relationships>",
        "xl/workbook.xml": head
        + '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        + 'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        + '<sheets><sheet name="Sheet1" sheetId="1" r:id="rId1"/></sheets></workbook>',
        "xl/_rels/workbook.xml.rels": head
        + '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        + '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
        + '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
        + "</Relationships>",
        "xl/worksheets/sheet1.xml": sheet,
        "xl/styles.xml": styles.xml(),
    }
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in parts.items():
            z.writestr(name, data.encode("utf-8"))
    return buf.getvalue()


# ---------- 수금 ----------
def _receipt_doc_no(c, ymd):
    prefix = "RC-" + ymd.replace("-", "") + "-"
    last = c.execute(
        "SELECT doc_no FROM receipts WHERE doc_no LIKE ? ORDER BY doc_no DESC LIMIT 1", (prefix + "%",)
    ).fetchone()
    seq = int(last["doc_no"][len(prefix):]) + 1 if last else 1
    return f"{prefix}{seq:04d}"


def sync_receipt_voucher(c, rid):
    """수금 내용으로 회계 전표를 다시 만듭니다: 보통예금(차변) / 외상매출금(대변, 거래처)."""
    r = c.execute("SELECT doc_no, date, partner_id, amount FROM receipts WHERE id=?", (rid,)).fetchone()
    for old in [x["id"] for x in c.execute(
        "SELECT id FROM vouchers WHERE source_kind='receipt' AND source_id=?", (rid,)
    ).fetchall()]:
        _remove_voucher_rows(c, old)
    lines = [
        (account_id_by_code(c, "1020"), None, r["amount"], 0.0, ""),
        (account_id_by_code(c, "1100"), r["partner_id"], 0.0, r["amount"], ""),
    ]
    p = {"date": r["date"], "memo": f"{r['doc_no']} 수금", "total": r["amount"], "lines": lines}
    vid = write_voucher(c, None, p)
    c.execute(
        "UPDATE vouchers SET source_kind='receipt', source_id=?, source_no=? WHERE id=?",
        (rid, r["doc_no"], vid),
    )


def get_receipt(rid):
    with db() as c:
        row = c.execute(
            "SELECT r.id, r.doc_no, r.date, r.amount, r.memo, r.partner_id, p.name AS partner_name "
            "FROM receipts r JOIN partners p ON p.id = r.partner_id WHERE r.id=?", (rid,)
        ).fetchone()
    if row is None:
        raise ApiError(404, "수금 전표를 찾을 수 없습니다.")
    return dict(row)


def list_receipts(qs):
    d_from, d_to = _period(qs)
    where, args = ["r.date BETWEEN ? AND ?"], [d_from, d_to]
    partner = (qs.get("partner") or [""])[0].strip()
    if partner:
        where.append("p.name LIKE ?")
        args.append(f"%{partner}%")
    sql = (
        "SELECT r.id, r.doc_no, r.date, r.amount, r.memo, p.name AS partner_name "
        "FROM receipts r JOIN partners p ON p.id = r.partner_id WHERE " + " AND ".join(where) +
        " ORDER BY r.date DESC, r.id DESC LIMIT 500"
    )
    with db() as c:
        rows = [dict(r) for r in c.execute(sql, args).fetchall()]
    return {"from": d_from, "to": d_to, "rows": rows, "totals": {"amount": round(sum(r["amount"] for r in rows), 2)}}


def save_receipt(body):
    d = parse_date(body.get("date"))
    partner_id = to_int(body.get("partner_id"))
    amount = round(to_num(body.get("amount")), 2)
    memo = str(body.get("memo") or "").strip()
    if not partner_id:
        raise ApiError(400, "거래처를 선택하세요.")
    if amount <= 0:
        raise ApiError(400, "수금액은 0보다 커야 합니다.")
    with db() as c:
        if c.execute("SELECT 1 FROM partners WHERE id=?", (partner_id,)).fetchone() is None:
            raise ApiError(400, "거래처를 찾을 수 없습니다.")
        doc_no = _receipt_doc_no(c, d)
        rid = c.execute(
            "INSERT INTO receipts (doc_no, date, partner_id, amount, memo) VALUES (?,?,?,?,?)",
            (doc_no, d, partner_id, amount, memo),
        ).lastrowid
        sync_receipt_voucher(c, rid)
    return get_receipt(rid)


def delete_receipt(rid):
    with db() as c:
        if c.execute("SELECT 1 FROM receipts WHERE id=?", (rid,)).fetchone() is None:
            raise ApiError(404, "수금 전표를 찾을 수 없습니다.")
        for old in [x["id"] for x in c.execute(
            "SELECT id FROM vouchers WHERE source_kind='receipt' AND source_id=?", (rid,)
        ).fetchall()]:
            _remove_voucher_rows(c, old)
        c.execute("DELETE FROM receipts WHERE id=?", (rid,))
    return {"deleted": rid}


# ---------- 판매단가 일괄변경: 품목 기준 판매단가만 바꿉니다 (이미 저장된 판매 전표는 그대로) ----------
def bulk_sale_price(body):
    mode = str(body.get("mode") or "")
    if mode not in ("add", "sub", "up", "down"):
        raise ApiError(400, "변경 방식이 올바르지 않습니다.")
    value = round(to_num(body.get("value")), 2)
    if value < 0:
        raise ApiError(400, "변경 값은 0 이상이어야 합니다.")
    ids = [to_int(x) for x in (body.get("ids") or []) if to_int(x)]
    if not ids:
        raise ApiError(400, "변경할 품목을 선택하세요.")
    changed = 0
    with db() as c:
        for iid in ids:
            row = c.execute("SELECT sale_price FROM items WHERE id=?", (iid,)).fetchone()
            if row is None:
                continue
            price = row["sale_price"]
            if mode == "add":
                new = price + value
            elif mode == "sub":
                new = price - value
            elif mode == "up":
                new = price * (1 + value / 100)
            else:
                new = price * (1 - value / 100)
            c.execute("UPDATE items SET sale_price=? WHERE id=?", (max(0, round(new, 2)), iid))
            changed += 1
    return {"changed": changed}


# ---------- 판매할인현황: 품목 판매단가(기준단가)보다 낮게 판 줄만 모읍니다 ----------
def sales_discount_report(qs):
    d_from, d_to = _period(qs)
    with db() as c:
        rows = [dict(r) for r in c.execute(
            "SELECT s.date, s.doc_no, p.name AS partner_name, i.code AS item_code, i.name AS item_name, "
            "l.qty, i.sale_price AS list_price, l.unit_price "
            "FROM sale_lines l JOIN sales s ON s.id = l.sale_id JOIN partners p ON p.id = s.partner_id "
            "JOIN items i ON i.id = l.item_id "
            "WHERE s.date BETWEEN ? AND ? AND i.sale_price > l.unit_price "
            "ORDER BY s.date, s.id, l.id",
            (d_from, d_to),
        ).fetchall()]
    for r in rows:
        r["discount"] = round((r["list_price"] - r["unit_price"]) * r["qty"], 2)
        r["rate"] = round(100 * (r["list_price"] - r["unit_price"]) / r["list_price"], 1) if r["list_price"] else 0
    totals = {"qty": round(sum(r["qty"] for r in rows), 2), "discount": round(sum(r["discount"] for r in rows), 2)}
    return {"from": d_from, "to": d_to, "rows": rows, "totals": totals}


# ---------- 회계미반영 판매: 금액이 0이 아닌 판매 중 회계 전표가 없거나 금액이 다른 것 ----------
def sales_unreflected(qs):
    d_from, d_to = _period(qs)
    with db() as c:
        rows = [dict(r) for r in c.execute(
            "SELECT s.id, s.doc_no, s.date, s.total, p.name AS partner_name, "
            "COALESCE((SELECT SUM(v.total) FROM vouchers v WHERE v.source_kind='sale' AND v.source_id=s.id), 0) "
            "AS voucher_total, "
            "(SELECT COUNT(*) FROM vouchers v WHERE v.source_kind='sale' AND v.source_id=s.id) AS voucher_count "
            "FROM sales s JOIN partners p ON p.id = s.partner_id "
            "WHERE s.date BETWEEN ? AND ? AND s.total <> 0 ORDER BY s.date, s.id",
            (d_from, d_to),
        ).fetchall()]
    out = []
    for r in rows:
        if r["voucher_count"] == 0:
            r["status"] = "미반영"
        elif abs(round(r["voucher_total"], 2) - round(r["total"], 2)) > 0.005:
            r["status"] = "금액 상이"
        else:
            continue
        r["voucher_total"] = round(r["voucher_total"], 2)
        out.append(r)
    totals = {"total": round(sum(r["total"] for r in out), 2), "voucher_total": round(sum(r["voucher_total"] for r in out), 2)}
    return {"from": d_from, "to": d_to, "rows": out, "totals": totals}


def reflect_sales(body):
    """선택한 판매 전표를 회계 전표로 반영합니다 (이미 반영된 전표는 금액에 맞춰 다시 만듭니다)."""
    ids = [to_int(x) for x in (body.get("ids") or []) if to_int(x)]
    if not ids:
        raise ApiError(400, "반영할 판매 전표를 선택하세요.")
    done = 0
    with db() as c:
        for sid in ids:
            if c.execute("SELECT 1 FROM sales WHERE id=?", (sid,)).fetchone() is None:
                continue
            sync_auto_voucher(c, "sale", sid)
            c.execute("UPDATE sales SET reflected = 1 WHERE id=?", (sid,))
            for row in c.execute("SELECT id FROM customer_orders WHERE sale_id=?", (sid,)).fetchall():
                sync_order_status(c, row["id"])
            done += 1
    return {"reflected": done}


def sales_batch(qs):
    """판매일괄회계반영 목록: 아직 일괄 반영하지 않은 판매 전표 (회계 전표가 있어도 반영 버튼을 눌러야 목록에서 빠집니다)."""
    d_from, d_to = _period(qs)
    with db() as c:
        rows = [dict(r) for r in c.execute(
            "SELECT s.id, s.doc_no, s.date, s.total, p.name AS partner_name, "
            "COALESCE((SELECT SUM(v.total) FROM vouchers v WHERE v.source_kind='sale' AND v.source_id=s.id), 0) "
            "AS voucher_total, "
            "(SELECT COUNT(*) FROM vouchers v WHERE v.source_kind='sale' AND v.source_id=s.id) AS voucher_count "
            "FROM sales s JOIN partners p ON p.id = s.partner_id "
            "WHERE s.date BETWEEN ? AND ? AND s.reflected = 0 ORDER BY s.date, s.id",
            (d_from, d_to),
        ).fetchall()]
    for r in rows:
        if r["voucher_count"] == 0:
            r["status"] = "미반영"
        elif abs(round(r["voucher_total"], 2) - round(r["total"], 2)) > 0.005:
            r["status"] = "금액 상이"
        else:
            r["status"] = "반영 대기"
        r["voucher_total"] = round(r["voucher_total"], 2)
    totals = {"total": round(sum(r["total"] for r in rows), 2), "voucher_total": round(sum(r["voucher_total"] for r in rows), 2)}
    return {"from": d_from, "to": d_to, "rows": rows, "totals": totals}


# ---------- 출하: 판매 저장 때 재고가 출고되므로, 그 출고 기록을 기간별로 보여 줍니다 ----------
def shipments_report(qs):
    d_from, d_to = _period(qs)
    with db() as c:
        rows = [dict(r) for r in c.execute(
            "SELECT m.date, s.doc_no, p.name AS partner_name, i.code AS item_code, i.name AS item_name, "
            "i.unit AS unit, -m.qty AS qty "
            "FROM stock_moves m JOIN sales s ON s.id = m.ref_id AND m.ref_type = 'sale' "
            "JOIN partners p ON p.id = s.partner_id JOIN items i ON i.id = m.item_id "
            "WHERE m.date BETWEEN ? AND ? ORDER BY m.date, m.id",
            (d_from, d_to),
        ).fetchall()]
    return {"from": d_from, "to": d_to, "rows": rows, "totals": {"qty": round(sum(r["qty"] for r in rows), 2)}}


# ---------- API 라우팅 ----------
def route_api(method, path, qs, body):
    q = (qs.get("q") or [""])[0].strip()
    parts = [p for p in path.split("/") if p]  # ['api', resource, id?]
    resource = parts[1] if len(parts) > 1 else ""
    rec_id = to_int(parts[2]) if len(parts) > 2 and parts[2].isdigit() else None

    if resource in MASTERS:
        if method == "GET" and rec_id is None:
            return 200, list_master(resource, q)
        if method == "POST" and rec_id is None:
            return 201, save_master(resource, body or {})
        if method == "PUT" and rec_id:
            return 200, save_master(resource, body or {}, rec_id)
        if method == "DELETE" and rec_id and resource in DELETABLE_MASTERS:
            return 200, delete_master_record(resource, rec_id)

    if resource == "orders" and method == "POST" and rec_id and len(parts) > 3 and parts[3] == "convert":
        return 201, convert_order(rec_id, body or {})

    if resource == "orders" and method == "POST" and rec_id and len(parts) > 3 and parts[3] == "convert-purchase":
        return 201, convert_order_purchase(rec_id, body or {})

    if resource == "orders" and method == "POST" and rec_id and len(parts) > 3 and parts[3] == "print":
        return 200, mark_order_printed(rec_id)

    if resource == "orders" and method == "POST" and len(parts) == 3 and parts[2] == "status":
        return 200, set_order_status(body or {})

    if resource == "sales" and method == "POST" and rec_id and len(parts) > 3 and parts[3] == "print":
        return 200, mark_sale_printed(rec_id)

    if resource == "sales" and method == "POST" and len(parts) == 3 and parts[2] == "status":
        return 200, set_sale_status(body or {})

    if resource in DOC_ROUTES:
        kind = DOC_ROUTES[resource]
        if method == "GET" and rec_id is None:
            return 200, list_orders(qs) if kind == "order" else list_documents(kind, qs)
        if method == "GET" and rec_id:
            return 200, get_document(kind, rec_id)
        if method == "POST" and rec_id is None:
            return 201, create_document(kind, body or {})
        if method == "PUT" and rec_id:
            return 200, update_document(kind, rec_id, body or {})
        if method == "DELETE" and rec_id:
            return 200, delete_document(kind, rec_id)

    if resource == "vouchers":
        if method == "GET" and rec_id is None:
            return 200, list_vouchers()
        if method == "GET" and rec_id:
            return 200, get_voucher(rec_id)
        if method == "POST" and rec_id is None:
            return 201, create_voucher(body or {})
        if method == "PUT" and rec_id:
            return 200, update_voucher(rec_id, body or {})
        if method == "DELETE" and rec_id:
            return 200, delete_voucher(rec_id)

    if resource == "receipts":
        if method == "GET" and rec_id is None:
            return 200, list_receipts(qs)
        if method == "POST" and rec_id is None:
            return 201, save_receipt(body or {})
        if method == "DELETE" and rec_id:
            return 200, delete_receipt(rec_id)

    if resource == "order-attachments" and method == "DELETE" and rec_id:
        return 200, delete_order_attachment(rec_id)

    if resource == "sale-price-bulk" and method == "POST":
        return 200, bulk_sale_price(body or {})

    if resource == "sales-discount" and method == "GET":
        return 200, sales_discount_report(qs)

    if resource == "sales-unreflected" and method == "GET":
        return 200, sales_unreflected(qs)

    if resource == "sales-batch" and method == "GET":
        return 200, sales_batch(qs)

    if resource == "sales-reflect" and method == "POST":
        return 200, reflect_sales(body or {})

    if resource == "shipments" and method == "GET":
        return 200, shipments_report(qs)

    if resource == "order-lines" and method == "GET":
        return 200, list_order_lines(qs)
    if resource == "sales-report" and method == "GET":
        return 200, item_flow_report(qs, "sale")

    if resource == "purchase-report" and method == "GET":
        return 200, item_flow_report(qs, "purchase")

    if resource == "meta" and method == "GET":
        return 200, {k: {"label": v.get("label", k), "fields": v["fields"]} for k, v in MASTERS.items()}

    if resource == "profit" and method == "GET":
        return 200, profit_report(qs)

    if resource == "transactions" and method == "GET":
        return 200, transactions_report(qs)

    if resource == "stock-ledger" and method == "GET":
        return 200, stock_ledger(qs)

    if resource == "vat" and method == "GET":
        return 200, vat_report(qs)

    if resource == "ledger" and method == "GET":
        return 200, account_ledger(qs)

    if resource == "trial-balance" and method == "GET":
        return 200, trial_balance(qs)

    if resource == "inventory" and method == "GET":
        return 200, inventory(q)

    raise ApiError(404, "API를 찾을 수 없습니다.")


class Handler(BaseHTTPRequestHandler):
    server_version = "SimpleERP/1.0"

    def log_message(self, fmt, *args):  # 콘솔 로그 억제
        pass

    def do_GET(self):
        self._handle()

    def do_POST(self):
        self._handle()

    def do_PUT(self):
        self._handle()

    def do_DELETE(self):
        self._handle()

    def _handle(self):
        url = urlparse(self.path)
        try:
            if url.path == "/api/xlsx" and self.command == "POST":
                body = self._read_body()
                data = build_xlsx(body.get("headers"), body.get("rows"), body.get("cols"), body.get("merges"), body.get("heights"))
                self._send(200, data, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
            elif url.path.startswith("/api/order-attachments/") and self.command == "GET":
                att_id = url.path.rsplit("/", 1)[-1]
                if not att_id.isdigit():
                    raise ApiError(404, "API를 찾을 수 없습니다.")
                mime, blob, _name = order_attachment_blob(int(att_id))
                self._send(200, blob, mime, {"Cache-Control": "private, max-age=3600", "X-Content-Type-Options": "nosniff"})
            elif url.path.startswith("/api/"):
                body = self._read_body() if self.command in ("POST", "PUT") else None
                status, payload = route_api(self.command, url.path, parse_qs(url.query), body)
                self._send_json(status, payload)
            elif self.command == "GET":
                self._serve_static(url.path)
            else:
                raise ApiError(405, "허용되지 않은 요청입니다.")
        except ApiError as e:
            self._send_json(e.status, {"error": e.message})
        except sqlite3.IntegrityError:
            self._send_json(409, {"error": "이미 등록된 코드이거나 연결된 데이터가 올바르지 않습니다."})
        except Exception:
            traceback.print_exc()
            self._send_json(500, {"error": "서버 내부 오류가 발생했습니다."})

    def _read_body(self):
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b""
        if not raw:
            return {}
        try:
            data = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            raise ApiError(400, "JSON 형식이 올바르지 않습니다.")
        if not isinstance(data, dict):
            raise ApiError(400, "요청 본문은 객체여야 합니다.")
        return data

    def _send(self, status, body, ctype, extra_headers=None):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        for name, value in (extra_headers or {}).items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def _send_json(self, status, payload):
        body = json.dumps(payload, ensure_ascii=False, default=str).encode("utf-8")
        self._send(status, body, "application/json; charset=utf-8")

    def _serve_static(self, path):
        rel = "index.html" if path in ("", "/") else path.lstrip("/")
        full = os.path.realpath(os.path.join(STATIC_DIR, rel))
        if not full.startswith(os.path.realpath(STATIC_DIR) + os.sep) or not os.path.isfile(full):
            raise ApiError(404, "파일을 찾을 수 없습니다.")
        ctype = mimetypes.guess_type(full)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype in ("application/javascript", "text/javascript"):
            ctype += "; charset=utf-8"
        with open(full, "rb") as f:
            # 개발 중 수정 내용이 바로 보이도록 캐시를 끕니다.
            self._send(200, f.read(), ctype, extra_headers={"Cache-Control": "no-cache"})


if __name__ == "__main__":
    init_db()
    if "--seed" in sys.argv:
        seed_sample()
    httpd = ThreadingHTTPServer((HOST, PORT), Handler)
    print(f"ERP 서버 실행: http://{HOST}:{PORT}  (DB: {DB_PATH})")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
