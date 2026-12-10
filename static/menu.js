// 이카운트 좌측 메뉴 구조를 따른 메뉴 정의 (ecount_menu.md 기준).
// page 가 있는 항목은 실제 화면이 있고, 없는 항목은 "준비 중" 화면을 보여줍니다.
// 하위 메뉴 배치(예: 재고현황의 위치)는 1차 구현을 위한 임의 배치입니다.
const MENU = [
  {
    name: "재고 I",
    children: [
      {
        name: "기초등록",
        children: [
          { name: "품목등록", page: "items" },
          { name: "거래처등록", page: "partners" },
        ],
      },
      {
        name: "영업관리",
        children: [
          {
            name: "주문서",
            children: [
              { name: "주문서조회", page: "orders" },
              { name: "주문서입력", page: "orders_input" },
            ],
          },
          {
            name: "판매",
            children: [
              { name: "판매조회", page: "sales" },
              { name: "판매입력", page: "sales_input" },
              { name: "판매단가일괄변경", page: "sale_price_bulk" },
              { name: "판매현황", page: "sales_report" },
              { name: "수금현황", page: "receipts" },
              { name: "판매할인현황", page: "sales_discount" },
              { name: "회계미반영현황(판매)", page: "sales_unreflected" },
              { name: "거래처별채권", page: "transactions" },
              { name: "거래명세서인쇄", page: "sales_print" },
            ],
          },
          { name: "판매일괄회계반영", page: "sale_batch" },
          { name: "출하지시서", page: "shipping_instructions" },
          { name: "출하", page: "shipments" },
        ],
      },
      {
        name: "구매관리",
        children: [
          { name: "발주요청", page: "purchase_requests" },
          { name: "발주계획", page: "plans" },
          { name: "단가요청", page: "price_requests" },
          { name: "발주서", page: "purchase_orders" },
          {
            name: "구매",
            children: [
              { name: "구매조회", page: "purchase_list" },
              { name: "구매입력", page: "purchases" },
              { name: "구매현황", page: "purchase_report" },
              { name: "구매단가일괄변경" },
              { name: "지급현황" },
              { name: "구매할인현황" },
              { name: "회계미반영현황(구매)" },
              { name: "거래처별채무", page: "transactions" },
            ],
          },
        ],
      },
      { name: "기타이동", page: "adjustments" },
      { name: "쇼핑몰관리", page: "shop_orders" },
      { name: "출력물", children: [{ name: "재고수불부", page: "stockledger" }] },
      { name: "재고현황", page: "inventory" },
    ],
  },
  {
    name: "회계 I",
    children: [
      { name: "기초등록", children: [{ name: "계정과목", page: "accounts" }] },
      { name: "매출매입거래", page: "transactions" },
      { name: "회계거래관리", children: [{ name: "회계전표", page: "vouchers" }] },
      { name: "출력물", children: [{ name: "시산표", page: "trialbalance" }, { name: "계정원장", page: "ledger" }] },
    ],
  },
  {
    name: "Self-Customizing",
    children: [
      { name: "정보관리", page: "company" },
      { name: "사용자관리", page: "users" },
      { name: "환경설정", page: "settings" },
      { name: "기타관리시스템" },
      { name: "보안관리" },
      { name: "다운로드", page: "backup" },
    ],
  },
];
