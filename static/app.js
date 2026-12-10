// ---------- 공통 유틸 ----------
const $ = (sel, root = document) => root.querySelector(sel);

// DOM 요소 생성 헬퍼. 텍스트는 항상 textContent로 넣어 HTML 주입을 막습니다.
function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (value === undefined || value === null || value === false) continue;
    if (key === "class") node.className = value;
    else if (key === "text") node.textContent = value;
    else if (key === "value") node.value = value;
    else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else node.setAttribute(key, value === true ? "" : value);
  }
  for (const child of children.flat()) {
    if (child === undefined || child === null || child === false) continue;
    node.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return node;
}

async function api(method, path, body) {
  const res = await fetch(`/api${path}`, {
    method,
    headers: { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  let data = {};
  try {
    data = await res.json();
  } catch (_) {
    // 본문이 JSON이 아니면 빈 객체로 둡니다.
  }
  if (!res.ok) throw new Error(data.error || `요청 실패 (${res.status})`);
  return data;
}

const fmt = (n) => Number(n || 0).toLocaleString("ko-KR");
const VAT_RATE = 0.1; // 과세 품목 부가세율 (server.py 의 VAT_RATE 와 같아야 합니다)

function today() {
  const d = new Date();
  d.setMinutes(d.getMinutes() - d.getTimezoneOffset());
  return d.toISOString().slice(0, 10);
}

function debounce(fn, ms = 250) {
  let timer;
  return (...args) => {
    clearTimeout(timer);
    timer = setTimeout(() => fn(...args), ms);
  };
}

const setTitle = (text) => {
  $("#page-title").textContent = text;
  $("#title-tools").replaceChildren();
};
// 제목 줄 오른쪽 자리에 검색칸·Search 버튼 등을 놓습니다 (이카운트 제목 줄)
const setTitleTools = (...nodes) => $("#title-tools").replaceChildren(...nodes.flat().filter(Boolean));

const field = (labelText, control, wide = false) =>
  el("label", { class: wide ? "wide" : "" }, el("span", { text: labelText }), control);

function showError(view, e) {
  view.replaceChildren(el("div", { class: "card" }, el("div", { class: "msg error", text: `오류: ${e.message}` })));
}

// ---------- 기초등록: 품목 / 거래처 (목록 + 입력 폼) ----------
// 이미지 올리기 칸 (도장 등): 파일을 고르면 글자(data URL)로 바꿔 저장 칸에 넣고, 미리보기를 보여 줍니다.
function imagePicker() {
  const hidden = el("input", { type: "hidden" });
  const preview = el("img", {
    alt: "",
    style: "display:none; max-height:80px; max-width:160px; margin-top:6px; border:1px solid var(--line); border-radius:4px; background:#fff",
  });
  const msg = el("span", { class: "msg" });
  const file = el("input", { type: "file", accept: "image/png,image/jpeg,image/gif" });
  const show = () => {
    preview.src = hidden.value || "";
    preview.style.display = hidden.value ? "" : "none";
  };
  file.addEventListener("change", () => {
    const f = file.files[0];
    if (!f) return;
    if (f.size > 500 * 1024) {
      msg.textContent = "500KB 이하 이미지만 올릴 수 있습니다.";
      file.value = "";
      return;
    }
    const reader = new FileReader();
    reader.onload = () => {
      hidden.value = reader.result;
      msg.textContent = "";
      show();
    };
    reader.readAsDataURL(f);
  });
  const clear = el("button", {
    class: "btn small",
    type: "button",
    text: "지우기",
    onclick: () => {
      hidden.value = "";
      file.value = "";
      msg.textContent = "";
      show();
    },
  });
  return { control: el("div", {}, file, " ", clear, msg, preview), hidden, show };
}

function masterPage(cfg) {
  return async function (view) {
    setTitle(cfg.title);
    // 참조 필드(품목, 거래처 등)는 목록을 받아 선택 상자로 보여 줍니다.
    const refLists = {};
    for (const f of cfg.fields) {
      if (f.ref && !refLists[f.ref]) refLists[f.ref] = await api("GET", `/${f.ref}`);
    }
    let rows = [];
    const pg = pager(() => renderTable());
    let selected = null;
    const inputs = {};
    const pickers = {}; // 이미지 올리기 칸 (type: "image")

    const search = el("input", { type: "search", class: "search", placeholder: cfg.searchPlaceholder });
    const showInactive = el("input", { type: "checkbox", onchange: () => renderTable() });
    // 정렬 기능이 있는 표(품목·거래처)는 자체 정렬을 쓰므로 공통 정렬에서 뺍니다
    const table = el("table", { class: "grid" });
    if (cfg.sortable) table.dataset.ownSort = "1";
    const msg = el("div", { class: "msg" });

    // cfg.tabs 가 있으면 각 필드의 tab 값에 따라 탭 패널로 나눕니다 (없으면 패널 하나).
    const tabNames = cfg.tabs || [null];
    const panels = {};
    for (const t of tabNames) panels[String(t)] = el("div", { class: "form-grid" });
    for (const f of cfg.fields) {
      if (f.type === "image") {
        const pk = imagePicker();
        pickers[f.key] = pk;
        inputs[f.key] = pk.hidden;
        panels[String(cfg.tabs ? f.tab : null)].append(field(f.label, pk.control, f.wide));
        continue;
      }
      const control = f.options
        ? el("select", {}, f.options.map((o) => el("option", { value: o, text: o })))
        : f.ref
        ? el("select", {}, [
            el("option", { value: "", text: "-- 선택 --" }),
            ...refLists[f.ref].map((r) => el("option", { value: r.id, text: `${r.name} (${r.code})` })),
          ])
        : el("input", { type: f.type || "text", step: f.type === "number" ? "any" : undefined });
      inputs[f.key] = control;
      panels[String(cfg.tabs ? f.tab : null)].append(field(f.label + (f.required ? " *" : ""), control, f.wide));
    }

    function fill(row) {
      for (const f of cfg.fields) {
        const v = row ? row[f.key] : f.default === "today" ? today() : f.default;
        inputs[f.key].value = v === undefined || v === null ? "" : String(v);
      }
      Object.values(pickers).forEach((pk) => pk.show());
    }

    // 열 제목을 누르면 오름차순 → 내림차순 순서로 정렬합니다 (cfg.sortable 일 때만)
    let sortKey = null;
    let sortDir = 1;
    function setSort(col) {
      if (sortKey === col.key) sortDir = -sortDir;
      else {
        sortKey = col.key;
        sortDir = 1;
      }
      renderTable();
    }
    function sortedRows(list) {
      const col = sortKey ? cfg.columns.find((c) => c.key === sortKey) : null;
      if (!col) return list;
      const valueOf = (r) => (col.value ? col.value(r) : r[col.key]);
      return [...list].sort((a, b) => {
        const x = valueOf(a);
        const y = valueOf(b);
        const cmp = col.num
          ? (Number(x) || 0) - (Number(y) || 0)
          : String(x ?? "").localeCompare(String(y ?? ""), "ko", { numeric: true });
        return cmp * sortDir;
      });
    }

    // 지금 화면에 보이는 행: 사용중단 필터와 정렬을 반영합니다
    function visibleRows() {
      return sortedRows(rows.filter((r) => !(cfg.activeFilter && !showInactive.checked && r.use_flag === "NO")));
    }

    // 화면에 보이는 목록을 엑셀(.xlsx) 파일로 내려받습니다
    async function exportXlsx() {
      const body = {
        headers: cfg.columns.map((c) => c.label),
        rows: visibleRows().map((r) =>
          cfg.columns.map((c) => {
            const v = c.value ? c.value(r) : r[c.key];
            return c.num ? Number(v) || 0 : v ?? "";
          })
        ),
      };
      try {
        const res = await fetch("/api/xlsx", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        });
        if (!res.ok) throw new Error("엑셀 파일을 만들지 못했습니다.");
        const url = URL.createObjectURL(await res.blob());
        const a = el("a", { href: url, download: `${cfg.title}.xlsx` });
        document.body.append(a);
        a.click();
        a.remove();
        setTimeout(() => URL.revokeObjectURL(url), 1000);
      } catch (e) {
        msg.className = "msg error";
        msg.textContent = e.message;
      }
    }

    function renderTable() {
      // 사용구분 NO(사용중단) 거래처는 "사용중단포함"을 켰을 때만 보입니다
      const all = visibleRows();
      pg.setTotal(all.length, false);
      const shown = pg.slice(all);
      const body = shown.length
        ? shown.map((r) =>
            el(
              "tr",
              { class: selected && selected.id === r.id ? "selected" : "", onclick: () => select(r) },
              cfg.columns.map((c) => {
                const v = c.value ? c.value(r) : r[c.key];
                return el("td", { class: c.num ? "num" : "", text: c.num ? fmt(v) : (v ?? "") });
              })
            )
          )
        : [el("tr", {}, el("td", { class: "empty", colspan: cfg.columns.length, text: "데이터가 없습니다." }))];
      table.replaceChildren(
        el(
          "thead",
          {},
          el(
            "tr",
            {},
            cfg.columns.map((c) => {
              const arrow = sortKey === c.key ? (sortDir === 1 ? " ▲" : " ▼") : cfg.sortable ? " ⇅" : "";
              return el("th", {
                class: c.num ? "num" : "",
                style: cfg.sortable ? "cursor: pointer; user-select: none;" : undefined,
                onclick: cfg.sortable ? () => setSort(c) : undefined,
                text: c.label + arrow,
              });
            })
          )
        ),
        el("tbody", {}, body)
      );
    }

    // 행을 누르면 입력 폼(목록 위쪽)에 내용을 채우고, 폼이 보이도록 위로 이동합니다
    function select(row) {
      selected = row;
      fill(row);
      disarmDelete();
      delBtn.hidden = !cfg.deletable;
      formTitle.textContent = `${cfg.title} 수정 · ${row.code ?? ""}`;
      renderTable();
      formTitle.scrollIntoView({ behavior: "smooth", block: "start" });
    }

    function clear() {
      selected = null;
      fill(null);
      disarmDelete();
      delBtn.hidden = true;
      formTitle.textContent = `${cfg.title} 입력`;
      msg.textContent = "";
      renderTable();
    }

    async function load() {
      rows = await api("GET", `/${cfg.api}?q=${encodeURIComponent(search.value.trim())}`);
      renderTable();
    }

    async function save() {
      const body = {};
      for (const f of cfg.fields) body[f.key] = inputs[f.key].value;
      try {
        const saved = selected
          ? await api("PUT", `/${cfg.api}/${selected.id}`, body)
          : await api("POST", `/${cfg.api}`, body);
        await load();
        select(saved);
        msg.className = "msg ok";
        msg.textContent = "저장되었습니다.";
      } catch (e) {
        msg.className = "msg error";
        msg.textContent = e.message;
      }
    }

    const reload = debounce(() => {
      load().catch((e) => {
        msg.className = "msg error";
        msg.textContent = e.message;
      });
    });
    search.addEventListener("input", reload);

    const formTitle = el("h3", { text: `${cfg.title} 입력` });
    // 삭제: 두 번 눌러야 지웁니다. 첫 번째 누르면 경고를 보여 주고, 두 번째에 삭제합니다 (선택을 바꾸면 취소)
    let delArmed = false;
    let delTimer = null;
    function disarmDelete() {
      delArmed = false;
      clearTimeout(delTimer);
      delBtn.textContent = "삭제";
    }
    async function removeSelected() {
      if (!selected) return;
      if (!delArmed) {
        delArmed = true;
        delBtn.textContent = "삭제 확인";
        msg.className = "msg error";
        msg.textContent = `'${selected.name}' (${selected.code})을(를) 삭제합니다. 삭제하면 되돌릴 수 없습니다. 계속하려면 "삭제 확인"을 한 번 더 누르세요.`;
        // 잠시 뒤에도 누르지 않으면 취소합니다
        delTimer = setTimeout(() => {
          disarmDelete();
          msg.textContent = "";
        }, 8000);
        return;
      }
      const target = selected;
      disarmDelete();
      try {
        await api("DELETE", `/${cfg.api}/${target.id}`);
        await load();
        clear();
        msg.className = "msg ok";
        msg.textContent = "삭제되었습니다.";
      } catch (e) {
        msg.className = "msg error";
        msg.textContent = e.message;
      }
    }
    const delBtn = el("button", { class: "btn danger", onclick: removeSelected, text: "삭제" });
    delBtn.hidden = true;
    function showTab(t) {
      for (const name of tabNames) panels[String(name)].hidden = name !== t;
      tabBar.querySelectorAll("button").forEach((b) => b.classList.toggle("on", b.dataset.tab === t));
    }
    const tabBar = el(
      "div",
      { class: "toolbar" },
      cfg.tabs ? cfg.tabs.map((t) => el("button", { class: "chip", "data-tab": t, onclick: () => showTab(t), text: t })) : null
    );

    view.replaceChildren(
      el(
        "div",
        { class: "toolbar" },
        search,
        cfg.activeFilter ? el("label", {}, showInactive, " 사용중단포함") : null,
        el("button", { class: "btn", onclick: exportXlsx, text: "엑셀 내려받기" })
      ),
      formTitle,
      el(
        "div",
        { class: "card" },
        cfg.tabs ? tabBar : null,
        tabNames.map((t) => panels[String(t)]),
        el(
          "div",
          { class: "actions" },
          msg,
          delBtn,
          el("button", { class: "btn", onclick: clear, text: "신규(초기화)" }),
          el("button", { class: "btn primary", onclick: save, text: "저장" })
        )
      ),
      el("h3", { text: `${cfg.title} 목록 (행을 누르면 수정)` }),
      el("div", { class: "list-head" }, el("div", { class: "list-left" }, pg.node)),
      el("div", { class: "table-wrap" }, table)
    );

    showTab(tabNames[0]);
    clear();
    await load();

  };
}

// ---------- 전표: 판매입력 / 구매입력 (신규 입력 + 최근 전표 클릭 시 수정/삭제) ----------
// 찾기 창 공통 틀 (이카운트 품목검색·거래처검색 모양): 빨간 제목줄, 검색칸과 Search(F3), 쪽 번호 줄, 표 줄을 누르면 고릅니다.
// find(검색어) 는 맞는 줄 목록, cells(줄) 는 표의 칸 글자 목록, onPick(줄, close) 는 고른 뒤 close(칸) 를 부릅니다.
function openPickerPopup({ title, placeholder, headers, numeric = [], find, cells, onPick, preset = "", returnTo = null, emptyText = "조건에 맞는 자료가 없습니다." }) {
  if (document.querySelector(".modal-overlay")) return;
  const keyword = el("input", { type: "text", placeholder, value: preset });
  const tableBody = el("tbody");
  const overlay = el("div", { class: "modal-overlay" });
  let found = [];
  const pagerCtl = pager(() => paintRows());
  const close = (focusTo = returnTo) => {
    document.removeEventListener("keydown", onKey, true);
    overlay.remove();
    if (focusTo) focusTo.focus();
  };

  // 찾은 줄을 현재 쪽만큼 그립니다 (선택 칸에 전체 순번)
  function paintRows() {
    const shown = pagerCtl.slice(found);
    tableBody.replaceChildren(
      ...(shown.length
        ? shown.map((row) =>
            el(
              "tr",
              { onclick: () => onPick(row, close) },
              el("td", { class: "rownum", text: String(found.indexOf(row) + 1) }),
              ...cells(row).map((c, idx) => {
                const cell = typeof c === "object" ? c : { text: c };
                const cls = [numeric.includes(idx) ? "num" : "", cell.cls || ""].join(" ").trim();
                return el("td", { class: cls, text: cell.text ?? "" });
              })
            )
          )
        : [el("tr", {}, el("td", { class: "empty", colspan: headers.length + 1, text: found.length ? "" : emptyText }))])
    );
  }

  function search() {
    const term = keyword.value.trim();
    if (!term) {
      found = [];
      pagerCtl.setTotal(0);
      tableBody.replaceChildren(el("tr", {}, el("td", { class: "empty", colspan: headers.length + 1, text: "검색어를 입력한 뒤 Enter 를 누르세요." })));
      return;
    }
    found = find(term.toUpperCase());
    pagerCtl.setTotal(found.length);
    paintRows();
  }

  function onKey(e) {
    if (e.key === "Escape") {
      e.preventDefault();
      close();
    } else if (e.key === "F3") {
      e.preventDefault();
      search();
    }
  }
  keyword.addEventListener("keydown", (e) => {
    if (e.key === "Enter") {
      e.preventDefault();
      search();
    }
  });
  overlay.addEventListener("click", (e) => {
    if (e.target === overlay) close();
  });
  document.addEventListener("keydown", onKey, true);
  overlay.append(
    el(
      "div",
      { class: "modal modal-item" },
      el(
        "div",
        { class: "modal-head" },
        el("span", { text: title }),
        el("button", { type: "button", text: "✕", onclick: () => close() })
      ),
      el(
        "div",
        { class: "modal-search" },
        keyword,
        el("button", { class: "btn primary", type: "button", text: "Search(F3)", onclick: search })
      ),
      el("div", { class: "modal-pager" }, pagerCtl.node),
      el(
        "div",
        { class: "modal-body" },
        el(
          "table",
          { class: "grid", "data-no-sort": "" },
          el(
            "thead",
            {},
            el(
              "tr",
              {},
              ["선택", ...headers].map((h, idx) => el("th", { class: idx === 0 ? "rownum" : numeric.includes(idx - 1) ? "num" : "", text: h }))
            )
          ),
          tableBody
        )
      ),
      el("div", { class: "modal-foot" }, el("button", { class: "btn", type: "button", text: "닫기", onclick: () => close() }))
    )
  );
  document.body.append(overlay);
  tableBody.replaceChildren(el("tr", {}, el("td", { class: "empty", colspan: headers.length + 1, text: "검색 후 이용 바랍니다." })));
  keyword.focus();
  keyword.select();
}

function documentPage(cfg) {
  return async function (view) {
    setTitle(cfg.title);
    const [items, partners] = await Promise.all([api("GET", "/items"), api("GET", "/partners")]);
    const partnerOptions = partners.filter((p) => p.kind.includes(cfg.partnerKind));

    // ---------- 주문서 첨부 사진 (업체 발주서 등): 파일을 고르거나 붙여넣고(⌘V), 저장할 때 함께 보냅니다 ----------
    const PHOTO_MAX_BYTES = 10 * 1024 * 1024;
    const PHOTO_MAX_COUNT = 20;
    let pendingPhotos = []; // { name, mime, dataUrl } 아직 저장하지 않은 사진
    let savedPhotos = []; // { id, name, mime, size } 이미 저장된 사진 (주문서를 열었을 때)
    const photoStrip = el("div", { class: "photo-strip" });
    const photoFile = el("input", { type: "file", accept: "image/png,image/jpeg,image/gif,image/webp", multiple: true });
    photoFile.hidden = true;
    photoFile.addEventListener("change", (e) => {
      addPhotoFiles(e.target.files);
      e.target.value = "";
    });
    const photoBox = cfg.orderFields
      ? el(
          "div",
          { class: "card photo-box" },
          el(
            "div",
            { class: "photo-head" },
            el("strong", { text: "첨부 사진 (업체 발주서 등)" }),
            el("button", { class: "btn small", type: "button", text: "사진 추가", onclick: () => photoFile.click() }),
            el("span", { class: "photo-hint", text: "파일을 고르거나, 발주서 화면을 복사한 뒤 여기에서 ⌘V(Ctrl+V)로 붙여넣으세요" }),
            photoFile
          ),
          photoStrip
        )
      : null;
    function photoMsg(text) {
      msg.className = "msg error";
      msg.textContent = text;
    }
    function readPhotoFile(file) {
      return new Promise((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = () => resolve(reader.result);
        reader.onerror = () => reject(reader.error);
        reader.readAsDataURL(file);
      });
    }
    async function addPhotoFiles(files) {
      for (const file of [...files]) {
        if (!file.type.startsWith("image/")) {
          photoMsg("사진 파일만 붙일 수 있습니다.");
          continue;
        }
        if (file.size > PHOTO_MAX_BYTES) {
          photoMsg(`${file.name || "사진"}은(는) 10MB를 넘어 붙일 수 없습니다.`);
          continue;
        }
        if (pendingPhotos.length + savedPhotos.length >= PHOTO_MAX_COUNT) {
          photoMsg(`사진은 주문서 한 건에 ${PHOTO_MAX_COUNT}장까지 붙일 수 있습니다.`);
          break;
        }
        const dataUrl = await readPhotoFile(file);
        const ext = (file.type.split("/")[1] || "png").replace("jpeg", "jpg");
        pendingPhotos.push({ name: file.name || `붙여넣은 사진 ${pendingPhotos.length + 1}.${ext}`, mime: file.type, dataUrl });
      }
      paintPhotos();
    }
    function savedRemoveButton(p) {
      let armed = false;
      let timer = null;
      const btn = el("button", { class: "btn small danger", type: "button", text: "삭제" });
      btn.addEventListener("click", async () => {
        if (!armed) {
          armed = true;
          btn.textContent = "한 번 더";
          timer = setTimeout(() => {
            armed = false;
            btn.textContent = "삭제";
          }, 4000);
          return;
        }
        clearTimeout(timer);
        try {
          await api("DELETE", `/order-attachments/${p.id}`);
          savedPhotos = savedPhotos.filter((x) => x.id !== p.id);
          paintPhotos();
        } catch (e) {
          photoMsg(e.message);
        }
      });
      return btn;
    }
    // 오른쪽 "발주서 보기" 패널: 입력하면서 선택한 사진을 항상 옆에 둡니다
    let viewIndex = 0;
    let zoomed = false;
    const panelImg = el("img", { alt: "" });
    const panelName = el("span", { class: "photo-panel-name" });
    const panelCount = el("span", { class: "photo-panel-count" });
    const panelZoom = el("button", {
      class: "btn small",
      type: "button",
      text: "원본 크기",
      onclick: () => {
        zoomed = !zoomed;
        paintViewer();
      },
    });
    const panelStage = el("div", { class: "photo-stage" }, panelImg);
    const panelEmpty = el("div", { class: "photo-empty", text: "사진을 붙이면 여기에서 입력한 내용과 나란히 볼 수 있습니다." });
    const photoPanel = el(
      "aside",
      { class: "photo-panel card" },
      el(
        "div",
        { class: "photo-panel-head" },
        el("strong", { text: "발주서 보기" }),
        el("span", { class: "spacer" }),
        el("button", { class: "btn small", type: "button", text: "◀", onclick: () => stepViewer(-1) }),
        panelCount,
        el("button", { class: "btn small", type: "button", text: "▶", onclick: () => stepViewer(1) }),
        panelZoom
      ),
      panelName,
      panelStage,
      panelEmpty
    );
    function allPhotoViews() {
      return [
        ...savedPhotos.map((p) => ({ src: `/api/order-attachments/${p.id}`, name: p.name })),
        ...pendingPhotos.map((p) => ({ src: p.dataUrl, name: p.name })),
      ];
    }
    function paintViewer() {
      const list = allPhotoViews();
      if (viewIndex >= list.length) viewIndex = Math.max(0, list.length - 1);
      const cur = list[viewIndex];
      panelEmpty.hidden = list.length > 0;
      panelStage.hidden = list.length === 0;
      panelName.hidden = list.length === 0;
      panelZoom.hidden = list.length === 0;
      panelCount.textContent = list.length ? `${viewIndex + 1} / ${list.length}` : "";
      panelImg.src = cur ? cur.src : "";
      panelName.textContent = cur ? cur.name : "";
      panelStage.classList.toggle("zoomed", zoomed);
    }
    function stepViewer(d) {
      const n = allPhotoViews().length;
      if (!n) return;
      viewIndex = (viewIndex + d + n) % n;
      paintViewer();
    }
    function showPhoto(i) {
      viewIndex = i;
      paintViewer();
    }
    function photoThumb(src, name, action, index) {
      return el(
        "div",
        { class: "photo-thumb" },
        el("img", { src, alt: name, title: "눌러서 오른쪽에서 보기", onclick: () => showPhoto(index) }),
        el("span", { class: "photo-name", title: name, text: name }),
        action
      );
    }
    function paintPhotos() {
      photoStrip.replaceChildren(
        ...savedPhotos.map((p, i) => photoThumb(`/api/order-attachments/${p.id}`, p.name, savedRemoveButton(p), i)),
        ...pendingPhotos.map((p, i) =>
          photoThumb(
            p.dataUrl,
            p.name,
            el("button", {
              class: "btn small",
              type: "button",
              text: "빼기",
              onclick: () => {
                pendingPhotos.splice(i, 1);
                paintPhotos();
              },
            }),
            savedPhotos.length + i
          )
        )
      );
      paintViewer();
    }
    // 주문서 화면에서만 붙여넣기를 받습니다 (다른 화면으로 가면 이 처리는 스스로 해제됩니다)
    if (cfg.orderFields) {
      const onPaste = (e) => {
        if (!view.isConnected) {
          document.removeEventListener("paste", onPaste);
          return;
        }
        if (document.querySelector(".modal-overlay")) return;
        const files = [...(e.clipboardData?.items || [])]
          .filter((i) => i.kind === "file" && i.type.startsWith("image/"))
          .map((i) => i.getAsFile())
          .filter(Boolean);
        if (!files.length) return;
        e.preventDefault();
        addPhotoFiles(files);
      };
      document.addEventListener("paste", onPaste);
    }

    const formTitle = el("span", { class: "doc-tab on", text: cfg.title });
    const dateInput = el("input", { type: "date", value: today() });
    // 주문서는 거래처와 품목을 직접 입력합니다 (코드 또는 이름). 목록은 자동완성용입니다.
    // 주문서·판매입력은 거래처와 품목을 직접 입력합니다. 주문서만 현장 정보와 줄별 비고가 있습니다.
    const typedItems = Boolean(cfg.typed || cfg.orderFields);
    const orderNotes = Boolean(cfg.orderFields);
    // 위쪽 항목 (납기일자·담당자·현장 정보): 주문서와 판매입력이 같이 씁니다
    const headerFields = Boolean(cfg.orderFields || cfg.headerFields);
    // 이카운트식 판매입력 줄: 품목코드·단위·합계 칸, 표 안의 합계 줄, 3줄로 시작, 찾기(F3)
    const ecount = Boolean(cfg.ecountGrid);
    // 일자 옆에 보이는 전표번호 (저장 전에는 "자동")
    const docNoEl = el("span", { class: "doc-no", text: "자동" });
    const partnerLabelOf = (p) => `${p.name} (${p.code})`;
    const partnerSel = typedItems
      ? el("input", { type: "text", placeholder: "거래처코드 또는 거래처명", autocomplete: "off" })
      : el("select", {}, [
          el("option", { value: "", text: "-- 거래처 선택 --" }),
          ...partnerOptions.map((p) => el("option", { value: p.id, text: partnerLabelOf(p) })),
        ]);
    const memoInput = el("input", { type: "text", placeholder: "적요" });
    // 주문서 전용 입력: 납기일자, 담당자
    const dueInput = el("input", { type: "date" });
    const managerInput = el("input", { type: "text", placeholder: "담당자" });
    // 현장 정보: 거래처를 고르면 거래처등록 값으로 채우고, 이후에는 직접 고칠 수 있습니다
    const siteNameInput = el("input", { type: "text", placeholder: "업체명 및 현장" });
    const sitePlaceInput = el("input", { type: "text", placeholder: "현장 납품장소" });
    const siteManagerInput = el("input", { type: "text", placeholder: "현장 담당자" });
    const sitePhoneInput = el("input", { type: "text", placeholder: "연락처" });
    // 출하창고 (판매입력): 창고 기준정보에서 고릅니다. 저장된 전표를 열면 그 창고가 맞춰집니다.
    let warehouseWanted = "";
    const warehouseSel = cfg.warehouseField ? el("select", {}) : null;
    const setWarehouse = (id) => {
      warehouseWanted = id ? String(id) : "";
      if (warehouseSel) warehouseSel.value = warehouseWanted;
    };
    if (warehouseSel) {
      api("GET", "/warehouses")
        .then((list) => {
          warehouseSel.replaceChildren(
            el("option", { value: "", text: "-- 선택 --" }),
            ...list.map((w) => el("option", { value: String(w.id), text: w.name }))
          );
          warehouseSel.value = warehouseWanted;
        })
        .catch(() => {});
    }
    const itemListId = `item-list-${cfg.api}`;
    // 칸에 보이고 복사되는 품목 글자: 품목명만 씁니다. 규격은 옆의 규격 칸에 있고, 코드는 넣지 않습니다.
    const itemLabel = (i) => i.name;
    // 자동완성 목록: 품목명
    const itemList = typedItems
      ? el(
          "datalist",
          { id: itemListId },
          items.map((i) => el("option", { value: itemLabel(i) }))
        )
      : null;
    // 거래처 입력 칸 아래에 뜨는 목록: 입력한 글자로 거래처등록 전체에서 찾습니다
    const partnerSuggest = el("div", { class: "suggest", hidden: true });
    const partnerBox = typedItems ? el("div", { class: "suggest-wrap" }, partnerSel, partnerSuggest) : partnerSel;

    // 입력한 글자와 맞는 품목을 찾습니다: 코드, 품목명, 또는 "품목명 (코드)" 형식
    function findItem(text) {
      const v = String(text || "").trim();
      if (!v) return null;
      const upper = v.toUpperCase();
      return (
        items.find(
          (i) => i.code.toUpperCase() === upper || i.name === v || itemLabel(i) === v || `${i.name} (${i.code})` === v
        ) || null
      );
    }

    // 줄의 품목: 골라 둔 품목(id)이 아직 칸의 글자와 같으면 그 품목, 아니면 글자로 찾습니다
    function lineItem(line) {
      const text = line.itemInput.value.trim();
      const kept = line.itemId ? items.find((i) => i.id === line.itemId) : null;
      if (kept && itemLabel(kept) === text) return kept;
      return findItem(text);
    }

    // 입력한 글자와 맞는 거래처를 찾습니다 (전체 거래처에서 찾아 구분과 상관없이 불러옵니다)
    function findPartner(text) {
      const v = String(text || "").trim();
      if (!v) return null;
      const upper = v.toUpperCase();
      return partners.find((p) => p.code.toUpperCase() === upper || p.name === v || partnerLabelOf(p) === v) || null;
    }

    // 거래처 칸의 값 → 거래처 id (직접 입력이면 글자로 찾고, 아니면 드롭다운 값)
    function selectedPartnerId() {
      if (!typedItems) return partnerSel.value;
      const p = findPartner(partnerSel.value);
      return p ? p.id : "";
    }
    function setPartnerValue(id) {
      if (!typedItems) {
        partnerSel.value = String(id);
        return;
      }
      const p = partners.find((x) => x.id === Number(id));
      partnerSel.value = p ? partnerLabelOf(p) : "";
    }

    // 거래처등록의 값으로 현장 정보 4칸을 채웁니다 (건설사명·주소·담당자·전화)
    function fillSiteFromPartner() {
      const p = findPartner(partnerSel.value);
      partnerSel.classList.toggle("invalid", Boolean(partnerSel.value.trim()) && !p);
      siteNameInput.value = p ? p.building || "" : "";
      sitePlaceInput.value = p ? p.address || "" : "";
      siteManagerInput.value = p ? p.contact || "" : "";
      sitePhoneInput.value = p ? p.phone || p.mobile || "" : "";
    }
    if (headerFields) {
      partnerSel.addEventListener("change", fillSiteFromPartner);
    }

    // 거래처 자동 불러오기: 코드·거래처명·현장명 일부만 쳐도 거래처등록에서 찾아 보여 줍니다.
    // 정확히 맞는 것이 위에, 같은 구분(매출/매입)의 거래처가 먼저 나옵니다.
    let suggestItems = [];
    let suggestIdx = -1;
    function suggestRank(p, v) {
      const name = p.name.toLowerCase();
      const code = p.code.toLowerCase();
      if (code === v || name === v) return 0;
      if (code.startsWith(v) || name.startsWith(v)) return 1;
      return 2;
    }
    function findSuggestions(text) {
      const v = text.trim().toLowerCase();
      if (!v) return [];
      return partners
        .filter((p) => {
          const hay = [p.name, p.code, p.building || ""].join(" ").toLowerCase();
          return hay.includes(v);
        })
        .sort(
          (a, b) =>
            suggestRank(a, v) - suggestRank(b, v) ||
            Number(!b.kind.includes(cfg.partnerKind)) - Number(!a.kind.includes(cfg.partnerKind)) ||
            a.name.localeCompare(b.name)
        )
        .slice(0, 20);
    }
    function paintSuggest() {
      const hasText = Boolean(partnerSel.value.trim());
      partnerSuggest.hidden = !hasText;
      if (!hasText) return;
      if (!suggestItems.length) {
        partnerSuggest.replaceChildren(
          el("div", { class: "suggest-empty", text: "일치하는 거래처가 없습니다. 거래처등록에서 먼저 등록하세요." })
        );
        return;
      }
      partnerSuggest.replaceChildren(
        ...suggestItems.map((p, i) =>
          el(
            "div",
            {
              class: i === suggestIdx ? "suggest-item on" : "suggest-item",
              onmousedown: (e) => {
                e.preventDefault(); // 칸의 포커스를 그대로 둡니다
                pickPartner(p);
              },
            },
            el("b", { text: p.name }),
            el("span", { class: "sub", text: `${p.code} · ${p.kind}${p.building ? " · " + p.building : ""}` })
          )
        )
      );
    }
    function refreshSuggest() {
      suggestItems = findSuggestions(partnerSel.value);
      suggestIdx = suggestItems.length ? 0 : -1;
      paintSuggest();
    }
    function pickPartner(p) {
      partnerSel.value = partnerLabelOf(p);
      partnerSuggest.hidden = true;
      suggestIdx = -1;
      fillSiteFromPartner();
    }
    if (typedItems) {
      partnerSel.addEventListener("input", refreshSuggest);
      partnerSel.addEventListener("focus", refreshSuggest);
      partnerSel.addEventListener("keydown", (e) => {
        const open = !partnerSuggest.hidden && suggestItems.length > 0;
        if (e.key === "ArrowDown" && open) {
          e.preventDefault();
          suggestIdx = (suggestIdx + 1) % suggestItems.length;
          paintSuggest();
        } else if (e.key === "ArrowUp" && open) {
          e.preventDefault();
          suggestIdx = (suggestIdx - 1 + suggestItems.length) % suggestItems.length;
          paintSuggest();
        } else if (e.key === "Enter") {
          if (open && suggestIdx >= 0) {
            e.preventDefault();
            pickPartner(suggestItems[suggestIdx]);
          } else if (findPartner(partnerSel.value)) {
            fillSiteFromPartner();
          }
        } else if (e.key === "Escape") {
          partnerSuggest.hidden = true;
        }
      });
      partnerSel.addEventListener("blur", () => {
        setTimeout(() => {
          partnerSuggest.hidden = true;
        }, 150);
      });
    }
    const qtyEl = el("span", { class: "total", text: "0" });
    const supplyEl = el("span", { class: "total", text: "0" });
    const vatEl = el("span", { class: "total", text: "0" });
    const totalEl = el("span", { class: "total", text: "0" });
    const msg = el("div", { class: "msg" });
    const lineBody = el("tbody");
    const listBody = el("tbody");
    const saveBtn = el("button", { class: "btn primary", onclick: save, text: typedItems ? "저장(F2)" : "저장" });
    const deleteBtn = el("button", { class: "btn danger", onclick: removeDocument, text: "전표 삭제" });
    // 저장된 전표를 명세서 양식으로 인쇄합니다 (cfg.printForm 이 있는 판매·구매·발주)
    const printBtn = el("button", { class: "btn", onclick: printDocument, text: "인쇄" });
    printBtn.hidden = true;
    deleteBtn.hidden = true;
    // 주문서 전용: 외주구매 품목을 구매 전표로 전환 (공급처를 고른 뒤 누릅니다)
    const purchaseSel = el("select", {}, [
      el("option", { value: "", text: "-- 공급처 선택 --" }),
      ...partners
        .filter((p) => p.kind.includes("매입"))
        .map((p) => el("option", { value: p.id, text: `${p.name} (${p.code})` })),
    ]);
    const purchaseBtn = el("button", { class: "btn", onclick: convertPurchase, text: "구매 전환" });
    // 외주구매 줄마다 필요 수량과 현재고를 보여 줍니다 (재고가 모자란 만큼만 구매합니다)
    const stockInfo = el("span", { class: "msg" });
    stockInfo.hidden = true;
    purchaseSel.hidden = true;
    purchaseBtn.hidden = true;
    // 주문서 전용: 판매 전표로 전환 (cfg.convertLabel 이 있을 때만 사용)
    const convertDate = el("input", { type: "date", value: today() });
    const convertBtn = el("button", { class: "btn", onclick: convertOrder, text: cfg.convertLabel || "" });
    convertBtn.hidden = true;
    convertDate.hidden = true;

    let lines = [];
    let sourceOrderIds = []; // 판매입력에서 불러온 주문서 번호 (저장하면 그 주문서를 전환된 것으로 기록)
    let editingId = null; // 수정 중인 전표 id (null 이면 신규 입력)
    let editingNo = "";
    let armedId = null; // 삭제 확인 1차 클릭 상태

    // 과세 품목만 부가세를 붙입니다 (줄마다 반올림). 단가는 공급가액 기준입니다.
    // 줄에 지금 선택된 품목 (직접 입력이면 글자로 찾고, 아니면 드롭다운 값)
    function pickedItem(line) {
      return typedItems ? lineItem(line) : items.find((i) => String(i.id) === line.itemSel.value) || null;
    }

    function taxOf(line, amount) {
      const item = pickedItem(line);
      return item && item.tax_type === "과세" ? Math.floor(amount * VAT_RATE + 0.5) : 0;
    }

    function recalc() {
      let supply = 0;
      let vat = 0;
      let qty = 0;
      for (const ln of lines) {
        const amount = (Number(ln.qty.value) || 0) * (Number(ln.price.value) || 0);
        const tax = taxOf(ln, amount);
        const it = typedItems || ecount ? pickedItem(ln) : null;
        if (ln.specEl) ln.specEl.textContent = it ? it.spec || "" : "";
        if (ecount) {
          ln.codeEl.textContent = it ? it.code : "";
          ln.unitEl.textContent = it ? it.unit || "" : "";
          ln.totalEl.textContent = fmt(amount + tax);
        }
        ln.amountEl.textContent = fmt(amount);
        ln.vatEl.textContent = fmt(tax);
        supply += amount;
        vat += tax;
        qty += Number(ln.qty.value) || 0;
      }
      qtyEl.textContent = fmt(qty);
      supplyEl.textContent = fmt(supply);
      vatEl.textContent = fmt(vat);
      totalEl.textContent = fmt(supply + vat);
    }

    // 줄 하나의 행을 시작합니다: 이카운트식은 3줄, 나머지는 1줄
    function startRows() {
      for (let i = 0; i < (ecount ? 3 : 1); i++) addLine();
    }

    // 찾기(F3)가 가리킬 줄: 품목 칸에 커서가 있는 줄, 없으면 마지막 줄
    function activeLine() {
      const focused = lines.find((l) => l.itemInput && l.itemInput === document.activeElement);
      if (focused) return focused;
      if (!lines.length) addLine();
      return lines[lines.length - 1];
    }

    function onItemPick(line) {
      const item = pickedItem(line);
      if (item) line.price.value = String(item[cfg.priceKey] ?? 0);
      recalc();
    }

    // 직접 입력: 글자가 품목과 정확히 맞으면 단가를 채웁니다 (입력 중에도, 떠날 때도 확인)
    function onItemType(line, final) {
      const item = lineItem(line);
      line.itemId = item ? item.id : null;
      if (item) {
        line.price.value = String(item[cfg.priceKey] ?? 0);
        line.itemInput.classList.remove("invalid");
      } else if (final && line.itemInput.value.trim()) {
        line.itemInput.classList.add("invalid");
      }
      recalc();
    }

    function renumberLines() {
      lines.forEach((l, i) => (l.noEl.textContent = String(i + 1)));
    }

    function removeLine(line) {
      lines = lines.filter((l) => l !== line);
      line.row.remove();
      renumberLines();
      recalc();
    }

    // 품목검색 창: 품목 칸의 "검색" 버튼, 빈 칸 클릭, 찾기(F3)로 엽니다. 고른 품목을 그 줄에 넣습니다.
    function openItemSearch(line) {
      openPickerPopup({
        title: "품목검색",
        placeholder: "품목코드 · 품목명 · 규격 입력 후 [Enter]",
        headers: ["품목코드", "품목명[규격]", "분류", "단위", cfg.priceKey === "purchase_price" ? "구매단가" : "판매단가"],
        numeric: [4],
        preset: line.itemInput.value.trim(),
        returnTo: line.itemInput,
        find: (term) =>
          items.filter((i) => [i.code, i.name, i.spec].some((v) => String(v || "").toUpperCase().includes(term))),
        cells: (i) => [{ text: i.code, cls: "code" }, i.spec ? `${i.name} [${i.spec}]` : i.name, i.category || "", i.unit || "", fmt(i[cfg.priceKey])],
        onPick: (i, close) => {
          line.itemInput.value = itemLabel(i);
          line.itemId = i.id;
          line.itemInput.classList.remove("invalid");
          onItemType(line, true);
          close(line.qty);
        },
      });
    }

    // 불러오기 창 (판매입력의 "주문"·"구매"): 기간과 검색어로 찾고, 전표를 체크해 "불러오기"를 누르면
    // 그 전표들의 품목 줄을 판매 줄로 옮깁니다. 거래처가 같은 전표만 함께 불러옵니다.
    // 주문서로 불러온 판매는 저장할 때 그 주문서를 전환된 것으로 기록합니다.
    // 이전 주문서 불러오기 (주문서입력): 이카운트 '주문서검색창(현황)'처럼 주문서 줄 단위로 찾아 고릅니다.
    // 줄 번호 칸을 누르면 선택, 줄을 더블클릭하면 그 줄을 바로 넣고 창은 그대로 둡니다. [불러오기]는 고른 줄을 한꺼번에 넣습니다.
    // 불러온 줄은 복사만 합니다: 원래 주문서와 연결하지 않아서 저장하면 새 주문서가 됩니다.
    function openOrderLinePopup() {
      if (document.querySelector(".modal-overlay")) return;
      if (editingId) {
        msg.className = "msg error";
        msg.textContent = "저장된 전표를 고치는 중에는 불러올 수 없습니다. 신규로 작성하세요.";
        return;
      }
      const sixMonthsAgo = new Date();
      sixMonthsAgo.setMonth(sixMonthsAgo.getMonth() - 6);
      const fromIn = el("input", { type: "date", value: ymdOf(sixMonthsAgo) });
      const toIn = el("input", { type: "date", value: today() });
      const keyword = el("input", { type: "text", placeholder: "거래처 · 품목 · 전표번호 입력 후 [Enter]" });
      const popMsg = el("div", { class: "msg" });
      const countEl = el("span", { class: "count-note" });
      const tableBody = el("tbody");
      const overlay = el("div", { class: "modal-overlay" });
      const picked = new Map(); // 줄 id -> 줄
      let found = [];
      let headerApplied = false; // 이 창에서 처음 넣을 때만 거래처·담당자·현장을 옮깁니다
      const pagerCtl = pager(() => paintRows());
      const close = () => {
        document.removeEventListener("keydown", onKey, true);
        overlay.remove();
      };

      function togglePick(r) {
        if (picked.has(r.id)) picked.delete(r.id);
        else picked.set(r.id, r);
        countEl.textContent = `${picked.size}줄 선택`;
        paintRows();
      }

      // 목록을 현재 쪽만큼 그립니다 (선택된 줄은 강조)
      function paintRows() {
        const shown = pagerCtl.slice(found);
        tableBody.replaceChildren(
          ...(shown.length
            ? shown.map((r) =>
                el(
                  "tr",
                  { class: picked.has(r.id) ? "picked" : "", ondblclick: () => loadLines([r]) },
                  el("td", { class: "rownum", onclick: (e) => { e.stopPropagation(); togglePick(r); }, text: String(found.indexOf(r) + 1) }),
                  el("td", { class: "doc-link", text: `${r.date} · ${r.doc_no}` }),
                  el("td", { text: r.item_spec ? `${r.item_name}(${r.item_spec})` : r.item_name }),
                  el("td", { class: "num", text: fmt(r.qty) }),
                  el("td", { class: "num", text: fmt(r.unit_price) }),
                  el("td", { class: "num", text: fmt(r.amount) }),
                  el("td", { text: r.partner_name }),
                  el("td", { text: r.note || "" })
                )
              )
            : [el("tr", {}, el("td", { class: "empty", colspan: 8, text: "조건에 맞는 주문서 줄이 없습니다." }))])
        );
      }

      async function search() {
        popMsg.className = "msg";
        popMsg.textContent = "";
        const q = new URLSearchParams({ from: fromIn.value, to: toIn.value, q: keyword.value.trim() });
        try {
          found = await api("GET", `/order-lines?${q}`);
        } catch (e) {
          popMsg.className = "msg error";
          popMsg.textContent = e.message;
          return;
        }
        pagerCtl.setTotal(found.length);
        paintRows();
      }

      // 줄들을 주문서 입력 줄로 옮깁니다. 같은 거래처의 줄만 함께 넣을 수 있습니다. 성공하면 true.
      function loadLines(rows) {
        const fail = (text) => {
          popMsg.className = "msg error";
          popMsg.textContent = text;
          return false;
        };
        if (!rows.length) return fail("불러올 줄을 고르세요. 줄 번호를 누르면 선택됩니다.");
        const partnerIds = new Set(rows.map((r) => r.partner_id));
        const current = selectedPartnerId();
        if (partnerIds.size > 1 || (current && !partnerIds.has(current))) {
          return fail("거래처가 다른 줄은 함께 불러올 수 없습니다. 같은 거래처끼리 고르세요.");
        }
        if (!headerApplied) {
          const first = rows[0];
          const partner = partners.find((p) => p.id === first.partner_id);
          if (partner) pickPartner(partner);
          memoInput.value = first.memo || "";
          // 납기일자는 옛 날짜가 그대로 남지 않게 비웁니다
          dueInput.value = "";
          managerInput.value = first.manager || "";
          siteNameInput.value = first.site_name || "";
          sitePlaceInput.value = first.site_place || "";
          siteManagerInput.value = first.site_manager || "";
          sitePhoneInput.value = first.site_phone || "";
          lines.filter((l) => !l.itemInput.value.trim()).forEach((l) => removeLine(l));
          headerApplied = true;
        }
        for (const r of rows) {
          addLine({ item_id: r.item_id, qty: r.qty, unit_price: r.unit_price, note: r.note, note2: r.note2 });
        }
        msg.className = "msg ok";
        msg.textContent = `이전 주문서 줄 ${rows.length}건을 불러왔습니다. 저장하면 새 주문서가 됩니다.`;
        return true;
      }

      function loadPicked() {
        if (loadLines(found.filter((r) => picked.has(r.id)))) close();
      }

      function onKey(e) {
        if (e.key === "Escape") {
          e.preventDefault();
          close();
        } else if (e.key === "F3") {
          e.preventDefault();
          search();
        }
      }
      keyword.addEventListener("keydown", (e) => {
        if (e.key === "Enter") {
          e.preventDefault();
          search();
        }
      });
      overlay.addEventListener("click", (e) => {
        if (e.target === overlay) close();
      });
      document.addEventListener("keydown", onKey, true);
      overlay.append(
        el(
          "div",
          { class: "modal modal-item" },
          el(
            "div",
            { class: "modal-head" },
            el("span", { text: "주문서검색창(현황)" }),
            el("button", { type: "button", text: "✕", onclick: close })
          ),
          el(
            "div",
            { class: "modal-search" },
            fromIn,
            el("span", { text: "~" }),
            toIn,
            keyword,
            el("button", { class: "btn primary", type: "button", text: "Search(F3)", onclick: search })
          ),
          el("div", { class: "modal-pager" }, pagerCtl.node, countEl),
          el(
            "div",
            { class: "modal-body" },
            el(
              "table",
              { class: "grid", "data-no-sort": "" },
              el(
                "thead",
                {},
                el(
                  "tr",
                  {},
                  ["선택", "일자-No.", "품목명(규격)", "수량", "단가", "공급가액", "거래처명", "적요"].map((h, idx) =>
                    el("th", { class: idx === 0 ? "rownum" : idx >= 3 && idx <= 5 ? "num" : "", text: h })
                  )
                )
              ),
              tableBody
            )
          ),
          popMsg,
          el(
            "div",
            { class: "modal-foot" },
            el("span", { class: "count-note", text: "줄 번호 누르기: 선택 · 더블클릭: 바로 불러오기" }),
            el("button", { class: "btn primary", type: "button", text: "불러오기", onclick: loadPicked }),
            el("button", { class: "btn", type: "button", text: "닫기", onclick: close })
          )
        )
      );
      document.body.append(overlay);
      search();
    }

    function openLoadPopup(kind) {
      if (document.querySelector(".modal-overlay")) return;
      const isOrder = kind === "order";
      const path = isOrder ? "orders" : "purchases";
      const docWord = isOrder ? "주문서" : "구매 전표";
      if (editingId) {
        msg.className = "msg error";
        msg.textContent = "저장된 전표를 고치는 중에는 불러올 수 없습니다. 신규로 작성하세요.";
        return;
      }
      const sixMonthsAgo = new Date();
      sixMonthsAgo.setMonth(sixMonthsAgo.getMonth() - 6);
      const fromIn = el("input", { type: "date", value: ymdOf(sixMonthsAgo) });
      const toIn = el("input", { type: "date", value: today() });
      const keyword = el("input", { type: "text", placeholder: "거래처 · 품목 · 전표번호 입력 후 [Enter]" });
      const popMsg = el("div", { class: "msg" });
      const countEl = el("span", { class: "count-note" });
      const tableBody = el("tbody");
      const overlay = el("div", { class: "modal-overlay" });
      const picked = new Map(); // 전표 번호 -> 목록 줄
      let found = [];
      const pagerCtl = pager(() => paintRows());
      const close = () => {
        document.removeEventListener("keydown", onKey, true);
        overlay.remove();
      };

      // 목록을 현재 쪽만큼 그립니다: 전환된 주문서는 흐리게 두고 고를 수 없습니다
      function paintRows() {
        const shown = pagerCtl.slice(found);
        tableBody.replaceChildren(
          ...(shown.length
            ? shown.map((r) => {
                const used = isOrder && Boolean(r.sale_no);
                const box = el("input", {
                  type: "checkbox",
                  onclick: (e) => e.stopPropagation(),
                  onchange: (e) => {
                    if (e.target.checked) picked.set(r.id, r);
                    else picked.delete(r.id);
                    countEl.textContent = `${picked.size}건 선택`;
                  },
                });
                box.checked = picked.has(r.id);
                box.disabled = used;
                return el(
                  "tr",
                  { class: used ? "used" : "", onclick: () => !used && box.click() },
                  el("td", { class: "chk" }, box),
                  el("td", { class: "doc-link", text: `${r.date} · ${r.doc_no}` }),
                  el("td", { text: r.partner_name }),
                  el("td", { text: r.line_count > 1 ? `${r.first_item} 외 ${r.line_count - 1}건` : r.first_item || "" }),
                  el("td", { class: "num", text: fmt(r.total) }),
                  el("td", { text: used ? `판매 ${r.sale_no} 전환됨` : isOrder ? r.status || "" : "" })
                );
              })
            : [el("tr", {}, el("td", { class: "empty", colspan: 6, text: `조건에 맞는 ${docWord}가 없습니다.` }))])
        );
      }

      async function search() {
        popMsg.className = "msg";
        popMsg.textContent = "";
        const q = new URLSearchParams({ from: fromIn.value, to: toIn.value, q: keyword.value.trim() });
        try {
          found = await api("GET", `/${path}?${q}`);
        } catch (e) {
          popMsg.className = "msg error";
          popMsg.textContent = e.message;
          return;
        }
        pagerCtl.setTotal(found.length);
        paintRows();
      }

      // 고른 전표들의 줄을 판매 줄로 옮깁니다. 칸이 빈 줄은 지우고, 그 뒤에 불러온 줄을 붙입니다.
      async function load() {
        if (!picked.size) {
          popMsg.className = "msg error";
          popMsg.textContent = `불러올 ${docWord}를 체크하세요.`;
          return;
        }
        let details;
        try {
          details = await Promise.all([...picked.keys()].map((id) => api("GET", `/${path}/${id}`)));
        } catch (e) {
          popMsg.className = "msg error";
          popMsg.textContent = e.message;
          return;
        }
        if (new Set(details.map((d) => d.partner_id)).size > 1) {
          popMsg.className = "msg error";
          popMsg.textContent = "거래처가 다른 전표는 함께 불러올 수 없습니다. 같은 거래처끼리 고르세요.";
          return;
        }
        if (isOrder && details.some((d) => d.sale_id)) {
          popMsg.className = "msg error";
          popMsg.textContent = "이미 판매 전표로 전환된 주문서는 불러올 수 없습니다.";
          return;
        }
        const partner = partners.find((p) => p.id === details[0].partner_id);
        if (partner) pickPartner(partner);
        if (isOrder && headerFields) {
          const first = details[0];
          dueInput.value = first.due_date || "";
          managerInput.value = first.manager || "";
          siteNameInput.value = first.site_name || "";
          sitePlaceInput.value = first.site_place || "";
          siteManagerInput.value = first.site_manager || "";
          sitePhoneInput.value = first.site_phone || "";
        }
        lines.filter((l) => !l.itemInput.value.trim()).forEach((l) => removeLine(l));
        for (const d of details) {
          for (const ln of d.lines) {
            addLine({ item_id: ln.item_id, qty: ln.qty, unit_price: ln.unit_price, note: ln.note, note2: ln.note2 });
          }
        }
        if (isOrder) sourceOrderIds = [...new Set([...sourceOrderIds, ...details.map((d) => d.id)])];
        close();
        msg.className = "msg ok";
        msg.textContent = `${docWord} ${details.length}건을 불러왔습니다.`;
      }

      function onKey(e) {
        if (e.key === "Escape") {
          e.preventDefault();
          close();
        } else if (e.key === "F3") {
          e.preventDefault();
          search();
        }
      }
      keyword.addEventListener("keydown", (e) => {
        if (e.key === "Enter") {
          e.preventDefault();
          search();
        }
      });
      overlay.addEventListener("click", (e) => {
        if (e.target === overlay) close();
      });
      document.addEventListener("keydown", onKey, true);
      overlay.append(
        el(
          "div",
          { class: "modal modal-item" },
          el(
            "div",
            { class: "modal-head" },
            el("span", { text: isOrder ? "주문 불러오기" : "구매 불러오기" }),
            el("button", { type: "button", text: "✕", onclick: close })
          ),
          el(
            "div",
            { class: "modal-search" },
            fromIn,
            el("span", { text: "~" }),
            toIn,
            keyword,
            el("button", { class: "btn primary", type: "button", text: "Search(F3)", onclick: search })
          ),
          el("div", { class: "modal-pager" }, pagerCtl.node, countEl),
          el(
            "div",
            { class: "modal-body" },
            el(
              "table",
              { class: "grid", "data-no-sort": "" },
              el(
                "thead",
                {},
                el(
                  "tr",
                  {},
                  ["선택", "일자-No.", "거래처명", "품목명(요약)", "합계", isOrder ? "진행상태" : ""].map((h, idx) =>
                    el("th", { class: idx === 4 ? "num" : idx === 0 ? "chk" : "", text: h })
                  )
                )
              ),
              tableBody
            )
          ),
          popMsg,
          el(
            "div",
            { class: "modal-foot" },
            el("button", { class: "btn primary", type: "button", text: "불러오기", onclick: load }),
            el("button", { class: "btn", type: "button", text: "닫기", onclick: close })
          )
        )
      );
      document.body.append(overlay);
      search();
      keyword.focus();
    }

    // 거래처검색 창: 거래처 칸의 "검색" 버튼으로 엽니다. 고른 거래처를 그 칸에 넣습니다.
    function openPartnerSearch() {
      openPickerPopup({
        title: "거래처검색",
        placeholder: "거래처코드 · 거래처명 · 전화 입력 후 [Enter]",
        headers: ["거래처코드", "거래처명", "구분", "전화", "대표자"],
        preset: partnerSel.value.trim(),
        returnTo: partnerSel,
        find: (term) =>
          partnerOptions.filter((p) => [p.code, p.name, p.phone, p.ceo].some((v) => String(v || "").toUpperCase().includes(term))),
        cells: (p) => [{ text: p.code, cls: "code" }, p.name, p.kind, p.phone || "", p.ceo || ""],
        onPick: (p, close) => {
          pickPartner(p);
          close(partnerSel);
        },
      });
    }

    // 엑셀이나 표에서 여러 줄을 복사해 품목 칸에 붙이면 줄마다 주문서 줄을 만듭니다.
    // 한 줄의 칸 순서: 품목(코드·품목명·"품목명 (코드)") | 수량 | 단가 | 비고 | 비고1 (뒤의 칸은 생략 가능)
    function pasteRows(line, text) {
      const rows = text
        .split(/\r?\n/)
        .map((r) => r.split("\t").map((c) => c.trim()))
        .filter((cells) => cells.some((c) => c));
      const notFound = [];
      rows.forEach((cells, idx) => {
        const item = findItem(cells[0]);
        if (!item) {
          notFound.push(cells[0]);
          return;
        }
        // 첫 줄은 지금 줄이 비어 있으면 그 줄에 넣고, 나머지는 새 줄로 넣습니다
        const reuse = idx === 0 && !line.itemInput.value.trim();
        if (!reuse) addLine();
        const target = reuse ? line : lines[lines.length - 1];
        target.itemInput.value = itemLabel(item);
        target.itemId = item.id;
        target.itemInput.classList.remove("invalid");
        onItemType(target, true);
        const qty = Number(String(cells[1] || "").replace(/,/g, ""));
        if (cells[1] && Number.isFinite(qty)) target.qty.value = String(qty);
        const price = Number(String(cells[2] || "").replace(/,/g, ""));
        if (cells[2] && Number.isFinite(price)) target.price.value = String(price);
        if (orderNotes) {
          target.noteInput.value = cells[3] || "";
          target.note2Input.value = cells[4] || "";
        }
      });
      recalc();
      if (notFound.length) {
        msg.className = "msg error";
        msg.textContent = `붙여넣은 품목을 찾을 수 없습니다: ${notFound.join(", ")}`;
      } else {
        msg.className = "msg ok";
        msg.textContent = `${rows.length}줄을 붙여넣었습니다.`;
      }
    }

    function addLine(init = {}) {
      const line = {};
      if (typedItems) {
        line.itemInput = el("input", {
          type: "text",
          list: itemListId,
          placeholder: "품목코드 또는 품목명",
          oninput: () => onItemType(line, false),
          onchange: () => onItemType(line, true),
          // Ctrl+Enter (Mac은 Cmd+Enter): 이 품목을 확인하고 다음 줄을 추가해 그 품목 칸으로 이동합니다
          onkeydown: (e) => {
            if (e.key !== "Enter" || !(e.ctrlKey || e.metaKey)) return;
            e.preventDefault();
            onItemType(line, true);
            if (line.itemInput.value.trim() && !lineItem(line)) return; // 맞지 않는 품목이면 줄을 더하지 않습니다
            addLine();
            lines[lines.length - 1].itemInput.focus();
          },
          onpaste: (e) => {
            const text = (e.clipboardData || window.clipboardData).getData("text/plain") || "";
            // 한 칸짜리 글자는 평소처럼 붙여넣고, 탭이나 줄바꿈이 있으면 줄로 나눕니다
            if (!/[\t\r\n]/.test(text.trim())) return;
            e.preventDefault();
            pasteRows(line, text);
          },
          onclick: () => {
            if (!line.itemInput.value.trim()) openItemSearch(line);
          },
        });
        line.viewBtn = el("button", {
          class: "btn small",
          type: "button",
          text: "검색",
          onclick: () => openItemSearch(line),
        });
      } else {
        line.itemSel = el("select", { onchange: () => onItemPick(line) }, [
          el("option", { value: "", text: "-- 품목 선택 --" }),
          ...items.map((i) => el("option", { value: i.id, text: `${i.name} (${i.code})` })),
        ]);
      }
      if (orderNotes) {
        line.noteInput = el("input", { type: "text" });
        line.note2Input = el("input", { type: "text" });
      }
      line.qty = el("input", { type: "number", min: "0", step: "any", value: "1", oninput: recalc });
      line.price = el("input", { type: "number", min: "0", step: "any", value: "0", oninput: recalc });
      line.amountEl = el("td", { class: "num", text: "0" });
      line.vatEl = el("td", { class: "num", text: "0" });
      line.noEl = el("td", { class: "rownum", text: "" });
      line.codeEl = el("td", { class: "code", text: "" });
      line.unitEl = el("td", { class: "unit", text: "" });
      line.totalEl = el("td", { class: "num", text: "0" });
      line.row = el(
        "tr",
        {},
        line.noEl,
        ecount ? line.codeEl : null,
        el("td", {}, typedItems ? el("div", { class: "item-cell" }, line.itemInput, line.viewBtn) : line.itemSel),
        typedItems ? (line.specEl = el("td", { class: "spec", text: "" })) : null,
        el("td", {}, line.qty),
        ecount ? line.unitEl : null,
        el("td", {}, line.price),
        line.amountEl,
        line.vatEl,
        ecount ? line.totalEl : null,
        orderNotes ? el("td", {}, line.noteInput) : null,
        orderNotes ? el("td", {}, line.note2Input) : null,
        el("td", {}, el("button", { class: "btn small danger", onclick: () => removeLine(line), text: "삭제" }))
      );
      if (init.item_id) {
        if (typedItems) {
          const it = items.find((i) => i.id === init.item_id);
          line.itemInput.value = it ? itemLabel(it) : "";
          line.itemId = it ? it.id : null;
        } else {
          line.itemSel.value = String(init.item_id);
        }
      }
      if (init.qty !== undefined) line.qty.value = String(init.qty);
      if (init.unit_price !== undefined) line.price.value = String(init.unit_price);
      if (orderNotes) {
        line.noteInput.value = init.note || "";
        line.note2Input.value = init.note2 || "";
      }
      lines.push(line);
      lineBody.append(line.row);
      renumberLines();
      recalc();
    }

    function markList() {
      listBody.querySelectorAll("tr[data-id]").forEach((tr) => {
        tr.classList.toggle("selected", Number(tr.dataset.id) === editingId);
      });
    }

    // 신규 모드(doc 없음) 또는 수정 모드(doc 있음)로 제목/버튼을 바꿉니다.
    function setMode(doc) {
      editingId = doc ? doc.id : null;
      editingNo = doc ? doc.doc_no : "";
      sourceOrderIds = [];
      armedId = null;
      formTitle.textContent = doc ? `${cfg.title} 수정 · ${doc.doc_no}` : cfg.title;
      docNoEl.textContent = doc ? doc.doc_no : "자동";
      saveBtn.textContent = doc ? "수정 저장" : "저장";
      deleteBtn.textContent = "전표 삭제";
      deleteBtn.hidden = !doc;
      printBtn.hidden = !doc || !cfg.printForm;
      if (cfg.convertLabel) {
        const converted = Boolean(doc && doc.sale_id);
        convertBtn.hidden = !doc;
        convertBtn.disabled = converted;
        convertBtn.textContent = converted ? `판매 전표 ${doc.sale_no} 로 전환됨` : cfg.convertLabel;
        convertDate.hidden = !doc || converted;
        convertDate.value = today();
        // 구매 전환 칸은 외주구매 품목이 있는 저장된 주문서에만 보입니다
        const hasOutsourced = Boolean(doc && doc.lines.some((l) => l.item_source === "외주구매"));
        const purchased = Boolean(doc && doc.purchase_id);
        purchaseSel.hidden = !hasOutsourced;
        purchaseBtn.hidden = !hasOutsourced;
        const outLines = doc && hasOutsourced ? doc.lines.filter((l) => l.item_source === "외주구매") : [];
        stockInfo.hidden = !hasOutsourced;
        stockInfo.textContent = outLines.map((l) => `${l.item_name} 필요 ${fmt(l.qty)} / 재고 ${fmt(l.on_hand)}`).join("  ·  ");
        stockInfo.className = outLines.some((l) => Number(l.on_hand) < Number(l.qty)) ? "msg error" : "msg";
        purchaseSel.disabled = purchased;
        purchaseBtn.disabled = purchased;
        purchaseBtn.textContent = purchased ? `구매 전표 ${doc.purchase_no} 로 전환됨` : "구매 전환";
        if (!purchased) purchaseSel.value = "";
      }
      markList();
    }

    // 저장된 전표를 불러와 명세서 양식으로 인쇄합니다 (단가·금액·세액 포함)
    async function printDocument() {
      if (!editingId) return;
      try {
        const doc = await api("GET", `/${cfg.api}/${editingId}`);
        printSheet(doc, { form: cfg.printForm, forms: cfg.printForms });
      } catch (e) {
        msg.className = "msg error";
        msg.textContent = e.message;
      }
    }

    // 주문서의 외주구매 품목을 구매 전표로 바꿉니다 (공급처 필요). 자생산 품목은 옮기지 않습니다.
    async function convertPurchase() {
      if (!editingId) return;
      if (!purchaseSel.value) {
        msg.className = "msg error";
        msg.textContent = "구매 전표의 공급처를 선택하세요.";
        purchaseSel.focus();
        return;
      }
      purchaseBtn.disabled = true;
      try {
        const purchase = await api("POST", `/${cfg.api}/${editingId}/convert-purchase`, {
          partner_id: purchaseSel.value,
          date: convertDate.value,
        });
        await loadList();
        await openDocument(editingId);
        msg.className = "msg ok";
        msg.textContent = `구매 전표 ${purchase.doc_no} 로 전환했습니다. 재고가 모자란 외주구매 수량만 옮겨졌습니다.`;
      } catch (e) {
        purchaseBtn.disabled = false;
        msg.className = "msg error";
        msg.textContent = e.message;
      }
    }

    // 주문서를 판매 전표로 바꿉니다. 저장된 주문서 내용을 기준으로 서버가 판매 전표를 만듭니다.
    async function convertOrder() {
      if (!editingId) return;
      convertBtn.disabled = true;
      try {
        const sale = await api("POST", `/${cfg.api}/${editingId}/convert`, { date: convertDate.value });
        await loadList();
        await openDocument(editingId);
        msg.className = "msg ok";
        msg.textContent = `판매 전표 ${sale.doc_no} 로 전환했습니다. 재고와 회계 전표도 함께 만들어졌습니다.`;
      } catch (e) {
        convertBtn.disabled = false;
        msg.className = "msg error";
        msg.textContent = e.message;
      }
    }

    function resetForm() {
      setMode(null);
      setWarehouse("");
      partnerSel.value = "";
      memoInput.value = "";
      dueInput.value = "";
      managerInput.value = "";
      siteNameInput.value = "";
      sitePlaceInput.value = "";
      siteManagerInput.value = "";
      sitePhoneInput.value = "";
      dateInput.value = today();
      lines = [];
      lineBody.replaceChildren();
      savedPhotos = [];
      pendingPhotos = [];
      paintPhotos();
      startRows();
    }

    async function openDocument(id) {
      const doc = await api("GET", `/${cfg.api}/${id}`);
      setMode(doc);
      dateInput.value = doc.date;
      setPartnerValue(doc.partner_id);
      memoInput.value = doc.memo || "";
      dueInput.value = doc.due_date || "";
      managerInput.value = doc.manager || "";
      setWarehouse(doc.warehouse_id);
      siteNameInput.value = doc.site_name || "";
      sitePlaceInput.value = doc.site_place || "";
      siteManagerInput.value = doc.site_manager || "";
      sitePhoneInput.value = doc.site_phone || "";
      lines = [];
      lineBody.replaceChildren();
      for (const l of doc.lines) addLine({ item_id: l.item_id, qty: l.qty, unit_price: l.unit_price, note: l.note, note2: l.note2 });
      if (!doc.lines.length) addLine();
      const dropped = pendingPhotos.length;
      savedPhotos = doc.attachments || [];
      pendingPhotos = [];
      paintPhotos();
      msg.className = "msg";
      msg.textContent = dropped ? `저장하지 않은 사진 ${dropped}장은 목록에서 빠졌습니다.` : "";
      formTitle.scrollIntoView({ behavior: "smooth", block: "start" });
    }

    async function loadList() {
      const docs = await api("GET", `/${cfg.api}`);
      listBody.replaceChildren(
        ...(docs.length
          ? docs.map((d) =>
              el(
                "tr",
                {
                  "data-id": d.id,
                  onclick: () =>
                    openDocument(d.id).catch((e) => {
                      msg.className = "msg error";
                      msg.textContent = e.message;
                    }),
                },
                el("td", { text: d.doc_no }),
                el("td", { text: d.date }),
                el("td", { text: d.partner_name }),
                el("td", { class: "num", text: fmt(d.total) }),
                el("td", { text: d.memo || "" })
              )
            )
          : [el("tr", {}, el("td", { class: "empty", colspan: 5, text: "전표가 없습니다." }))])
      );
      markList();
    }

    async function save() {
      let payloadLines;
      if (typedItems && partnerSel.value.trim() && !findPartner(partnerSel.value)) {
        partnerSel.classList.add("invalid");
        msg.className = "msg error";
        msg.textContent = `거래처를 찾을 수 없습니다: ${partnerSel.value.trim()}`;
        return;
      }
      if (typedItems) {
        // 품목명이 적혔지만 품목과 맞지 않는 줄이 있으면 저장하지 않습니다. 빈 줄은 건너뜁니다.
        const filled = lines.filter((l) => l.itemInput.value.trim());
        const bad = filled.find((l) => !lineItem(l));
        if (bad) {
          bad.itemInput.classList.add("invalid");
          msg.className = "msg error";
          msg.textContent = `품목을 찾을 수 없습니다: ${bad.itemInput.value.trim()}`;
          return;
        }
        payloadLines = filled.map((l) => ({
          item_id: lineItem(l).id,
          qty: l.qty.value,
          unit_price: l.price.value,
          note: orderNotes ? l.noteInput.value : "",
          note2: orderNotes ? l.note2Input.value : "",
        }));
      } else {
        payloadLines = lines.map((l) => ({ item_id: l.itemSel.value, qty: l.qty.value, unit_price: l.price.value }));
      }
      const payload = {
        date: dateInput.value,
        partner_id: selectedPartnerId(),
        memo: memoInput.value,
        due_date: dueInput.value,
        manager: managerInput.value,
        site_name: siteNameInput.value,
        site_place: sitePlaceInput.value,
        site_manager: siteManagerInput.value,
        site_phone: sitePhoneInput.value,
        ...(warehouseSel ? { warehouse_id: warehouseSel.value || null } : {}),
        lines: payloadLines,
        ...(ecount && sourceOrderIds.length ? { source_order_ids: sourceOrderIds } : {}),
        ...(cfg.orderFields ? { attachments: pendingPhotos.map((p) => ({ name: p.name, mime: p.mime, data: p.dataUrl })) } : {}),
      };
      // 주문서는 저장 전에 새 창에서 사진과 내용을 함께 확인합니다 (수정하기 = 이 화면으로 돌아옴, 저장 = 실제 저장)
      if (cfg.orderFields) {
        openOrderCheck(payload, payloadLines);
        return;
      }
      await persistDocument(payload);
    }

    // 실제 저장. 확인 창의 "저장"도 이 함수를 씁니다. 저장되면 true
    async function persistDocument(payload) {
      try {
        const doc = editingId
          ? await api("PUT", `/${cfg.api}/${editingId}`, payload)
          : await api("POST", `/${cfg.api}`, payload);
        const text = editingId ? `수정되었습니다. 전표번호 ${doc.doc_no}` : `저장되었습니다. 전표번호 ${doc.doc_no}`;
        if (cfg.convertLabel) {
          // 주문서는 저장 후 그대로 열어 두어 "판매로 전환" 버튼이 바로 보이게 합니다
          await loadList();
          await openDocument(doc.id);
          msg.className = "msg ok";
          msg.textContent = `${text}. 판매로 전환하려면 아래 "${cfg.convertLabel}" 버튼을 누르세요.`;
          return true;
        }
        resetForm();
        await loadList();
        msg.className = "msg ok";
        msg.textContent = text;
        return true;
      } catch (e) {
        msg.className = "msg error";
        msg.textContent = e.message;
        return false;
      }
    }

    // ---------- 저장 전 확인 창 (새 창): 왼쪽 업체 발주서(사진), 오른쪽 주문서 내용 ----------
    let checkPayload = null;
    window.__orderCheckSave = () => (checkPayload ? persistDocument(checkPayload) : Promise.resolve(false));
    function openOrderCheck(payload, payloadLines) {
      const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
      const photos = [
        ...savedPhotos.map((p) => ({ name: p.name, src: `${location.origin}/api/order-attachments/${p.id}` })),
        ...pendingPhotos.map((p) => ({ name: p.name, src: p.dataUrl })),
      ];
      const lineRows = payloadLines.map((l, i) => {
        const it = items.find((x) => String(x.id) === String(l.item_id)) || {};
        const amount = (Number(l.qty) || 0) * (Number(l.unit_price) || 0);
        return { no: i + 1, code: it.code || "", name: it.name || "", spec: it.spec || "", qty: l.qty, price: l.unit_price, amount, note: l.note || "", note2: l.note2 || "" };
      });
      const total = lineRows.reduce((acc, r) => acc + r.amount, 0);
      const headRows = [
        ["일자", payload.date],
        ["거래처", partnerSel.value.trim() || "(거래처 미입력)"],
        ["납기일자", payload.due_date],
        ["담당자", payload.manager],
        ["업체명 및 현장", payload.site_name],
        ["현장 납품장소", payload.site_place],
        ["현장 담당자", payload.site_manager],
        ["연락처", payload.site_phone],
        ["적요", payload.memo],
      ];
      const html = `<!doctype html><html lang="ko"><head><meta charset="utf-8"><title>저장 전 확인 · ${esc(cfg.title)}</title>
<style>
  body { margin: 0; font-family: -apple-system, "Apple SD Gothic Neo", "Malgun Gothic", sans-serif; font-size: 13px; color: #222; background: #f3f3f3; }
  .top { padding: 10px 16px; background: #fff; border-bottom: 1px solid #ccc; font-weight: 700; }
  .top span { font-weight: 400; color: #666; margin-left: 10px; font-size: 12px; }
  .split { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; padding: 12px; height: calc(100vh - 100px); box-sizing: border-box; }
  .pane { background: #fff; border: 1px solid #ccc; overflow: auto; padding: 10px 12px; box-sizing: border-box; }
  .pane h2 { font-size: 14px; margin: 0 0 8px; }
  .photos figure { margin: 0 0 12px; }
  .photos img { max-width: 100%; height: auto; border: 1px solid #ddd; display: block; }
  .photos figcaption { font-size: 12px; color: #555; margin-top: 4px; }
  .empty { color: #888; padding: 30px 0; text-align: center; }
  table { border-collapse: collapse; width: 100%; }
  th, td { border: 1px solid #bbb; padding: 4px 6px; text-align: left; vertical-align: top; }
  th { background: #eef1f5; font-weight: 600; }
  td.num { text-align: right; white-space: nowrap; }
  .head th { width: 110px; }
  .total td { font-weight: 700; background: #fafafa; }
  .bar { position: fixed; left: 0; right: 0; bottom: 0; display: flex; align-items: center; gap: 8px; justify-content: flex-end; padding: 10px 16px; background: #fff; border-top: 1px solid #ccc; }
  .bar .note { margin-right: auto; color: #b00; }
  button { font-size: 14px; padding: 7px 18px; border: 1px solid #888; background: #fff; cursor: pointer; }
  button.primary { background: #c8102e; border-color: #c8102e; color: #fff; font-weight: 700; }
  button:disabled { opacity: 0.5; cursor: default; }
  .spacer-bottom { height: 56px; }
</style></head><body>
<div class="top">저장 전 확인 · ${esc(cfg.title)}${editingId ? ` (수정)` : ""}<span>사진과 주문서 내용이 맞는지 확인하세요. 틀린 부분이 있으면 “수정하기”를 누르세요.</span></div>
<div class="split">
  <section class="pane photos"><h2>업체 발주서 (첨부 사진 ${photos.length}장)</h2>
    ${photos.length ? photos.map((p) => `<figure><img src="${esc(p.src)}" alt="${esc(p.name)}"><figcaption>${esc(p.name)}</figcaption></figure>`).join("") : `<div class="empty">첨부된 사진이 없습니다.<br>발주서 없이 저장하려면 “저장”을 누르세요.</div>`}
  </section>
  <section class="pane order"><h2>주문서 내용</h2>
    <table class="head">${headRows.map(([k, v]) => `<tr><th>${esc(k)}</th><td>${esc(v)}</td></tr>`).join("")}</table>
    <br>
    <table>
      <tr><th>No</th><th>품목코드</th><th>품목명</th><th>규격</th><th class="num">수량</th><th class="num">단가</th><th class="num">금액</th><th>비고1</th><th>비고2</th></tr>
      ${lineRows.map((r) => `<tr><td>${r.no}</td><td>${esc(r.code)}</td><td>${esc(r.name)}</td><td>${esc(r.spec)}</td><td class="num">${esc(fmt(r.qty))}</td><td class="num">${esc(fmt(r.price))}</td><td class="num">${esc(fmt(r.amount))}</td><td>${esc(r.note)}</td><td>${esc(r.note2)}</td></tr>`).join("")}
      <tr class="total"><td colspan="6">합계 (수량×단가)</td><td class="num">${esc(fmt(total))}</td><td colspan="2"></td></tr>
    </table>
    <div class="spacer-bottom"></div>
  </section>
</div>
<div class="bar"><span class="note" id="note"></span>
  <button id="back" type="button">수정하기</button>
  <button id="save" class="primary" type="button">저장</button>
</div>
<script>
  (function () {
    var note = document.getElementById("note");
    var buttons = document.querySelectorAll("button");
    function back() {
      try { if (window.opener) window.opener.focus(); } catch (e) {}
      window.close();
    }
    document.getElementById("back").onclick = back;
    document.addEventListener("keydown", function (e) { if (e.key === "Escape") back(); });
    document.getElementById("save").onclick = async function () {
      buttons.forEach(function (b) { b.disabled = true; });
      note.textContent = "저장하는 중…";
      var ok = false;
      try { ok = await window.opener.__orderCheckSave(); } catch (e) { ok = false; }
      if (ok) {
        note.textContent = "저장되었습니다. 창을 닫습니다.";
        setTimeout(function () { window.close(); }, 400);
      } else {
        note.textContent = "저장되지 않았습니다. “수정하기”로 돌아가 내용을 확인한 뒤 다시 저장하세요.";
        buttons.forEach(function (b) { b.disabled = false; });
      }
    };
  })();
</script></body></html>`;
      const win = window.open("", "order_check", "width=1280,height=860,resizable=yes,scrollbars=yes");
      if (!win) {
        msg.className = "msg error";
        msg.textContent = "저장 확인 창이 막혔습니다. 이 사이트의 팝업을 허용한 뒤 다시 저장하세요.";
        return;
      }
      checkPayload = payload;
      win.document.open();
      win.document.write(html);
      win.document.close();
      win.focus();
    }

    // 삭제는 두 번 눌러야 실행됩니다 (첫 클릭: 확인 상태, 4초 안에 한 번 더 클릭).
    async function removeDocument() {
      if (!editingId) return;
      if (armedId !== editingId) {
        armedId = editingId;
        deleteBtn.textContent = "한 번 더 누르면 삭제";
        const target = editingId;
        setTimeout(() => {
          if (armedId === target) {
            armedId = null;
            deleteBtn.textContent = "전표 삭제";
          }
        }, 4000);
        return;
      }
      const no = editingNo;
      try {
        await api("DELETE", `/${cfg.api}/${editingId}`);
        resetForm();
        await loadList();
        msg.className = "msg ok";
        msg.textContent = `삭제되었습니다. (${no}, 재고 변동도 되돌렸습니다)`;
      } catch (e) {
        msg.className = "msg error";
        msg.textContent = e.message;
      }
    }

    const listBtn = cfg.listHash ? el("button", { class: "btn", text: "리스트", onclick: () => (location.hash = cfg.listHash) }) : null;
    const reWriteBtn = el("button", { class: "btn", onclick: resetForm, text: "다시 작성" });
    // 바닥줄은 한 가지만 만듭니다: 버튼 요소는 한 곳에만 들어갈 수 있어서 둘을 만들면 서로 빼앗습니다.
    // 이카운트식 판매입력: 저장(F2)·다시 작성·인쇄·리스트, 맨 왼쪽부터
    const bottomBar = ecount
      ? el("div", { class: "actions bar-left" }, saveBtn, reWriteBtn, printBtn, listBtn, deleteBtn, msg)
      : el(
          "div",
          { class: "actions bar-left" },
          msg,
          listBtn,
          stockInfo,
          purchaseSel,
          purchaseBtn,
          convertDate,
          convertBtn,
          printBtn,
          deleteBtn,
          saveBtn
        );
    view.replaceChildren(
      el("div", { class: "doc-tabs" }, formTitle),
      el(
        "div",
        { class: "card" },
        el(
          "div",
          { class: "form-grid" },
          field(ecount ? "일자-No." : "일자", ecount ? el("div", { class: "date-no" }, dateInput, docNoEl) : dateInput),
          field(
            cfg.partnerLabel,
            typedItems
              ? el(
                  "div",
                  { class: "item-cell" },
                  partnerBox,
                  el("button", { class: "btn small", type: "button", text: "검색", onclick: openPartnerSearch })
                )
              : partnerBox
          ),
          field("적요", memoInput),
          warehouseSel ? field("출하창고", warehouseSel) : null,
          headerFields ? field("납기일자", dueInput) : null,
          headerFields ? field("담당자", managerInput) : null,
          headerFields ? field("업체명 및 현장", siteNameInput) : null,
          headerFields ? field("현장 납품장소", sitePlaceInput) : null,
          headerFields ? field("현장 담당자", siteManagerInput) : null,
          headerFields ? field("연락처", sitePhoneInput) : null
        ),
        itemList
      ),
      el(
        "div",
        { class: "toolbar" },
        ecount ? el("button", { class: "btn", onclick: () => openItemSearch(activeLine()), text: "찾기(F3)" }) : null,
        ecount ? el("button", { class: "btn", onclick: () => openLoadPopup("order"), text: "주문" }) : null,
        ecount ? el("button", { class: "btn", onclick: () => openLoadPopup("purchase"), text: "구매" }) : null,
        cfg.orderFields ? el("button", { class: "btn", onclick: () => openOrderLinePopup(), text: "이전 주문서 불러오기" }) : null,
        el("button", { class: "btn", onclick: () => addLine(), text: ecount ? "행 추가" : typedItems ? "행 추가(F3)" : "행 추가" }),
        el("span", { class: "spacer" }),
        el("button", { class: "btn", onclick: resetForm, text: "신규(초기화)" })
      ),
      ...(photoBox ? [photoBox] : []),
      el(
        "div",
        { class: "table-wrap" },
        el(
          "table",
          { class: "grid", "data-no-sort": "" },
          el(
            "thead",
            {},
            el(
              "tr",
              {},
              el("th", { class: "rownum", text: "" }),
              (ecount
                ? ["품목", "품목명", "규격", "수량", "단위", "단가", "공급가액", "부가세", "합계", ""]
                : typedItems
                ? ["품목", "규격", "수량", "단가", "금액", "세액", ...(orderNotes ? ["비고", "비고1"] : []), ""]
                : ["품목", "수량", "단가", "금액", "세액", ""]
              ).map((t) =>
                // 숫자 칸은 오른쪽 정렬
                el("th", { class: ["수량", "단가", "금액", "세액", "공급가액", "부가세", "합계"].includes(t) ? "num" : "", text: t })
              )
            )
          ),
          lineBody,
          // 이카운트식: 합계 줄을 표 맨 아래 칸에 넣습니다
          ecount
            ? el(
                "tfoot",
                {},
                el(
                  "tr",
                  { class: "sum-row" },
                  el("td", { class: "rownum", text: "" }),
                  el("td", {}),
                  el("td", {}),
                  el("td", {}),
                  el("td", { class: "num" }, qtyEl),
                  el("td", {}),
                  el("td", {}),
                  el("td", { class: "num" }, supplyEl),
                  el("td", { class: "num" }, vatEl),
                  el("td", { class: "num" }, totalEl),
                  el("td", {})
                )
              )
            : null
        )
      ),
      // 합계 줄: 이카운트처럼 표 아래 오른쪽에 둡니다 (판매입력은 표 안의 합계 줄을 씁니다)
      ...(ecount
        ? []
        : [
            el(
              "div",
              { class: "doc-totals" },
              el("span", { class: "total-label", text: "공급가액" }),
              supplyEl,
              el("span", { class: "total-label", text: "부가세" }),
              vatEl,
              el("span", { class: "total-label", text: "합계" }),
              totalEl
            ),
          ]),
      bottomBar,
      el("h3", { text: "최근 전표 (행을 누르면 수정/삭제)" }),
      el(
        "div",
        { class: "table-wrap" },
        el(
          "table",
          { class: "grid" },
          el(
            "thead",
            {},
            el(
              "tr",
              {},
              ["전표번호", "일자", cfg.partnerLabel, "합계", "적요"].map((t, i) => el("th", { class: i === 3 ? "num" : "", text: t }))
            )
          ),
          listBody
        )
      )
    );

    // 주문서: 입력 칸(왼쪽)과 발주서 보기(오른쪽)를 나란히 둡니다. 입력하면서 사진을 함께 봅니다
    if (cfg.orderFields) {
      const main = el("div", { class: "doc-main" }, ...Array.from(view.childNodes));
      view.replaceChildren(el("div", { class: "doc-split" }, main, photoPanel));
    }

    // 주문서입력 단축키: F3 = 행 추가, F2 = 저장. 품목검색 창이 열려 있으면 끕니다.
    if (typedItems) {
      const onOrderKey = (e) => {
        if (!view.isConnected) {
          document.removeEventListener("keydown", onOrderKey);
          return;
        }
        if (document.querySelector(".modal-overlay")) return;
        if (e.key === "F2") {
          e.preventDefault();
          save();
        } else if (e.key === "F3") {
          e.preventDefault();
          if (ecount) openItemSearch(activeLine());
          else addLine();
        }
      };
      document.addEventListener("keydown", onOrderKey);
    }

    startRows();
    await loadList();

    // 주문서조회에서 행을 누르면 #/orders_input?id=번호 로 옵니다: 그 주문서를 불러옵니다
    const initialId = Number(new URLSearchParams(location.hash.split("?")[1] || "").get("id"));
    if (initialId) {
      await openDocument(initialId).catch((e) => {
        msg.className = "msg error";
        msg.textContent = e.message;
      });
    }
  };
}

// 인쇄: 미리보기 창을 띄우고, 미리보기의 인쇄 버튼을 눌러야 인쇄됩니다 (양식은 fillPrintSheet 참고)
// opts: form(order | sale | purchase_order | purchase), title(양식 제목 덮어쓰기), onPrint(인쇄 누를 때 실행)
async function printSheet(doc, opts = {}) {
  return printSheets([doc], opts);
}

// ---------- 인쇄 양식: Ecount 양식과 같게 (주문서 · 거래명세서 · 구매발주서 · 구매전표) ----------
const PRINT_TITLES = {
  order: "주 문 서",
  sale: "거 래 명 세 서",
  sale_plain: "거 래 명 세 서",
  sale_legacy: "거 래 명 세 서",
  sale_review: "거 래 명 세 서",
  sale_long_note: "거 래 명 세 서",
  sale_long_name: "거 래 명 세 서",
  sale_plain_a4: "거 래 명 세 서",
  purchase_order: "구 매 발 주 서",
  purchase: "구 매 전 표",
};
// 판매 전표에서 고를 수 있는 인쇄 양식 (판매조회·판매입력·거래명세서인쇄)
const SALE_PRINT_FORMS = [
  { value: "sale", label: "거래명세서 (단가 포함)" },
  { value: "sale_plain", label: "거래명세서 (단가 없음)" },
  { value: "sale_legacy", label: "거래명세서 (기존 양식)" },
  { value: "sale_review", label: "거래명세서 (검토용)" },
  { value: "sale_long_note", label: "거래명세서 (단가 있는 적요 긴 양식_1)" },
  { value: "sale_long_name", label: "거래명세서 (단가 있는 품목명 긴 양식(여백짧음))" },
  { value: "sale_plain_a4", label: "거래명세서 (단가없는 A4)" },
];
// 공급자용·공급받는자용 두 부 양식 또는 한 부짜리 A4 양식 (두 부 양식만 크기 선택: 기존 크기 = 한 장씩, 작게 = 한 장에 2부)
const HALF_SALE_FORMS = ["sale", "sale_plain", "sale_long_note", "sale_long_name", "sale_plain_a4"];
const SIZE_CHOICE_FORMS = ["sale", "sale_plain", "sale_long_note", "sale_long_name"];
// 단가를 찍는 양식 (나머지는 단가 칸이 없습니다)
const PRICED_SALE_FORMS = ["sale", "sale_long_note", "sale_long_name"];
// 기존 양식 한 장 (단가·금액·세액 열)
const LEGACY_SALE_FORMS = ["sale_legacy"];

// 인쇄 양식을 sheet 안에 쪽(.print-doc) 단위로 채웁니다. opts.form, opts.size("full" | "half")
function fillPrintSheet(sheet, doc, company = {}, opts = {}) {
  const form = opts.form || "order";
  const title = opts.title || PRINT_TITLES[form] || PRINT_TITLES.order;
  const lines = doc.lines || [];
  const page = el("div", { class: "print-doc" });
  sheet.append(page);
  const cell = (text, cls = "") => el("td", { class: cls, text: text == null ? "" : String(text) });
  const label = (text, cls = "") => el("th", { class: `lbl ${cls}`.trim(), text });
  const row = (...cells) => el("tr", {}, ...cells);
  const itemHead = (names) => el("thead", {}, row(...names.map((h) => el("th", { text: h }))));
  const blankRows = (count, cols) =>
    Array.from({ length: Math.max(0, count - lines.length) }, () => row(...Array.from({ length: cols }, () => cell(""))));
  const spec = (l) => (l.item_spec ? `${l.item_name} [${l.item_spec}]` : l.item_name || "");
  const unitQty = (l) => [fmt(l.qty), l.unit].filter(Boolean).join(" ");
  const qtyTotal = lines.reduce((sum, l) => sum + (Number(l.qty) || 0), 0);
  const sumOf = (key) => lines.reduce((acc, l) => acc + (Number(l[key]) || 0), 0);
  const supply = () => doc.supply ?? sumOf("amount");
  const vatSum = () => doc.vat ?? sumOf("vat");
  const heading = (text, copy) =>
    el("h2", { class: "ps-title" }, text, copy ? el("span", { class: "ps-copy", text: ` (${copy})` }) : null);
  const approval = (names) =>
    el("table", { class: "ps-approval-box" }, el("tbody", {}, row(...names.map((n) => label(n))), row(...names.map(() => cell("")))));
  const phoneFax = (phone, fax) => [phone, fax].filter(Boolean).join(" / ");
  const logoCell = (colspan) =>
    el("td", { class: "logo", colspan }, el("img", { src: "logo.png", alt: "로고" }), company.stamp ? el("img", { class: "stamp", src: company.stamp, alt: "도장" }) : null);

  // 주문서: 수신·참조·TEL/FAX·결제조건 / 일련번호·유효기간·담당자·납기일자. 품목은 수량만 보입니다 (단가 없음)
  if (form === "order") {
    const left = el(
      "table",
      { class: "ps-left" },
      el(
        "tbody",
        {},
        row(label("수 신"), cell(doc.partner_name)),
        row(label("참 조"), cell(doc.site_manager)),
        row(label("TEL/FAX"), cell(phoneFax(doc.partner_phone, doc.partner_fax))),
        row(label("결제조건"), cell(""))
      )
    );
    const right = el(
      "table",
      { class: "ps-right" },
      el(
        "tbody",
        {},
        el("tr", {}, logoCell(2)),
        row(label("일련번호"), cell(doc.doc_no)),
        row(label("유효기간"), cell("")),
        row(label("담당자"), cell(doc.manager)),
        row(label("납기일자"), cell(doc.due_date))
      )
    );
    const items = el(
      "table",
      { class: "ps-items" },
      itemHead(["품목코드", "품목명[규격]", "수량", "적요"]),
      el(
        "tbody",
        {},
        ...lines.map((l) => row(cell(l.item_code), cell(spec(l)), cell(unitQty(l), "num"), cell([l.note, l.note2].filter(Boolean).join(" / ")))),
        ...blankRows(8, 4),
        row(el("th", { class: "lbl", colspan: 2, text: "총합계" }), cell(fmt(qtyTotal), "num"), cell(""))
      )
    );
    const pageSum = el("table", { class: "ps-page" }, el("tbody", {}, row(label("수량"), cell("Page별 수량합계"), cell(fmt(qtyTotal), "num"))));
    page.append(heading(title), el("div", { class: "ps-approval", text: "결재라인" }), el("div", { class: "ps-head" }, left, right), items, pageSum);
    return;
  }

  // 거래명세서 검토용 (Ecount 검토용): 한 장짜리 긴 명세표. 순번·품목명[규격]·단위·수량·단가·공급가액·부가세·적요, 페이지합계·참고사항
  if (form === "sale_review") {
    const left = el(
      "table",
      { class: "ps-left" },
      el(
        "tbody",
        {},
        row(label("일련번호"), cell(doc.doc_no)),
        row(label("작성일자"), cell(doc.date)),
        el("tr", {}, el("td", { class: "to", colspan: 2, text: `${doc.partner_name || ""} 귀하` })),
        row(label("합계금액"), cell(fmt(doc.total), "num")),
        el("tr", {}, el("td", { class: "note", colspan: 2, text: "아래와 같이 계산합니다." }))
      )
    );
    const right = el(
      "table",
      { class: "ps-right" },
      el(
        "tbody",
        {},
        row(el("th", { class: "vert", rowspan: 6, text: "공 급 자" }), label("등록번호"), cell(company.biz_no)),
        row(label("상호(법인명)"), cell(company.name)),
        row(label("성명(대표자)"), cell(company.ceo)),
        row(label("사업장 주소"), cell(company.address)),
        row(label("전화"), cell(company.phone)),
        row(label("FAX"), cell(company.fax))
      )
    );
    const items = el(
      "table",
      { class: "ps-items" },
      itemHead(["순번", "품목명[규격]", "단위", "수량", "단가", "공급가액", "부가세", "적요"]),
      el(
        "tbody",
        {},
        ...lines.map((l, i) =>
          row(cell(i + 1, "num"), cell(spec(l)), cell(l.unit), cell(fmt(l.qty), "num"), cell(fmt(l.unit_price), "num"), cell(fmt(l.amount), "num"), cell(fmt(l.vat), "num"), cell(l.note || ""))
        ),
        ...blankRows(22, 8),
        row(el("th", { class: "lbl", colspan: 3, text: "페이지합계" }), cell(fmt(qtyTotal), "num"), cell(""), cell(fmt(supply()), "num"), cell(fmt(vatSum()), "num"), cell(""))
      )
    );
    const foot = el(
      "table",
      { class: "ps-foot" },
      el("tbody", {}, row(label("참고사항"), cell(doc.memo), label("확인"), cell("")), row(label("납품자"), cell(""), label("인수자"), cell("")))
    );
    page.classList.add("review");
    page.append(heading(title, "공급자용"), el("div", { class: "ps-head" }, left, right), items, foot);
    return;
  }

  // 거래명세서 (기존 양식): 예전 ERP 양식 그대로. 한 장을 크게, 단가·금액·세액 포함
  if (LEGACY_SALE_FORMS.includes(form)) {
    page.classList.add("legacy");
    const left = el(
      "table",
      { class: "ps-left" },
      el(
        "tbody",
        {},
        row(label("수 신"), cell(doc.partner_name)),
        row(label("참 조"), cell(doc.site_manager)),
        row(label("TEL/FAX"), cell(phoneFax(doc.partner_phone, doc.partner_fax))),
        row(label("결제조건"), cell("")),
        row(label("유효기간"), cell("")),
        row(label("납기일자"), cell(doc.due_date))
      )
    );
    const right = el(
      "table",
      { class: "ps-right" },
      el("tbody", {}, el("tr", {}, logoCell(2)), row(label("일련번호"), cell(doc.doc_no)), row(label("담당자"), cell(doc.manager)))
    );
    const items = el(
      "table",
      { class: "ps-items" },
      itemHead(["품목코드", "품목명[규격]", "수량", "단가", "금액", "세액", "적요"]),
      el(
        "tbody",
        {},
        ...lines.map((l) =>
          row(
            cell(l.item_code),
            cell(spec(l)),
            cell(unitQty(l), "num"),
            cell(fmt(l.unit_price), "num"),
            cell(fmt(l.amount), "num"),
            cell(fmt(l.vat), "num"),
            cell([l.note, l.note2].filter(Boolean).join(" / "))
          )
        ),
        ...blankRows(8, 7),
        row(el("th", { class: "lbl", colspan: 2, text: "총합계" }), cell(fmt(qtyTotal), "num"), cell(""), cell(""), cell(""), cell(""))
      )
    );
    const sum = el(
      "table",
      { class: "ps-sum" },
      el(
        "tbody",
        {},
        row(label("공급가액"), cell(fmt(supply()), "num"), label("부가세"), cell(fmt(vatSum()), "num"), label("합계"), cell(fmt(doc.total), "num"))
      )
    );
    page.append(heading(title), el("div", { class: "ps-approval", text: "결재라인" }), el("div", { class: "ps-head" }, left, right), items, sum);
    return;
  }

  // 거래명세서: 공급자용·공급받는자용 두 부. 단가 포함(sale) / 단가 없음(sale_plain, Ecount 기본 명세표)
  if (HALF_SALE_FORMS.includes(form)) {
    const withPrices = PRICED_SALE_FORMS.includes(form);
    const withNote = form === "sale_long_note";
    if (form === "sale_long_note") page.classList.add("half-note");
    if (form === "sale_long_name") page.classList.add("half-name");
    const half = (copy) => {
      const left = el(
        "table",
        { class: "ps-left" },
        el(
          "tbody",
          {},
          row(label("일련번호"), cell(doc.doc_no)),
          row(label("작성일자"), cell(doc.date)),
          el("tr", {}, el("td", { class: "to", colspan: 2, text: `${doc.partner_name || ""} 귀하` })),
          row(label("합계금액"), cell(withPrices ? fmt(doc.total) : "", "num")),
          el("tr", {}, el("td", { class: "note", colspan: 2, text: "아래와 같이 계산합니다." }))
        )
      );
      const right = el(
        "table",
        { class: "ps-right" },
        el(
          "tbody",
          {},
          row(el("th", { class: "vert", rowspan: 6, text: "공 급 자" }), label("등록번호"), cell(company.biz_no)),
          row(label("상호(법인명)"), cell(company.name)),
          row(label("성명(대표자)"), cell(company.ceo)),
          row(label("사업장 주소"), cell(company.address)),
          row(label("전화"), cell(company.phone)),
          row(label("FAX"), cell(company.fax))
        )
      );
      const items = withPrices
        ? el(
            "table",
            { class: "ps-items" },
            itemHead(withNote ? ["순번", "품목명", "규격", "단위", "수량", "단가", "공급가액", "부가세", "적요"] : ["순번", "품목명", "규격", "단위", "수량", "단가", "공급가액", "부가세"]),
            el(
              "tbody",
              {},
              ...lines.map((l, i) =>
                row(
                  cell(i + 1, "num"),
                  cell(l.item_name),
                  cell(l.item_spec),
                  cell(l.unit),
                  cell(fmt(l.qty), "num"),
                  cell(fmt(l.unit_price), "num"),
                  cell(fmt(l.amount), "num"),
                  cell(fmt(l.vat), "num"),
                  ...(withNote ? [cell(l.note || "")] : [])
                )
              ),
              ...blankRows(10, withNote ? 9 : 8),
              row(el("th", { class: "lbl", colspan: 4, text: "총합계" }), cell(fmt(qtyTotal), "num"), cell(""), cell(fmt(supply()), "num"), cell(fmt(vatSum()), "num"), ...(withNote ? [cell("")] : []))
            )
          )
        : el(
            "table",
            { class: "ps-items" },
            itemHead(["순번", "품목명", "규격", "단위", "수량", "적요"]),
            el(
              "tbody",
              {},
              ...lines.map((l, i) => row(cell(i + 1, "num"), cell(l.item_name), cell(l.item_spec), cell(l.unit), cell(fmt(l.qty), "num"), cell(l.note || ""))),
              ...blankRows(10, 6),
              row(el("th", { class: "lbl", colspan: 4, text: "총합계" }), cell(fmt(qtyTotal), "num"), cell(""))
            )
          );
      const foot = el(
        "table",
        { class: "ps-foot" },
        el("tbody", {}, row(label("참고사항"), cell(doc.memo), label("확인"), cell("")), row(label("납품자"), cell(""), label("인수자"), cell("")))
      );
      return el("div", { class: "ps-half" }, heading(title, copy), el("div", { class: "ps-head" }, left, right), items, foot);
    };
    if (form === "sale_plain_a4") {
      // 단가없는 A4: 한 장에 공급받는자용 한 부만 찍습니다
      page.append(half("공급받는자용"));
    } else if (opts.size === "half") {
      page.append(half("공급자용"), el("div", { class: "ps-dash" }), half("공급받는자용"));
    } else {
      // 기존 크기: 공급자용과 공급받는자용을 각각 한 장(A4)씩 찍습니다
      page.append(half("공급자용"));
      const second = el("div", { class: page.className });
      second.append(half("공급받는자용"));
      sheet.append(second);
    }
    return;
  }

  // 구매발주서: 발주번호·입고 요청일, 수신처(거래처), 작성·검토·승인, 발주처(회사), 현장 정보
  if (form === "purchase_order") {
    const left = el(
      "table",
      { class: "ps-left" },
      el(
        "tbody",
        {},
        row(label("발주번호"), cell(doc.doc_no)),
        row(label("입고 요청일"), cell(doc.due_date)),
        row(label("수신처"), cell(doc.partner_name)),
        row(label("TEL/FAX"), cell(phoneFax(doc.partner_phone, doc.partner_fax)))
      )
    );
    const right = el(
      "div",
      { class: "ps-right-col" },
      approval(["작성", "검토", "승인"]),
      el(
        "table",
        { class: "ps-right" },
        el(
          "tbody",
          {},
          row(label("발주처"), cell(company.name)),
          row(label("사업자번호"), cell(company.biz_no)),
          row(label("주소"), cell(company.address)),
          row(label("전화/FAX"), cell(phoneFax(company.phone, company.fax)))
        )
      )
    );
    const items = el(
      "table",
      { class: "ps-items" },
      itemHead(["순번", "품목명", "규격", "단위", "수량", "적요"]),
      el(
        "tbody",
        {},
        ...lines.map((l, i) => row(cell(i + 1, "num"), cell(l.item_name), cell(l.item_spec), cell(l.unit), cell(fmt(l.qty), "num"), cell(l.note || ""))),
        ...blankRows(10, 6),
        row(el("th", { class: "lbl", colspan: 4, text: "총합계" }), cell(fmt(qtyTotal), "num"), cell(""))
      )
    );
    const foot = el(
      "table",
      { class: "ps-foot" },
      el(
        "tbody",
        {},
        row(label("참고사항"), cell(doc.memo)),
        row(label("업체명 및 현장"), cell(doc.site_name)),
        row(label("현장 납품장소"), cell(doc.site_place)),
        row(label("현장 담당자"), cell(doc.site_manager))
      )
    );
    page.append(heading(title), el("div", { class: "ps-head" }, left, right), el("p", { class: "ps-body", text: "아래와 같이 발주합니다." }), items, foot);
    return;
  }

  // 구매전표: 결재 칸, 전표번호·구매창고·DATE·구매처(사업자번호) / 일자·품목·수량·단가·공급가액·부가세, 합계
  const left = el(
    "table",
    { class: "ps-left" },
    el(
      "tbody",
      {},
      row(label("전표번호"), cell(doc.doc_no)),
      row(label("구매창고"), cell("")),
      row(label("DATE"), cell(doc.date)),
      row(label("구매처"), cell(doc.partner_name)),
      row(label("사업자번호"), cell(doc.partner_biz_no))
    )
  );
  const items = el(
    "table",
    { class: "ps-items" },
    itemHead(["일자", "품목명[규격명]", "수량", "단가", "공급가액", "부가세"]),
    el(
      "tbody",
      {},
      ...lines.map((l) => row(cell(doc.date), cell(spec(l)), cell(unitQty(l), "num"), cell(fmt(l.unit_price), "num"), cell(fmt(l.amount), "num"), cell(fmt(l.vat), "num"))),
      ...blankRows(10, 6),
      row(el("th", { class: "lbl", colspan: 2, text: "총합계" }), cell(fmt(qtyTotal), "num"), cell(""), cell(""), cell(""))
    )
  );
  const sum = el(
    "table",
    { class: "ps-sum" },
    el(
      "tbody",
      {},
      row(label("수량"), cell(fmt(qtyTotal), "num"), label("공급가액"), cell(fmt(supply()), "num")),
      row(label("VAT"), cell(fmt(vatSum()), "num"), label("합계"), cell(fmt(doc.total), "num")),
      row(label("인 수"), el("td", { colspan: 3, text: "" }))
    )
  );
  page.append(heading(title), el("div", { class: "ps-head" }, left, approval(["결재", "검토", "승인"])), items, sum);
}

// ---------- 판매조회: 기간·검색으로 거르는 목록. 행을 누르면 판매입력 화면에서 수정합니다 ----------
// ---------- 주문서조회: 진행상태 목록 ----------
// 미확인 → 진행중(발주) → 진행중(판매) → 완료 (연결된 판매가 확인되면). 확인은 직접 고르는 상태
const ORDER_STATUSES = ["미확인", "확인", "진행중(발주)", "진행중(판매)", "완료"];

// ---------- 조회 창 (Search(F3)): 이카운트 검색 패널처럼 조건을 정하고 검색합니다 ----------
// 열기: Search(F3) 버튼 또는 F3 키. 검색 버튼, 창 안의 F3, 또는 Enter 로 조회합니다. Esc 로 닫습니다.
// fields: [{ key, label, type: "range" | "text" | "select", placeholder, options }]
//   range 는 값이 { from, to } (날짜 두 칸), text 는 글자, select 는 [[값, 글자], …]
// values: 지금의 조건 (키 → 값). onApply(새 조건) 으로 넘깁니다. periods: 기간 빠른 선택 버튼 표시
const PERIOD_RANGES = {
  금일: () => {
    const t = today();
    return [t, t];
  },
  전일: () => {
    const d = new Date();
    d.setDate(d.getDate() - 1);
    const s = ymdOf(d);
    return [s, s];
  },
  금월: () => {
    const t = new Date();
    return [ymdOf(new Date(t.getFullYear(), t.getMonth(), 1)), today()];
  },
  전월: () => {
    const t = new Date();
    return [ymdOf(new Date(t.getFullYear(), t.getMonth() - 1, 1)), ymdOf(new Date(t.getFullYear(), t.getMonth(), 0))];
  },
  "최근 30일": () => {
    const d = new Date();
    d.setDate(d.getDate() - 30);
    return [ymdOf(d), today()];
  },
  "6개월": () => {
    const d = new Date();
    d.setMonth(d.getMonth() - 6);
    return [ymdOf(d), today()];
  },
};

function ymdOf(d) {
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

function openSearchDialog({ title, fields, values, periods = false, onApply }) {
  if (document.querySelector(".modal-overlay")) return;
  const inputs = {};
  const controls = fields.map((f) => {
    const v = values[f.key];
    if (f.type === "range") {
      const from = el("input", { type: "date", value: v.from });
      const to = el("input", { type: "date", value: v.to });
      inputs[f.key] = { from, to };
      return el("label", { class: "wide" }, el("span", { text: f.label }), el("div", { class: "date-range" }, from, " ~ ", to));
    }
    if (f.type === "select") {
      const sel = el("select", {}, f.options.map(([val, text]) => el("option", { value: val, text })));
      sel.value = v ?? "";
      inputs[f.key] = sel;
      return el("label", {}, el("span", { text: f.label }), sel);
    }
    const inp = el("input", { type: "search", placeholder: f.placeholder || "", value: v ?? "" });
    inputs[f.key] = inp;
    return el("label", {}, el("span", { text: f.label }), inp);
  });
  const readValues = () => {
    const out = {};
    for (const f of fields) {
      const c = inputs[f.key];
      out[f.key] = f.type === "range" ? { from: c.from.value, to: c.to.value } : String(c.value ?? "").trim();
    }
    return out;
  };
  const rangeField = fields.find((f) => f.type === "range");
  let overlay = null;
  const close = () => {
    overlay?.remove();
    document.removeEventListener("keydown", onKey);
  };
  const apply = () => {
    const v = readValues();
    close();
    onApply(v);
  };
  const reset = () => {
    for (const f of fields) {
      if (f.type === "range") continue; // 기간은 그대로 둡니다
      inputs[f.key].value = "";
    }
  };
  const onKey = (e) => {
    if (e.key === "Escape") {
      e.preventDefault();
      close();
    } else if (e.key === "F3") {
      e.preventDefault();
      apply();
    }
  };
  for (const f of fields) {
    if (f.type === "range") continue;
    inputs[f.key].addEventListener("keydown", (e) => {
      if (e.key === "Enter") apply();
    });
  }
  const chips =
    periods && rangeField
      ? Object.entries(PERIOD_RANGES).map(([label, range]) =>
          el("button", {
            class: "chip",
            type: "button",
            text: label,
            onclick: () => {
              const [from, to] = range();
              inputs[rangeField.key].from.value = from;
              inputs[rangeField.key].to.value = to;
            },
          })
        )
      : null;
  const modal = el(
    "div",
    { class: "modal search-popup" },
    el("div", { class: "modal-head" }, el("span", { text: title }), el("button", { type: "button", text: "✕", onclick: close })),
    el(
      "div",
      { class: "modal-body" },
      el("div", { class: "filter-grid" }, controls),
      chips ? el("div", { class: "period-chips popup-chips" }, chips) : null
    ),
    el(
      "div",
      { class: "modal-foot" },
      el("button", { class: "btn small", type: "button", text: "조건 지우기", onclick: reset }),
      el("button", { class: "btn primary", type: "button", text: "검색 (F3)", onclick: apply })
    )
  );
  overlay = el("div", { class: "modal-overlay", onclick: (e) => e.target === overlay && close() }, modal);
  document.body.append(overlay);
  document.addEventListener("keydown", onKey);
  const first = fields.find((f) => f.type !== "range");
  (first ? inputs[first.key] : inputs[rangeField.key].from).focus();
}

// 판매조회: 기간·빠른검색 + Search(F3) 창(거래처·품목·전표번호)
// 목록 쪽 나누기 (이카운트 목록의 쪽 번호): 쪽 번호를 누르면 그 쪽의 줄만 보여 줍니다
function pager(onChange) {
  const state = { page: 1, total: 0, size: 20 };
  const node = el("div", { class: "pager" });
  const pages = () => Math.max(1, Math.ceil(state.total / state.size));
  function paint() {
    const last = pages();
    state.page = Math.min(state.page, last);
    const start = Math.max(1, Math.min(state.page - 4, last - 9));
    const end = Math.min(last, start + 9);
    const nums = [];
    for (let n = start; n <= end; n++) {
      nums.push(
        el("button", {
          type: "button",
          class: "pg" + (n === state.page ? " on" : ""),
          text: String(n),
          onclick: () => {
            state.page = n;
            paint();
            onChange();
          },
        })
      );
    }
    node.replaceChildren(el("span", { class: "pg-count", text: `총 ${state.total}건` }), ...nums, el("span", { class: "pg-total", text: `/ ${last}` }));
  }
  paint();
  return {
    node,
    // 새로 불러온 줄 수를 알려 줍니다 (첫 쪽으로 돌아갑니다)
    setTotal(total, resetPage = true) {
      state.total = total;
      if (resetPage) state.page = 1;
      paint();
    },
    slice(rows) {
      return rows.slice((state.page - 1) * state.size, state.page * state.size);
    },
  };
}

// 전표 목록 (판매조회·구매조회): 기간은 글자로 보이고 누르면 Search 창, 쪽 번호, 제목 줄의 검색칸
// cfg: { title, api, newHash, detailHash, searchTitle, emptyText }
// 목록의 거래유형명: 품목의 과세구분(과세·면세·영세)을 이카운트 표기로 바꿉니다
const TAX_NAMES = { 과세: "부가세 적용", 면세: "면세", 영세: "영세율" };
const SALE_STATUSES = ["미확인", "결재중", "확인"]; // 판매 전표의 진행상태 (판매조회 탭: 미확인 → 결재중 → 확인)
function taxName(types) {
  const list = String(types || "").split(",").filter(Boolean);
  if (!list.length) return "";
  if (list.length > 1) return "복합";
  return TAX_NAMES[list[0]] || list[0];
}

function docListPage(cfg) {
  return async function (view) {
    setTitle(cfg.title);
    const sixMonthsAgo = new Date();
    sixMonthsAgo.setMonth(sixMonthsAgo.getMonth() - 6);
    let period = { from: ymdOf(sixMonthsAgo), to: today() };
    let filters = { partner: "", item: "", doc: "", group: "" };
    const onNewKey = (e) => {
      if (!view.isConnected) {
        document.removeEventListener("keydown", onNewKey);
        return;
      }
      if (document.querySelector(".modal-overlay")) return;
      if (e.key === "F3") {
        e.preventDefault();
        openSearch();
      } else if (e.key === "F2") {
        e.preventDefault();
        location.hash = cfg.newHash;
      }
    };
    document.addEventListener("keydown", onNewKey);
    const searchInput = el("input", {
      type: "search",
      class: "search",
      placeholder: "입력 후 [Enter]",
      onkeydown: (e) => {
        if (e.key === "Enter") load();
      },
    });
    const periodLabel = el("span", { class: "period-label", onclick: () => openSearch(), title: "눌러서 기간·조건 정하기 (F3)" });
    const paintPeriod = () => {
      periodLabel.textContent = `${period.from.replaceAll("-", "/")} ~ ${period.to.replaceAll("-", "/")}`;
    };
    const msg = el("div", { class: "msg" });
    const body = el("tbody");
    let rows = [];
    const pg = pager(() => render());
    // 이카운트 형식(cfg.ecountList): 줄 앞 체크 칸으로 골라 선택삭제·엑셀 내보내기
    const ecount = Boolean(cfg.ecountList);
    const picked = new Set();
    const countEl = el("span", { class: "count-note" });
    const itemSummary = (r) => (r.line_count > 1 ? `${r.first_item} 외 ${r.line_count - 1}건` : r.first_item || "");
    // 거래처 묶음으로 조회하면 묶음 건수와 합계를 함께 보여 줍니다 (본사와 현장의 소계)
    const paintCount = () => {
      const parts = [];
      if (picked.size) parts.push(`${picked.size}건 선택`);
      if (filters.group && rows.length) {
        const sum = rows.reduce((acc, r) => acc + (Number(r.total) || 0), 0);
        parts.push(`묶음 ${rows.length}건 · 합계 ${fmt(sum)}`);
      }
      countEl.textContent = parts.join(" · ");
    };
    const headBox = el("input", {
      type: "checkbox",
      title: "이 목록 전체 선택",
      onchange: (e) => {
        rows.forEach((r) => {
          if (e.target.checked) picked.add(r.id);
          else picked.delete(r.id);
        });
        render();
        paintCount();
      },
    });
    // 목록의 모든 줄이 골라졌을 때만 머리 칸을 체크합니다
    function syncHeadBox() {
      headBox.checked = rows.length > 0 && rows.every((r) => picked.has(r.id));
    }
    // 진행상태 탭 (이카운트: 전체 · 미확인 · 확인)
    let status = "전체";
    const tabBar = ecount
      ? el(
          "div",
          { class: "toolbar" },
          ["전체", ...SALE_STATUSES].map((t) =>
            el("button", {
              class: "chip",
              "data-tab": t,
              text: t,
              onclick: () => {
                status = t;
                load();
              },
            })
          )
        )
      : null;
    const statusSel = el("select", {}, SALE_STATUSES.map((s) => el("option", { value: s, text: s })));

    function openSearch() {
      openSearchDialog({
        title: cfg.searchTitle,
        fields: [
          { key: "period", label: "기준일자", type: "range" },
          { key: "partner", label: "거래처", placeholder: "거래처명" },
          { key: "item", label: "품목", placeholder: "품목명" },
          { key: "doc", label: "전표번호", placeholder: "예: 2026-12-09 -2" },
          { key: "group", label: "거래처묶음", placeholder: "사업자번호 (예: 504-81-72214)" },
        ],
        values: { period: { ...period }, ...filters },
        periods: true,
        onApply: (v) => {
          period = { ...v.period };
          filters = { partner: v.partner, item: v.item, doc: v.doc, group: v.group };
          load();
        },
      });
    }
    const searchBtn = el("button", { class: "btn small primary", text: "Search(F3)", onclick: openSearch });

    function plainRow(r) {
      return el(
        "tr",
        { class: "clickable", onclick: () => (location.hash = `${cfg.detailHash}${r.id}`) },
        el("td", { class: "doc-link", text: `${r.date} · ${r.doc_no}` }),
        el("td", { text: r.partner_name }),
        el("td", { text: itemSummary(r) }),
        el("td", { class: "num", text: fmt(r.total) }),
        el("td", { text: r.memo || "" })
      );
    }

    // 이카운트 판매조회 줄: 체크 · 일자-No. · 거래처명 · 품목명(요약) · 공급가액합계 · 금액합계 · 거래유형명 · 회계반영여부
    function ecountRow(r) {
      const box = el("input", {
        type: "checkbox",
        onclick: (e) => e.stopPropagation(),
        onchange: (e) => {
          if (e.target.checked) picked.add(r.id);
          else picked.delete(r.id);
          syncHeadBox();
          paintCount();
        },
      });
      box.checked = picked.has(r.id);
      return el(
        "tr",
        { class: r.printed ? "clickable printed" : "clickable", onclick: () => (location.hash = `${cfg.detailHash}${r.id}`) },
        el("td", { class: "chk" }, box),
        el("td", { class: "doc-link", text: `${r.date} · ${r.doc_no}` }),
        el("td", { text: r.partner_name }),
        el("td", { text: itemSummary(r) }),
        el("td", { class: "num", text: fmt(r.supply) }),
        el("td", { class: "num", text: fmt(r.total) }),
        el("td", { text: taxName(r.tax_types) }),
        el("td", { text: r.warehouse_name || "" }),
        el("td", { class: "chk", text: r.voucher_count > 0 ? "✓" : "" }),
        el(
          "td",
          { class: "chk" },
          el("button", {
            class: "btn small",
            type: "button",
            text: "인쇄",
            onclick: (e) => {
              e.stopPropagation(); // 행 클릭(수정 화면 이동)은 막습니다
              printSale(r);
            },
          })
        )
      );
    }

    // 인쇄: 미리보기를 먼저 보여 줍니다. 미리보기의 인쇄를 눌렀을 때만 음영 표시와 인쇄 기록을 남깁니다 (서버에도 저장)
    async function printSale(row) {
      try {
        const doc = await api("GET", `/${cfg.api}/${row.id}`);
        printSheet(doc, {
          form: cfg.printForm,
          forms: cfg.printForms,
          onPrint: async () => {
            await api("POST", `/${cfg.api}/${row.id}/print`, {});
            row.printed = 1;
            render();
          },
        });
      } catch (e) {
        msg.className = "msg error";
        msg.textContent = e.message;
      }
    }

    function render() {
      const shown = pg.slice(rows);
      const trs = shown.length
        ? shown.map((r) => (ecount ? ecountRow(r) : plainRow(r)))
        : [el("tr", {}, el("td", { class: "empty", colspan: ecount ? 10 : 5, text: cfg.emptyText }))];
      if (tabBar) tabBar.querySelectorAll("button").forEach((b) => b.classList.toggle("on", b.dataset.tab === status));
      body.replaceChildren(...trs);
      if (ecount) syncHeadBox();
    }

    // 이카운트 Excel(표시형식): 지금 조회된 줄을 CSV 로 내려받습니다 (엑셀에서 열림)
    function exportList() {
      const head = ["일자-No.", "거래처명", "품목명(요약)", "공급가액합계", "금액합계", "거래유형명", "창고명", "회계반영여부", "인쇄"];
      const data = rows.map((r) => [
        `${r.date} · ${r.doc_no}`,
        r.partner_name,
        itemSummary(r),
        r.supply,
        r.total,
        taxName(r.tax_types),
        r.warehouse_name || "",
        r.voucher_count > 0 ? "✓" : "",
        r.printed ? "✓" : "",
      ]);
      const csv = [head, ...data].map((line) => line.map(csvCell).join(",")).join("\r\n");
      downloadText(`${cfg.api}-목록.csv`, "text/csv;charset=utf-8", "\uFEFF" + csv);
    }

    // 체크한 전표의 진행상태(미확인/확인)를 한 번에 바꿉니다
    async function changeStatus() {
      if (!picked.size) {
        msg.className = "msg error";
        msg.textContent = "진행상태를 바꿀 전표를 체크하세요.";
        return;
      }
      const chosen = statusSel.value;
      try {
        const r = await api("POST", `/${cfg.api}/status`, { ids: [...picked], status: chosen });
        await load();
        msg.className = "msg ok";
        msg.textContent = `${r.updated}건의 진행상태를 "${chosen}"(으)로 바꿨습니다.`;
      } catch (e) {
        msg.className = "msg error";
        msg.textContent = e.message;
      }
    }

    // 체크한 전표를 지웁니다. 연결된 회계 전표도 함께 지워지므로 한 번 더 묻습니다.
    async function deletePicked() {
      if (!picked.size) {
        msg.className = "msg error";
        msg.textContent = "삭제할 전표를 체크하세요.";
        return;
      }
      if (!confirm(`${picked.size}건의 전표를 삭제합니다. 연결된 회계 전표도 함께 지워지며 되돌릴 수 없습니다. 계속할까요?`)) return;
      const ids = [...picked];
      let failed = null;
      for (const id of ids) {
        try {
          await api("DELETE", `/${cfg.api}/${id}`);
        } catch (e) {
          failed = e.message;
          break;
        }
      }
      await load();
      msg.className = failed ? "msg error" : "msg ok";
      msg.textContent = failed ? failed : `${ids.length}건을 삭제했습니다.`;
    }

    async function load() {
      msg.className = "msg";
      msg.textContent = "";
      paintPeriod();
      const q = new URLSearchParams({ from: period.from, to: period.to, q: searchInput.value.trim() });
      if (ecount && status !== "전체") q.set("status", status);
      for (const [k, v] of Object.entries(filters)) if (v) q.set(k, v);
      try {
        rows = await api("GET", `/${cfg.api}?${q}`);
        picked.clear();
        paintCount();
        pg.setTotal(rows.length);
        render();
      } catch (e) {
        msg.className = "msg error";
        msg.textContent = e.message;
      }
    }

    setTitleTools(searchInput, searchBtn);
    view.replaceChildren(
      ...(tabBar ? [tabBar] : []),
      el("div", { class: "list-head" }, pg.node, periodLabel),
      msg,
      el(
        "div",
        { class: "table-wrap" },
        el(
          "table",
          { class: "grid" },
          el(
            "thead",
            {},
            el(
              "tr",
              {},
              ecount ? el("th", { class: "chk" }, headBox) : null,
              ...(ecount
                ? ["일자-No.", "거래처명", "품목명(요약)", "공급가액합계", "금액합계", "거래유형명", "창고명", "회계반영여부", "인쇄"]
                : ["일자-No.", "거래처명", "품목명(요약)", "합계", "비고"]
              ).map((h, idx) => el("th", { class: ecount && (idx === 3 || idx === 4) ? "num" : "", text: h }))
            )
          ),
          body
        )
      ),
      ecount
        ? el(
            "div",
            { class: "actions bar-left" },
            el("button", { class: "btn primary", onclick: () => (location.hash = cfg.newHash), text: "신규(F2)" }),
            statusSel,
            el("button", { class: "btn", onclick: () => changeStatus(), text: "진행상태변경" }),
            el("button", { class: "btn", onclick: exportList, text: "Excel(표시형식)" }),
            el("button", { class: "btn danger", onclick: () => deletePicked(), text: "선택삭제" }),
            countEl
          )
        : el(
            "div",
            { class: "actions bar-left" },
            el("button", { class: "btn primary", onclick: () => (location.hash = cfg.newHash), text: "신규(F2)" })
          )
    );
    await load();
  };
}

// 판매현황·구매현황·거래처별 채권: 기간을 Search(F3) 창에서 정하고, 품목별 합계를 보여 줍니다
function periodReportPage(cfg) {
  return async function (view) {
    setTitle(cfg.title);
    const monthStart = today().slice(0, 8) + "01";
    const fromInput = el("input", { type: "date", value: monthStart, onchange: () => reload() });
    const toInput = el("input", { type: "date", value: today(), onchange: () => reload() });
    const periodLabel = el("span", { class: "period-label", onclick: () => openPeriodSearch(), title: "눌러서 기간 정하기 (F3)" });
    const paintPeriod = () => {
      periodLabel.textContent = `${fromInput.value.replaceAll("-", "/")} ~ ${toInput.value.replaceAll("-", "/")}`;
    };
    const msg = el("div", { class: "msg" });
    const tbody = el("tbody");
    const tfoot = el("tfoot");

    const text = (c, v) => (c.format ? c.format(v) : c.num ? fmt(v) : v ?? "");

    async function load() {
      msg.className = "msg";
      msg.textContent = "";
      paintPeriod();
      const q = new URLSearchParams({ from: fromInput.value, to: toInput.value });
      const r = await api("GET", `/${cfg.api}?${q}`);
      tbody.replaceChildren(
        ...(r.rows.length
          ? r.rows.map((row) =>
              el("tr", {}, cfg.columns.map((c) => el("td", { class: c.num ? "num" : "", text: text(c, row[c.key]) })))
            )
          : [el("tr", {}, el("td", { class: "empty", colspan: cfg.columns.length, text: "해당 기간에 거래가 없습니다." }))])
      );
      tfoot.replaceChildren(
        el(
          "tr",
          {},
          cfg.columns.map((c, i) =>
            el("td", {
              class: c.num ? "num" : "",
              text: i === 0 ? "합계" : c.total ? fmt(r.totals[c.key]) : "",
            })
          )
        )
      );
    }

    const reload = () =>
      load().catch((e) => {
        msg.className = "msg error";
        msg.textContent = e.message;
      });

    const openPeriodSearch = () =>
      openSearchDialog({
        title: cfg.title,
        fields: [{ key: "period", label: "기준일자", type: "range" }],
        values: { period: { from: fromInput.value, to: toInput.value } },
        periods: true,
        onApply: (v) => {
          fromInput.value = v.period.from;
          toInput.value = v.period.to;
          reload();
        },
      });
    const searchBtn = el("button", { class: "btn small primary", text: "Search(F3)", onclick: openPeriodSearch });
    // F3 = 조회 창 열기 (이 화면을 떠나면 키 설정을 지웁니다)
    const onF3 = (e) => {
      if (!view.isConnected) {
        document.removeEventListener("keydown", onF3);
        return;
      }
      if (e.key !== "F3" || document.querySelector(".modal-overlay")) return;
      e.preventDefault();
      openPeriodSearch();
    };
    document.addEventListener("keydown", onF3);

    setTitleTools(searchBtn);
    view.replaceChildren(
      el("div", { class: "list-head" }, periodLabel),
      el(
        "div",
        { class: "table-wrap" },
        el(
          "table",
          { class: "grid" },
          el(
            "thead",
            {},
            el("tr", {}, cfg.columns.map((c) => el("th", { class: c.num ? "num" : "", text: c.label })))
          ),
          tbody,
          tfoot
        )
      ),
      cfg.note ? el("p", { class: "msg", text: cfg.note }) : null,
      msg
    );
    await load().catch((e) => {
      msg.className = "msg error";
      msg.textContent = e.message;
    });
  };
}

function orderListPage() {
  return async function (view) {
    setTitle("주문서조회");
    // F2 = 신규 (주문서입력). 이 화면을 떠나면 키 설정을 지웁니다.
    const onNewKey = (e) => {
      if (!view.isConnected) {
        document.removeEventListener("keydown", onNewKey);
        return;
      }
      if (e.key === "F3") {
        e.preventDefault();
        openSearchPopup();
        return;
      }
      if (e.key !== "F2") return;
      e.preventDefault();
      location.hash = "#/orders_input";
    };
    document.addEventListener("keydown", onNewKey);
    const sixMonthsAgo = new Date();
    sixMonthsAgo.setMonth(sixMonthsAgo.getMonth() - 6);
    const ymd = (d) =>
      `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
    const fromInput = el("input", { type: "date", value: ymd(sixMonthsAgo), onchange: () => load() });
    const toInput = el("input", { type: "date", value: today(), onchange: () => load() });
    const periodLabel = el("span", { class: "period-label", onclick: () => openSearchPopup(), title: "눌러서 기간·조건 정하기 (F3)" });
    const paintPeriod = () => {
      periodLabel.textContent = `${fromInput.value.replaceAll("-", "/")} ~ ${toInput.value.replaceAll("-", "/")}`;
    };
    const pg = pager(() => render());
    const searchInput = el("input", {
      type: "search",
      class: "search",
      placeholder: "거래처 / 주문번호 / 품목명 검색 후 Enter",
      onkeydown: (e) => {
        if (e.key === "Enter") load();
      },
    });
    // 세부검색 조건: Search 창에서 정하고, 검색하면 여기 저장되어 목록 조회에 쓰입니다
    let filters = { partner: "", item: "", manager: "", doc: "", printed: "" };
    // 기간 빠른 선택: 이름 → [시작일, 종료일]
    const PERIODS = {
      금일: () => [ymd(new Date()), ymd(new Date())],
      전일: () => {
        const d = new Date();
        d.setDate(d.getDate() - 1);
        return [ymd(d), ymd(d)];
      },
      금월: () => {
        const t = new Date();
        return [ymd(new Date(t.getFullYear(), t.getMonth(), 1)), ymd(t)];
      },
      전월: () => {
        const t = new Date();
        return [ymd(new Date(t.getFullYear(), t.getMonth() - 1, 1)), ymd(new Date(t.getFullYear(), t.getMonth(), 0))];
      },
      "최근 30일": () => {
        const d = new Date();
        d.setDate(d.getDate() - 30);
        return [ymd(d), ymd(new Date())];
      },
      "6개월": () => [ymd(sixMonthsAgo), ymd(new Date())],
    };

    // Search 창 (팝업): Search(F3) 버튼이나 F3 키로 엽니다. 검색 또는 F3 = 조회, Enter = 조회, Esc = 닫기
    function openSearchPopup() {
      if (document.querySelector(".modal-overlay")) return;
      const pFrom = el("input", { type: "date", value: fromInput.value });
      const pTo = el("input", { type: "date", value: toInput.value });
      const pPartner = el("input", { type: "search", placeholder: "거래처명", value: filters.partner });
      const pItem = el("input", { type: "search", placeholder: "품목명", value: filters.item });
      const pManager = el("input", { type: "search", placeholder: "담당자", value: filters.manager });
      const pDoc = el("input", { type: "search", placeholder: "주문번호 (예: 2026-12-09 -2)", value: filters.doc });
      const pPrinted = el("select", {}, [
        el("option", { value: "", text: "전체" }),
        el("option", { value: "0", text: "미인쇄" }),
        el("option", { value: "1", text: "인쇄함" }),
      ]);
      pPrinted.value = filters.printed;
      const textInputs = [pPartner, pItem, pManager, pDoc];
      let overlay = null;

      const close = () => {
        overlay?.remove();
        document.removeEventListener("keydown", onKey);
      };
      const apply = () => {
        fromInput.value = pFrom.value;
        toInput.value = pTo.value;
        filters = {
          partner: pPartner.value.trim(),
          item: pItem.value.trim(),
          manager: pManager.value.trim(),
          doc: pDoc.value.trim(),
          printed: pPrinted.value,
        };
        close();
        load();
      };
      const reset = () => {
        textInputs.forEach((i) => (i.value = ""));
        pPrinted.value = "";
      };
      const onKey = (e) => {
        if (e.key === "Escape") {
          e.preventDefault();
          close();
        } else if (e.key === "F3") {
          e.preventDefault();
          apply();
        }
      };
      textInputs.forEach((i) =>
        i.addEventListener("keydown", (e) => {
          if (e.key === "Enter") apply();
        })
      );

      const chips = Object.entries(PERIODS).map(([label, range]) =>
        el("button", {
          class: "chip",
          type: "button",
          text: label,
          onclick: () => {
            [pFrom.value, pTo.value] = range();
          },
        })
      );
      const modal = el(
        "div",
        { class: "modal search-popup" },
        el(
          "div",
          { class: "modal-head" },
          el("span", { text: "주문서 검색" }),
          el("button", { type: "button", text: "✕", onclick: close })
        ),
        el(
          "div",
          { class: "modal-body" },
          el(
            "div",
            { class: "filter-grid" },
            el("label", { class: "wide" }, el("span", { text: "기준일자" }), el("div", { class: "date-range" }, pFrom, " ~ ", pTo)),
            el("label", {}, el("span", { text: "거래처" }), pPartner),
            el("label", {}, el("span", { text: "품목" }), pItem),
            el("label", {}, el("span", { text: "담당자" }), pManager),
            el("label", {}, el("span", { text: "주문번호" }), pDoc),
            el("label", {}, el("span", { text: "인쇄" }), pPrinted)
          ),
          el("div", { class: "period-chips popup-chips" }, chips)
        ),
        el(
          "div",
          { class: "modal-foot" },
          el("button", { class: "btn small", type: "button", text: "조건 지우기", onclick: reset }),
          el("button", { class: "btn primary", type: "button", text: "검색 (F3)", onclick: apply })
        )
      );
      overlay = el("div", { class: "modal-overlay", onclick: (e) => e.target === overlay && close() }, modal);
      document.body.append(overlay);
      document.addEventListener("keydown", onKey);
      pPartner.focus();
    }

    const searchBtn = el("button", { class: "btn small primary", text: "Search(F3)", onclick: openSearchPopup });

    const msg = el("div", { class: "msg" });
    const checked = new Set();
    let status = "전체";
    let rows = [];

    const tabBar = el(
      "div",
      { class: "toolbar" },
      ["전체", ...ORDER_STATUSES].map((t) =>
        el("button", {
          class: "chip",
          "data-tab": t,
          text: t,
          onclick: () => {
            status = t;
            load();
          },
        })
      )
    );
    const selectAll = el("input", {
      type: "checkbox",
      onchange: () => {
        if (selectAll.checked) rows.forEach((r) => checked.add(r.id));
        else checked.clear();
        render();
      },
    });
    const tbody = el("tbody");
    const headers = ["일자-No.", "거래처명", "담당자", "품목명(요약)", "납기일자", "주문금액합계", "진행상태", "생성한 전표", "인쇄"];

    function say(text, ok) {
      msg.className = ok ? "msg ok" : "msg error";
      msg.textContent = text;
    }

    function rowEl(r) {
      const box = el("input", {
        type: "checkbox",
        onclick: (e) => e.stopPropagation(),
        onchange: () => {
          if (box.checked) checked.add(r.id);
          else checked.delete(r.id);
          selectAll.checked = rows.every((x) => checked.has(x.id));
        },
      });
      box.checked = checked.has(r.id);
      const summary = r.first_item ? r.first_item + (r.line_count > 1 ? ` 외 ${r.line_count - 1}건` : "") : "";
      return el(
        "tr",
        {
          class: r.printed ? "clickable printed" : "clickable",
          onclick: () => (location.hash = `#/orders_input?id=${r.id}`),
        },
        el("td", {}, box),
        el("td", { class: "doc-link" }, `${r.date} · ${r.doc_no}`),
        el("td", {}, r.partner_name),
        el("td", {}, r.manager || ""),
        el("td", {}, summary),
        el("td", {}, r.due_date || ""),
        el("td", { class: "num" }, fmt(r.total)),
        el("td", {}, r.status),
        el("td", {}, [r.purchase_no, r.sale_no].filter(Boolean).join(" / ")),
        el(
          "td",
          {},
          el("button", {
            class: "btn small",
            text: "인쇄",
            onclick: (e) => {
              e.stopPropagation(); // 행 클릭(수정 화면 이동)은 막습니다
              printOrder(r);
            },
          })
        )
      );
    }

    // 인쇄: 미리보기를 먼저 보여 줍니다. 미리보기의 인쇄를 눌렀을 때만 음영 표시와 인쇄 기록을 남깁니다 (서버에도 저장)
    async function printOrder(row) {
      try {
        const doc = await api("GET", `/orders/${row.id}`);
        printSheet(doc, {
          form: "order",
          onPrint: async () => {
            await api("POST", `/orders/${row.id}/print`, {});
            row.printed = 1;
            render();
          },
        });
      } catch (e) {
        say(e.message, false);
      }
    }

    function render() {
      tabBar.querySelectorAll("button").forEach((b) => b.classList.toggle("on", b.dataset.tab === status));
      tbody.replaceChildren(
        ...(rows.length
          ? pg.slice(rows).map(rowEl)
          : [el("tr", {}, el("td", { class: "empty", colspan: headers.length + 1, text: "조건에 맞는 주문서가 없습니다." }))])
      );
      selectAll.checked = rows.length > 0 && rows.every((r) => checked.has(r.id));
    }

    async function load() {
      msg.className = "msg";
      msg.textContent = "";
      paintPeriod();
      const q = new URLSearchParams({ from: fromInput.value, to: toInput.value, q: searchInput.value.trim() });
      if (status !== "전체") q.set("status", status);
      for (const [k, v] of Object.entries(filters)) if (v) q.set(k, v);
      try {
        rows = await api("GET", `/orders?${q}`);
        pg.setTotal(rows.length);
        checked.forEach((id) => {
          if (!rows.some((r) => r.id === id)) checked.delete(id);
        });
        render();
      } catch (e) {
        say(e.message, false);
      }
    }

    const selected = () => rows.filter((r) => checked.has(r.id));
    const needSelection = () => {
      if (!checked.size) say("주문서를 먼저 선택하세요.", false);
      return checked.size > 0;
    };

    const statusSel = el("select", {}, ORDER_STATUSES.map((s) => el("option", { value: s, text: s })));

    async function applyStatus() {
      if (!needSelection()) return;
      try {
        const r = await api("POST", "/orders/status", { ids: [...checked], status: statusSel.value });
        checked.clear();
        await load();
        say(`${r.updated}건의 진행상태를 "${statusSel.value}"(으)로 바꿨습니다.`, true);
      } catch (e) {
        say(e.message, false);
      }
    }

    async function makeSales() {
      if (!needSelection()) return;
      const todo = selected().filter((r) => !r.sale_id);
      if (!todo.length) return say("선택한 주문서는 모두 이미 판매 전표로 전환되었습니다.", false);
      if (!confirm(`${todo.length}건을 판매 전표로 전환합니다.\n재고가 출고되고 회계 전표가 만들어집니다. 계속할까요?`)) return;
      let done = 0;
      const failed = [];
      for (const r of todo) {
        try {
          await api("POST", `/orders/${r.id}/convert`, {});
          done++;
        } catch (e) {
          failed.push(`${r.doc_no}: ${e.message}`);
        }
      }
      checked.clear();
      await load();
      if (failed.length) say(`${done}건 전환, ${failed.length}건 실패 — ${failed.join(" / ")}`, false);
      else say(`${done}건을 판매 전표로 전환했습니다.`, true);
    }

    async function removeSelected() {
      if (!needSelection()) return;
      if (!confirm(`${checked.size}건의 주문서를 삭제합니다. 되돌릴 수 없습니다. 계속할까요?`)) return;
      const ids = [...checked];
      let done = 0;
      for (const id of ids) {
        try {
          await api("DELETE", `/orders/${id}`);
          done++;
        } catch (e) {
          say(e.message, false);
        }
      }
      checked.clear();
      await load();
      say(`${done}건을 삭제했습니다.`, true);
    }

    async function exportXlsx() {
      const body = {
        headers,
        rows: rows.map((r) => [
          `${r.date} · ${r.doc_no}`,
          r.partner_name,
          r.manager || "",
          r.first_item ? r.first_item + (r.line_count > 1 ? ` 외 ${r.line_count - 1}건` : "") : "",
          r.due_date || "",
          Number(r.total) || 0,
          r.status,
          [r.purchase_no, r.sale_no].filter(Boolean).join(" / "),
        ]),
      };
      try {
        const res = await fetch("/api/xlsx", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        });
        if (!res.ok) throw new Error("엑셀 파일을 만들지 못했습니다.");
        const url = URL.createObjectURL(await res.blob());
        const a = el("a", { href: url, download: "주문서조회.xlsx" });
        document.body.append(a);
        a.click();
        a.remove();
        setTimeout(() => URL.revokeObjectURL(url), 1000);
      } catch (e) {
        say(e.message, false);
      }
    }

    setTitleTools(searchInput, searchBtn);
    view.replaceChildren(
      tabBar,
      el("div", { class: "list-head" }, el("div", { class: "list-left" }, pg.node), periodLabel),
      el(
        "div",
        { class: "table-wrap" },
        el(
          "table",
          { class: "grid" },
          el("thead", {}, el("tr", {}, el("th", {}, selectAll), headers.map((h) => el("th", { text: h })))),
          tbody
        )
      ),
      msg,
      el(
        "div",
        { class: "actions bar-left" },
        el("button", { class: "btn primary", onclick: () => (location.hash = "#/orders_input"), text: "신규(F2)" }),
        statusSel,
        el("button", { class: "btn", onclick: applyStatus, text: "진행상태 변경" }),
        el("button", { class: "btn", onclick: makeSales, text: "판매 전표 생성" }),
        el("button", { class: "btn danger", onclick: removeSelected, text: "선택삭제" }),
        el("button", { class: "btn", onclick: exportXlsx, text: "엑셀 내려받기" })
      )
    );

    await load();
  };
}

// ---------- 회계 전표: 차변 / 대변 입력 (최근 전표 클릭 시 수정/삭제) ----------
async function voucherPage(view) {
  setTitle("회계전표");
  const [accounts, partners] = await Promise.all([api("GET", "/accounts"), api("GET", "/partners")]);

  const formTitle = el("h3", { text: "회계전표 입력" });
  const dateInput = el("input", { type: "date", value: today() });
  const memoInput = el("input", { type: "text", placeholder: "적요" });
  const msg = el("div", { class: "msg" });
  const sumDebitEl = el("span", { class: "total", text: "0" });
  const sumCreditEl = el("span", { class: "total", text: "0" });
  const diffEl = el("span", { class: "msg", text: "" });
  const lineBody = el("tbody");
  const listBody = el("tbody");
  const saveBtn = el("button", { class: "btn primary", onclick: save, text: "저장" });
  const deleteBtn = el("button", { class: "btn danger", onclick: removeVoucher, text: "전표 삭제" });
  deleteBtn.hidden = true;

  let lines = [];
  let editingId = null;
  let editingNo = "";
  let armedId = null;

  const accountOptions = () => [
    el("option", { value: "", text: "-- 계정 선택 --" }),
    ...accounts.map((a) => el("option", { value: a.id, text: `${a.code} ${a.name}` })),
  ];
  const partnerOptions = () => [
    el("option", { value: "", text: "-- 없음 --" }),
    ...partners.map((p) => el("option", { value: p.id, text: `${p.name} (${p.code})` })),
  ];

  // 합계와 차액을 다시 계산합니다.
  function recalc() {
    let d = 0;
    let c = 0;
    for (const ln of lines) {
      d += Number(ln.debit.value) || 0;
      c += Number(ln.credit.value) || 0;
    }
    sumDebitEl.textContent = fmt(d);
    sumCreditEl.textContent = fmt(c);
    const diff = Math.round((d - c) * 100) / 100;
    diffEl.textContent = diff === 0 ? "차변 = 대변 ✓" : `차액 ${fmt(diff)}`;
    diffEl.className = diff === 0 ? "msg ok" : "msg error";
  }

  function removeLine(line) {
    lines = lines.filter((l) => l !== line);
    line.row.remove();
    recalc();
  }

  function addLine(init = {}) {
    const line = {};
    // 한쪽에 금액을 넣으면 반대쪽은 자동으로 0이 됩니다.
    const onDebit = () => {
      if (Number(line.debit.value) > 0) line.credit.value = "0";
      recalc();
    };
    const onCredit = () => {
      if (Number(line.credit.value) > 0) line.debit.value = "0";
      recalc();
    };
    line.accountSel = el("select", {}, accountOptions());
    line.partnerSel = el("select", {}, partnerOptions());
    line.debit = el("input", { type: "number", min: "0", step: "any", value: "0", oninput: onDebit });
    line.credit = el("input", { type: "number", min: "0", step: "any", value: "0", oninput: onCredit });
    line.memo = el("input", { type: "text", placeholder: "적요" });
    line.row = el(
      "tr",
      {},
      el("td", {}, line.accountSel),
      el("td", {}, line.partnerSel),
      el("td", {}, line.debit),
      el("td", {}, line.credit),
      el("td", {}, line.memo),
      el("td", {}, el("button", { class: "btn small danger", onclick: () => removeLine(line), text: "삭제" }))
    );
    if (init.account_id) line.accountSel.value = String(init.account_id);
    if (init.partner_id) line.partnerSel.value = String(init.partner_id);
    if (init.debit !== undefined) line.debit.value = String(init.debit);
    if (init.credit !== undefined) line.credit.value = String(init.credit);
    if (init.memo) line.memo.value = init.memo;
    lines.push(line);
    lineBody.append(line.row);
    recalc();
  }

  function markList() {
    listBody.querySelectorAll("tr[data-id]").forEach((tr) => {
      tr.classList.toggle("selected", Number(tr.dataset.id) === editingId);
    });
  }

  function setMode(v) {
    editingId = v ? v.id : null;
    editingNo = v ? v.doc_no : "";
    armedId = null;
    formTitle.textContent = v ? `회계전표 수정 · ${v.doc_no}` : "회계전표 입력";
    saveBtn.textContent = v ? "수정 저장" : "저장";
    deleteBtn.textContent = "전표 삭제";
    deleteBtn.hidden = !v;
    markList();
  }

  function resetForm() {
    setMode(null);
    dateInput.value = today();
    memoInput.value = "";
    lines = [];
    lineBody.replaceChildren();
    addLine();
    addLine();
  }

  async function openVoucher(id) {
    const v = await api("GET", `/vouchers/${id}`);
    if (v.source_kind) {
      msg.className = "msg error";
      msg.textContent = `자동 생성 전표입니다. ${v.source_no} 원본 전표에서 수정하세요.`;
      return;
    }
    setMode(v);
    dateInput.value = v.date;
    memoInput.value = v.memo || "";
    lines = [];
    lineBody.replaceChildren();
    for (const l of v.lines) {
      addLine({
        account_id: l.account_id,
        partner_id: l.partner_id,
        debit: l.debit,
        credit: l.credit,
        memo: l.memo,
      });
    }
    msg.className = "msg";
    msg.textContent = "";
    formTitle.scrollIntoView({ behavior: "smooth", block: "start" });
  }

  async function loadList() {
    const vouchers = await api("GET", "/vouchers");
    listBody.replaceChildren(
      ...(vouchers.length
        ? vouchers.map((v) =>
            el(
              "tr",
              {
                "data-id": v.id,
                onclick: () =>
                  openVoucher(v.id).catch((e) => {
                    msg.className = "msg error";
                    msg.textContent = e.message;
                  }),
              },
              el("td", { text: v.doc_no }),
              el("td", { text: v.date }),
              el("td", { text: v.source_no ? `자동 (${v.source_no})` : "직접 입력" }),
              el("td", { class: "num", text: fmt(v.total) }),
              el("td", { text: v.memo || "" })
            )
          )
        : [el("tr", {}, el("td", { class: "empty", colspan: 5, text: "전표가 없습니다." }))])
    );
    markList();
  }

  async function save() {
    const payload = {
      date: dateInput.value,
      memo: memoInput.value,
      lines: lines.map((l) => ({
        account_id: l.accountSel.value,
        partner_id: l.partnerSel.value,
        debit: l.debit.value,
        credit: l.credit.value,
        memo: l.memo.value,
      })),
    };
    try {
      const v = editingId
        ? await api("PUT", `/vouchers/${editingId}`, payload)
        : await api("POST", "/vouchers", payload);
      const text = editingId ? `수정되었습니다. 전표번호 ${v.doc_no}` : `저장되었습니다. 전표번호 ${v.doc_no}`;
      resetForm();
      await loadList();
      msg.className = "msg ok";
      msg.textContent = text;
    } catch (e) {
      msg.className = "msg error";
      msg.textContent = e.message;
    }
  }

  // 삭제는 두 번 눌러야 실행됩니다 (첫 클릭: 확인 상태, 4초 안에 한 번 더 클릭).
  async function removeVoucher() {
    if (!editingId) return;
    if (armedId !== editingId) {
      armedId = editingId;
      deleteBtn.textContent = "한 번 더 누르면 삭제";
      const target = editingId;
      setTimeout(() => {
        if (armedId === target) {
          armedId = null;
          deleteBtn.textContent = "전표 삭제";
        }
      }, 4000);
      return;
    }
    const no = editingNo;
    try {
      await api("DELETE", `/vouchers/${editingId}`);
      resetForm();
      await loadList();
      msg.className = "msg ok";
      msg.textContent = `삭제되었습니다. (${no})`;
    } catch (e) {
      msg.className = "msg error";
      msg.textContent = e.message;
    }
  }

  view.replaceChildren(
    formTitle,
    el(
      "div",
      { class: "card" },
      el("div", { class: "form-grid" }, field("일자", dateInput), field("적요", memoInput))
    ),
    el(
      "div",
      { class: "toolbar" },
      el("button", { class: "btn", onclick: () => addLine(), text: "행 추가" }),
      el("span", { class: "spacer" }),
      el("button", { class: "btn", onclick: resetForm, text: "신규(초기화)" })
    ),
    el(
      "div",
      { class: "table-wrap" },
      el(
        "table",
        { class: "grid" },
        el(
          "thead",
          {},
          el(
            "tr",
            {},
            ["계정과목", "거래처", "차변", "대변", "적요", ""].map((t, i) =>
              el("th", { class: i === 2 || i === 3 ? "num" : "", text: t })
            )
          )
        ),
        lineBody
      )
    ),
    el(
      "div",
      { class: "toolbar" },
      el("span", { text: "차변 합계" }),
      sumDebitEl,
      el("span", { text: "대변 합계" }),
      sumCreditEl,
      diffEl
    ),
    el(
      "div",
      { class: "actions bar-left" },
      saveBtn,
      deleteBtn,
      msg
    ),
    el("h3", { text: "최근 전표 (행을 누르면 수정/삭제)" }),
    el(
      "div",
      { class: "table-wrap" },
      el(
        "table",
        { class: "grid" },
        el(
          "thead",
          {},
          el(
            "tr",
            {},
            ["전표번호", "일자", "출처", "합계", "적요"].map((t, i) => el("th", { class: i === 3 ? "num" : "", text: t }))
          )
        ),
        listBody
      )
    )
  );

  resetForm();
  await loadList();
}

// ---------- 시산표: 계정별 차변/대변 합계와 잔액 ----------
async function trialBalancePage(view) {
  setTitle("시산표");
  const fromInput = el("input", { type: "date", value: today().slice(0, 8) + "01" });
  const toInput = el("input", { type: "date", value: today() });
  const zeroBox = el("input", { type: "checkbox" });
  const msg = el("div", { class: "msg" });
  const status = el("div", { class: "msg" });
  const tbody = el("tbody");
  const tfoot = el("tfoot");
  const dash = (n) => (n ? fmt(n) : "-");

  function showError(e) {
    msg.className = "msg error";
    msg.textContent = e.message;
  }

  async function load() {
    msg.className = "msg";
    msg.textContent = "";
    const q = new URLSearchParams({
      from: fromInput.value,
      to: toInput.value,
      include_zero: zeroBox.checked ? "1" : "0",
    });
    const r = await api("GET", `/trial-balance?${q}`);
    tbody.replaceChildren(
      ...(r.rows.length
        ? r.rows.map((row) =>
            el(
              "tr",
              {},
              el("td", { text: row.code }),
              el("td", { text: row.name }),
              el("td", { text: row.category }),
              el("td", { class: "num", text: dash(row.debit_total) }),
              el("td", { class: "num", text: dash(row.credit_total) }),
              el("td", { class: "num", text: dash(row.debit_balance) }),
              el("td", { class: "num", text: dash(row.credit_balance) })
            )
          )
        : [el("tr", {}, el("td", { class: "empty", colspan: 7, text: "해당 기간에 거래가 없습니다." }))])
    );
    const t = r.totals;
    tfoot.replaceChildren(
      el(
        "tr",
        {},
        el("td", { colspan: 3, text: "합계" }),
        el("td", { class: "num", text: fmt(t.debit_total) }),
        el("td", { class: "num", text: fmt(t.credit_total) }),
        el("td", { class: "num", text: fmt(t.debit_balance) }),
        el("td", { class: "num", text: fmt(t.credit_balance) })
      )
    );
    status.className = r.balanced ? "msg ok" : "msg error";
    status.textContent = r.balanced ? "차변 합계 = 대변 합계 ✓ 균형이 맞습니다." : "⚠ 차변 합계와 대변 합계가 맞지 않습니다.";
  }

  const reload = () => load().catch(showError);
  fromInput.addEventListener("change", reload);
  toInput.addEventListener("change", reload);
  zeroBox.addEventListener("change", reload);

  view.replaceChildren(
    el(
      "div",
      { class: "card" },
      el(
        "div",
        { class: "form-grid" },
        field("시작일", fromInput),
        field("종료일", toInput),
        el("label", {}, el("span", { text: "옵션" }), el("span", {}, zeroBox, " 거래 없는 계정도 표시"))
      )
    ),
    el("div", { class: "toolbar" }, status),
    el(
      "div",
      { class: "table-wrap" },
      el(
        "table",
        { class: "grid" },
        el(
          "thead",
          {},
          el(
            "tr",
            {},
            ["계정코드", "계정과목", "구분", "차변 합계", "대변 합계", "차변 잔액", "대변 잔액"].map((t, i) =>
              el("th", { class: i >= 3 ? "num" : "", text: t })
            )
          )
        ),
        tbody,
        tfoot
      )
    ),
    msg
  );
  await load().catch(showError);
}

// ---------- 계정원장: 계정 하나의 거래와 잔액 흐름 ----------
async function ledgerPage(view) {
  setTitle("계정원장");
  const accounts = await api("GET", "/accounts");
  if (!accounts.length) {
    view.replaceChildren(el("div", { class: "card placeholder", text: "계정과목이 없습니다. 먼저 계정과목을 등록하세요." }));
    return;
  }
  const accSel = el(
    "select",
    {},
    accounts.map((a) => el("option", { value: a.id, text: `${a.code} ${a.name}` }))
  );
  const defaultAcc = accounts.find((a) => a.code === "1010") || accounts[0];
  accSel.value = String(defaultAcc.id);
  const fromInput = el("input", { type: "date", value: today().slice(0, 8) + "01" });
  const toInput = el("input", { type: "date", value: today() });
  const msg = el("div", { class: "msg" });
  const accTitle = el("h3", {});
  const tbody = el("tbody");
  const tfoot = el("tfoot");

  // 잔액: 양수 = 차변 잔액, 음수 = 대변 잔액
  const balText = (n) => (n === 0 ? "0" : `${fmt(Math.abs(n))} ${n > 0 ? "차" : "대"}`);
  const dash = (n) => (n ? fmt(n) : "");

  function showError(e) {
    msg.className = "msg error";
    msg.textContent = e.message;
  }

  async function load() {
    msg.className = "msg";
    msg.textContent = "";
    const q = new URLSearchParams({ account_id: accSel.value, from: fromInput.value, to: toInput.value });
    const r = await api("GET", `/ledger?${q}`);
    const acc = r.account;
    accTitle.textContent = `${acc.code} ${acc.name} · ${acc.category}`;

    const openingRow = el(
      "tr",
      {},
      el("td", { text: "" }),
      el("td", { text: "" }),
      el("td", { text: "기초잔액 (이월)" }),
      el("td", { text: "" }),
      el("td", { class: "num", text: "" }),
      el("td", { class: "num", text: "" }),
      el("td", { class: "num", text: balText(r.opening) })
    );
    const bodyRows = r.rows.map((row) =>
      el(
        "tr",
        {},
        el("td", { text: row.date }),
        el("td", { text: row.doc_no }),
        el("td", { text: row.memo || "" }),
        el("td", { text: row.partner_name || "" }),
        el("td", { class: "num", text: dash(row.debit) }),
        el("td", { class: "num", text: dash(row.credit) }),
        el("td", { class: "num", text: balText(row.balance) })
      )
    );
    tbody.replaceChildren(openingRow, ...bodyRows);
    if (!r.rows.length) {
      tbody.append(el("tr", {}, el("td", { class: "empty", colspan: 7, text: "해당 기간에 거래가 없습니다." })));
    }
    tfoot.replaceChildren(
      el(
        "tr",
        {},
        el("td", { colspan: 4, text: "합계 / 기말잔액" }),
        el("td", { class: "num", text: fmt(r.total_debit) }),
        el("td", { class: "num", text: fmt(r.total_credit) }),
        el("td", { class: "num", text: balText(r.closing) })
      )
    );
  }

  const reload = () => load().catch(showError);
  accSel.addEventListener("change", reload);
  fromInput.addEventListener("change", reload);
  toInput.addEventListener("change", reload);

  view.replaceChildren(
    el(
      "div",
      { class: "card" },
      el(
        "div",
        { class: "form-grid" },
        field("계정과목", accSel),
        field("시작일", fromInput),
        field("종료일", toInput)
      )
    ),
    accTitle,
    el(
      "div",
      { class: "table-wrap" },
      el(
        "table",
        { class: "grid" },
        el(
          "thead",
          {},
          el(
            "tr",
            {},
            ["날짜", "전표번호", "적요", "거래처", "차변", "대변", "잔액"].map((t, i) =>
              el("th", { class: i >= 4 ? "num" : "", text: t })
            )
          )
        ),
        tbody,
        tfoot
      )
    ),
    msg
  );
  await load().catch(showError);
}

// ---------- 재고현황 ----------
async function inventoryPage(view) {
  setTitle("재고현황");
  const search = el("input", { type: "search", class: "search", placeholder: "품목코드/품목명 검색" });
  const tbody = el("tbody");
  const msg = el("div", { class: "msg" });

  async function load() {
    const rows = await api("GET", `/inventory?q=${encodeURIComponent(search.value.trim())}`);
    tbody.replaceChildren(
      ...(rows.length
        ? rows.map((r) =>
            el(
              "tr",
              {},
              el("td", { text: r.code }),
              el("td", { text: r.name }),
              el("td", { text: r.spec }),
              el("td", { text: r.unit }),
              el("td", { text: r.category }),
              el("td", { class: "num" + (r.on_hand < 0 ? " neg" : ""), text: fmt(r.on_hand) }),
              el("td", { class: "num", text: fmt(r.sale_price) })
            )
          )
        : [el("tr", {}, el("td", { class: "empty", colspan: 7, text: "데이터가 없습니다." }))])
    );
  }

  const reload = debounce(() => {
    load().catch((e) => {
      msg.className = "msg error";
      msg.textContent = e.message;
    });
  });
  search.addEventListener("input", reload);

  view.replaceChildren(
    el("div", { class: "toolbar" }, search),
    el(
      "div",
      { class: "table-wrap" },
      el(
        "table",
        { class: "grid" },
        el(
          "thead",
          {},
          el(
            "tr",
            {},
            ["품목코드", "품목명", "규격", "단위", "분류", "현재고", "판매단가"].map((t, i) =>
              el("th", { class: i >= 5 ? "num" : "", text: t })
            )
          )
        ),
        tbody
      )
    ),
    msg
  );
  await load();
}

// ---------- 부가세: 기간 내 매출세액 - 매입세액 집계 ----------
async function vatPage(view) {
  setTitle("부가세");
  const fromInput = el("input", { type: "date", value: today().slice(0, 8) + "01" });
  const toInput = el("input", { type: "date", value: today() });
  const msg = el("div", { class: "msg" });
  const status = el("div", { class: "msg" });
  const sumBody = el("tbody");
  const salesBody = el("tbody");
  const purchaseBody = el("tbody");

  function showError(e) {
    msg.className = "msg error";
    msg.textContent = e.message;
  }

  const grid = (heads, numCols, body) =>
    el(
      "div",
      { class: "table-wrap" },
      el(
        "table",
        { class: "grid" },
        el(
          "thead",
          {},
          el("tr", {}, heads.map((t, i) => el("th", { class: numCols.includes(i) ? "num" : "", text: t })))
        ),
        body
      )
    );

  const docRows = (docs) =>
    docs.length
      ? docs.map((d) =>
          el(
            "tr",
            {},
            el("td", { text: d.doc_no }),
            el("td", { text: d.date }),
            el("td", { text: d.partner_name }),
            el("td", { class: "num", text: fmt(d.supply) }),
            el("td", { class: "num", text: fmt(d.vat) }),
            el("td", { class: "num", text: fmt(d.total) })
          )
        )
      : [el("tr", {}, el("td", { class: "empty", colspan: 6, text: "전표가 없습니다." }))];

  async function load() {
    msg.className = "msg";
    msg.textContent = "";
    const q = new URLSearchParams({ from: fromInput.value, to: toInput.value });
    const r = await api("GET", `/vat?${q}`);
    sumBody.replaceChildren(
      el(
        "tr",
        {},
        el("td", { text: "매출 (판매 전표)" }),
        el("td", { class: "num", text: fmt(r.sales.count) }),
        el("td", { class: "num", text: fmt(r.sales.supply) }),
        el("td", { class: "num", text: fmt(r.sales.vat) })
      ),
      el(
        "tr",
        {},
        el("td", { text: "매입 (구매 전표)" }),
        el("td", { class: "num", text: fmt(r.purchases.count) }),
        el("td", { class: "num", text: fmt(r.purchases.supply) }),
        el("td", { class: "num", text: fmt(r.purchases.vat) })
      )
    );
    const amount =
      r.payable > 0 ? `납부할 세액 ${fmt(r.payable)}원` : r.payable < 0 ? `환급받을 세액 ${fmt(-r.payable)}원` : "납부/환급할 세액이 없습니다";
    status.className = "msg ok";
    status.textContent = `${amount}  (매출세액 ${fmt(r.sales.vat)} − 매입세액 ${fmt(r.purchases.vat)})`;
    salesBody.replaceChildren(...docRows(r.sales_docs));
    purchaseBody.replaceChildren(...docRows(r.purchase_docs));
  }

  const reload = () => load().catch(showError);
  fromInput.addEventListener("change", reload);
  toInput.addEventListener("change", reload);

  view.replaceChildren(
    el(
      "div",
      { class: "card" },
      el("div", { class: "form-grid" }, field("시작일", fromInput), field("종료일", toInput))
    ),
    el("div", { class: "toolbar" }, status),
    el("h3", { text: "신고 요약" }),
    grid(["구분", "건수", "공급가액", "세액"], [1, 2, 3], sumBody),
    el("h3", { text: "매출 전표" }),
    grid(["전표번호", "일자", "거래처", "공급가액", "세액", "합계"], [3, 4, 5], salesBody),
    el("h3", { text: "매입 전표" }),
    grid(["전표번호", "일자", "공급처", "공급가액", "세액", "합계"], [3, 4, 5], purchaseBody),
    msg
  );
  await load().catch(showError);
}

// ---------- 재고수불부: 품목별 기초 / 입고 / 출고 / 기말, 품목을 고르면 거래별 잔액 ----------
async function stockLedgerPage(view) {
  setTitle("재고수불부");
  const items = await api("GET", "/items");
  const itemSel = el("select", {}, [
    el("option", { value: "", text: "-- 전체 품목 --" }),
    ...items.map((i) => el("option", { value: i.id, text: `${i.name} (${i.code})` })),
  ]);
  const fromInput = el("input", { type: "date", value: today().slice(0, 8) + "01" });
  const toInput = el("input", { type: "date", value: today() });
  const msg = el("div", { class: "msg" });
  const summaryBody = el("tbody");
  const detailBody = el("tbody");
  const dash = (n) => (n ? fmt(n) : "");

  function showError(e) {
    msg.className = "msg error";
    msg.textContent = e.message;
  }

  async function load() {
    msg.className = "msg";
    msg.textContent = "";
    const q = new URLSearchParams({ from: fromInput.value, to: toInput.value });
    if (itemSel.value) q.set("item_id", itemSel.value);
    const r = await api("GET", `/stock-ledger?${q}`);
    summaryBody.replaceChildren(
      ...(r.rows.length
        ? r.rows.map((row) =>
            el(
              "tr",
              {},
              el("td", { text: row.code }),
              el("td", { text: row.name }),
              el("td", { text: row.unit }),
              el("td", { class: "num", text: fmt(row.opening) }),
              el("td", { class: "num", text: dash(row.inbound) }),
              el("td", { class: "num", text: dash(row.outbound) }),
              el("td", { class: "num" + (row.closing < 0 ? " neg" : ""), text: fmt(row.closing) })
            )
          )
        : [el("tr", {}, el("td", { class: "empty", colspan: 7, text: "데이터가 없습니다." }))])
    );

    if (!itemSel.value) {
      detailBody.replaceChildren(
        el("tr", {}, el("td", { class: "empty", colspan: 5, text: "품목을 선택하면 거래별 내역과 잔액이 표시됩니다." }))
      );
      return;
    }
    const opening = r.rows.length ? r.rows[0].opening : 0;
    const body = [
      el(
        "tr",
        {},
        el("td", { text: "" }),
        el("td", { text: "기초잔액" }),
        el("td", { class: "num", text: "" }),
        el("td", { class: "num", text: "" }),
        el("td", { class: "num", text: fmt(opening) })
      ),
    ];
    for (const d of r.detail) {
      body.push(
        el(
          "tr",
          {},
          el("td", { text: d.date }),
          el("td", { text: d.kind }),
          el("td", { class: "num", text: dash(d.inbound) }),
          el("td", { class: "num", text: dash(d.outbound) }),
          el("td", { class: "num", text: fmt(d.balance) })
        )
      );
    }
    if (!r.detail.length) {
      body.push(el("tr", {}, el("td", { class: "empty", colspan: 5, text: "해당 기간에 거래가 없습니다." })));
    }
    detailBody.replaceChildren(...body);
  }

  const reload = () => load().catch(showError);
  itemSel.addEventListener("change", reload);
  fromInput.addEventListener("change", reload);
  toInput.addEventListener("change", reload);

  view.replaceChildren(
    el(
      "div",
      { class: "card" },
      el("div", { class: "form-grid" }, field("품목", itemSel), field("시작일", fromInput), field("종료일", toInput))
    ),
    el("h3", { text: "품목별 수불" }),
    el(
      "div",
      { class: "table-wrap" },
      el(
        "table",
        { class: "grid" },
        el(
          "thead",
          {},
          el(
            "tr",
            {},
            ["품목코드", "품목명", "단위", "기초", "입고", "출고", "기말"].map((t, i) =>
              el("th", { class: i >= 3 ? "num" : "", text: t })
            )
          )
        ),
        summaryBody
      )
    ),
    el("h3", { text: "거래별 내역 (품목 선택 시)" }),
    el(
      "div",
      { class: "table-wrap" },
      el(
        "table",
        { class: "grid" },
        el(
          "thead",
          {},
          el(
            "tr",
            {},
            ["일자", "구분", "입고", "출고", "잔액"].map((t, i) => el("th", { class: i >= 2 ? "num" : "", text: t }))
          )
        ),
        detailBody
      )
    ),
    msg
  );
  await load().catch(showError);
}

// ---------- 기간 집계 리포트 (이익관리, 매출매입거래): 기간 안의 행과 합계 ----------
// 안내만 보여 주는 화면 (자동 처리되어 별도 작업이 없는 메뉴용)
function noticePage(title, text) {
  return async function (view) {
    setTitle(title);
    view.replaceChildren(el("div", { class: "card placeholder", text }));
  };
}

// ---------- 데이터 파일: CSV 읽기 / 내려받기 / 전체 백업 ----------
function parseCsv(text) {
  const rows = [];
  let row = [];
  let cur = "";
  let quoted = false;
  for (let i = 0; i < text.length; i++) {
    const ch = text[i];
    if (quoted) {
      if (ch === '"' && text[i + 1] === '"') {
        cur += '"';
        i++;
      } else if (ch === '"') quoted = false;
      else cur += ch;
    } else if (ch === '"') quoted = true;
    else if (ch === ",") {
      row.push(cur);
      cur = "";
    } else if (ch === "\n" || ch === "\r") {
      if (ch === "\r" && text[i + 1] === "\n") i++;
      row.push(cur);
      rows.push(row);
      row = [];
      cur = "";
    } else cur += ch;
  }
  if (cur !== "" || row.length) {
    row.push(cur);
    rows.push(row);
  }
  return rows.filter((r) => r.some((c) => c.trim() !== ""));
}

const csvCell = (v) => {
  const s = v === null || v === undefined ? "" : String(v);
  return /[",\r\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
};

function downloadText(name, type, text) {
  const url = URL.createObjectURL(new Blob([text], { type }));
  const a = el("a", { href: url, download: name });
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function showMsg(msg, ok, text) {
  msg.className = ok ? "msg ok" : "msg error";
  msg.textContent = text;
}

// 데이터수집: CSV 붙여넣기. 같은 code 가 있으면 수정하고, 없으면 등록합니다.
async function importPage(view) {
  setTitle("데이터수집");
  const meta = await api("GET", "/meta");
  const kindSel = el(
    "select",
    {},
    Object.entries(meta).map(([k, m]) => el("option", { value: k, text: `${m.label} (${k})` }))
  );
  const area = el("textarea", {
    rows: "12",
    style: "width:100%",
    placeholder: "첫 줄: 필드명 (예: code,name,unit)\n둘째 줄부터: 데이터\n같은 code 가 있으면 수정하고, 없으면 새로 등록합니다.\n품목·거래처 등 참조 필드는 ID 숫자로 넣어야 합니다.",
  });
  const msg = el("div", { class: "msg" });
  const result = el("div", { class: "msg" });

  async function run() {
    result.textContent = "";
    result.className = "msg";
    const kind = kindSel.value;
    const fields = meta[kind].fields;
    const rows = parseCsv(area.value);
    if (rows.length < 2) throw new Error("첫 줄은 필드명, 둘째 줄부터 데이터가 필요합니다.");
    const header = rows[0].map((h) => h.trim());
    if (!header.includes("code")) throw new Error("필드명에 code 열이 있어야 합니다.");
    const unknown = header.filter((h) => !fields.includes(h));
    if (unknown.length) throw new Error(`알 수 없는 필드: ${unknown.join(", ")} (가능한 필드: ${fields.join(", ")})`);

    const byCode = new Map((await api("GET", `/${kind}`)).map((r) => [r.code, r]));
    let created = 0;
    let updated = 0;
    const errors = [];
    for (let n = 1; n < rows.length; n++) {
      const data = {};
      header.forEach((h, i) => (data[h] = (rows[n][i] ?? "").trim()));
      const code = data.code;
      const base = byCode.get(code);
      try {
        if (base) {
          const body = {};
          for (const f of fields) body[f] = base[f] ?? "";
          Object.assign(body, data);
          const saved = await api("PUT", `/${kind}/${base.id}`, body);
          byCode.set(code, saved);
          updated++;
        } else {
          const saved = await api("POST", `/${kind}`, data);
          byCode.set(code, saved);
          created++;
        }
      } catch (e) {
        errors.push(`${n + 1}행 (${code || "코드 없음"}): ${e.message}`);
      }
    }
    result.className = errors.length ? "msg error" : "msg ok";
    result.textContent = `등록 ${created}건, 수정 ${updated}건${errors.length ? `, 실패 ${errors.length}건` : ""}`;
    if (errors.length) result.append(el("pre", { text: errors.join("\n") }));
  }

  view.replaceChildren(
    el("div", { class: "card" }, el("div", { class: "form-grid" }, field("대상", kindSel))),
    el("div", { class: "card" }, area),
    el(
      "div",
      { class: "actions" },
      msg,
      el("button", {
        class: "btn primary",
        text: "가져오기",
        onclick: () => run().catch((e) => showMsg(msg, false, e.message)),
      })
    ),
    result
  );
}

// 데이터내보내기: 선택한 기준정보를 CSV 파일로 내려받습니다.
async function exportPage(view) {
  setTitle("데이터내보내기");
  const meta = await api("GET", "/meta");
  const kindSel = el(
    "select",
    {},
    Object.entries(meta).map(([k, m]) => el("option", { value: k, text: `${m.label} (${k})` }))
  );
  const msg = el("div", { class: "msg" });

  async function run() {
    const kind = kindSel.value;
    const rows = await api("GET", `/${kind}`);
    const fields = meta[kind].fields;
    const lines = [fields, ...rows.map((r) => fields.map((f) => r[f]))];
    const csv = lines.map((line) => line.map(csvCell).join(",")).join("\r\n");
    downloadText(`${kind}.csv`, "text/csv;charset=utf-8", "﻿" + csv);
    showMsg(msg, true, `${rows.length}건을 내려받았습니다.`);
  }

  view.replaceChildren(
    el("div", { class: "card" }, el("div", { class: "form-grid" }, field("대상", kindSel))),
    el(
      "div",
      { class: "actions" },
      msg,
      el("button", { class: "btn primary", text: "CSV 내려받기", onclick: () => run().catch((e) => showMsg(msg, false, e.message)) })
    )
  );
}

// 다운로드: 기준정보와 전표(줄 포함), 회계전표를 한 개의 JSON 파일로 백업합니다.
async function backupPage(view) {
  setTitle("다운로드");
  const msg = el("div", { class: "msg" });

  async function run() {
    showMsg(msg, true, "내보내는 중입니다…");
    const meta = await api("GET", "/meta");
    const data = {};
    for (const kind of Object.keys(meta)) data[kind] = await api("GET", `/${kind}`);
    for (const kind of ["sales", "purchases", "vouchers"]) {
      const list = await api("GET", `/${kind}`);
      data[kind] = await Promise.all(list.map((d) => api("GET", `/${kind}/${d.id}`)));
    }
    const text = JSON.stringify({ exported_at: new Date().toISOString(), data }, null, 2);
    downloadText(`erp-backup-${today()}.json`, "application/json;charset=utf-8", text);
    showMsg(msg, true, "백업 파일을 내려받았습니다.");
  }

  view.replaceChildren(
    el(
      "div",
      { class: "card" },
      el("p", {
        text: "기준정보(품목·거래처·계정과목 등), 판매·구매 전표(품목 줄 포함), 회계전표(차대 줄 포함)를 JSON 파일 하나로 저장합니다.",
      })
    ),
    el(
      "div",
      { class: "actions" },
      msg,
      el("button", { class: "btn primary", text: "전체 데이터 백업 (JSON)", onclick: () => run().catch((e) => showMsg(msg, false, e.message)) })
    )
  );
}

// ---------- 페이지 등록 ----------
// ---------- 여러 전표 인쇄: 한 장씩 페이지를 나눠 찍습니다 ----------
// 미리보기 화면의 칸 위치를 그대로 엑셀 격자로 옮깁니다.
// 화면에 보이는 모든 칸의 가장자리를 열·행 경계로 쓰므로, 머리글 표와 품목 표가 화면과 같은 자리에 놓입니다.
function printSheetGrid(sheet) {
  // 가장자리가 이 픽셀 안에 있으면 같은 경계로 봅니다 (테두리·반올림 차이 흡수)
  const TOL_X = 5;
  const TOL_Y = 2.5;
  const MIN_COL_PX = 12;
  const MIN_ROW_PX = 3;
  const rgbToHex = (color) => {
    const m = /rgba?\((\d+),\s*(\d+),\s*(\d+)(?:,\s*([\d.]+))?\)/.exec(color || "");
    if (!m || (m[4] !== undefined && Number(m[4]) === 0)) return null;
    return [m[1], m[2], m[3]].map((n) => Number(n).toString(16).padStart(2, "0")).join("").toUpperCase();
  };
  const valueOf = (node) => {
    const text = node.textContent.replace(/\s+/g, " ").trim();
    return node.classList.contains("num") && /^-?[\d,]+(\.\d+)?$/.test(text) ? Number(text.replace(/,/g, "")) : text;
  };
  const items = [];
  sheet.querySelectorAll("td, th, h2, .ps-approval").forEach((node) => {
    const rect = node.getBoundingClientRect();
    if (rect.width < 1 || rect.height < 1) return;
    const cs = getComputedStyle(node);
    const isCell = node.tagName === "TD" || node.tagName === "TH";
    const s = {};
    if (isCell) s.border = 1;
    if (Number(cs.fontWeight) >= 600) s.b = 1;
    const bg = rgbToHex(cs.backgroundColor);
    if (bg && bg !== "FFFFFF") s.bg = bg;
    if (cs.textAlign === "right" || cs.textAlign === "end") s.h = "right";
    else if (cs.textAlign === "center") s.h = "center";
    if (node.tagName === "TD") s.wrap = 1;
    const pt = parseFloat(cs.fontSize) * 0.75;
    if (pt) s.sz = Math.max(6, Math.min(24, Math.round(pt * 2) / 2));
    items.push({
      l: rect.left, r: rect.right, t: rect.top, b: rect.bottom,
      v: isCell ? valueOf(node) : node.textContent.replace(/\s+/g, " ").trim(),
      s,
    });
  });
  // 가장자리 값을 모아 경계 목록을 만듭니다 (TOL 이내는 같은 경계)
  const bounds = (vals, tol) => {
    const out = [];
    vals.slice().sort((a, b) => a - b).forEach((v) => {
      if (!out.length || v - out[out.length - 1] > tol) out.push(v);
    });
    return out;
  };
  const nearest = (list, v) => {
    let best = 0;
    let gap = Infinity;
    list.forEach((b, i) => {
      if (Math.abs(b - v) < gap) {
        gap = Math.abs(b - v);
        best = i;
      }
    });
    return best;
  };
  // 너무 얇은 열·행(칸 사이 빈틈)은 옆 경계에 붙입니다. 바깥 가장자리는 그대로 둡니다.
  const thin = (list, minSize) => {
    const out = [list[0]];
    for (let i = 1; i < list.length; i++) {
      if (list[i] - out[out.length - 1] >= minSize) out.push(list[i]);
      else if (i === list.length - 1) out[out.length - 1] = list[i];
    }
    return out;
  };
  const xb = thin(bounds(items.flatMap((it) => [it.l, it.r]), TOL_X), MIN_COL_PX);
  const yb = thin(bounds(items.flatMap((it) => [it.t, it.b]), TOL_Y), MIN_ROW_PX);
  const nCols = Math.max(0, xb.length - 1);
  const nRows = Math.max(0, yb.length - 1);
  const grid = Array.from({ length: nRows }, () => new Array(nCols));
  const merges = [];
  items.forEach((it) => {
    const c0 = nearest(xb, it.l);
    const r0 = nearest(yb, it.t);
    const c1 = Math.max(c0, Math.min(nCols - 1, nearest(xb, it.r) - 1));
    const r1 = Math.max(r0, Math.min(nRows - 1, nearest(yb, it.b) - 1));
    for (let r = r0; r <= r1; r++) {
      for (let c = c0; c <= c1; c++) {
        grid[r][c] = { v: r === r0 && c === c0 ? it.v : "", s: it.s };
      }
    }
    if (r1 > r0 || c1 > c0) merges.push([r0, c0, r1, c1]);
  });
  const rows = grid.map((row) => Array.from({ length: nCols }, (_, c) => row[c] || { v: "", s: {} }));
  const cols = Array.from({ length: nCols }, (_, c) => Math.max(1, Math.round(((xb[c + 1] - xb[c] - 5) / 7) * 10) / 10));
  const heights = Array.from({ length: nRows }, (_, r) => Math.min(409, Math.max(1, Math.round((yb[r + 1] - yb[r]) * 0.75 * 2) / 2)));
  return { rows, merges, cols, heights };
}

// 지금 미리보기 양식을 엑셀(.xlsx)로 내려받습니다 (화면과 같은 칸 위치·글자 크기·배경·테두리 포함)
async function downloadSheetXlsx(sheet, fileName, note) {
  note.textContent = "";
  const grid = printSheetGrid(sheet);
  try {
    const res = await fetch("/api/xlsx", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ headers: [], rows: grid.rows, cols: grid.cols, merges: grid.merges, heights: grid.heights }),
    });
    if (!res.ok) throw new Error("엑셀 파일을 만들지 못했습니다.");
    const url = URL.createObjectURL(await res.blob());
    const a = el("a", { href: url, download: fileName });
    document.body.append(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  } catch (e) {
    note.textContent = e.message;
  }
}

async function printSheets(docs, opts = {}) {
  // 인쇄 전에 미리보기 창을 먼저 띄웁니다. 양식·크기를 고른 뒤 미리보기의 인쇄 버튼을 눌러야 인쇄됩니다.
  document.getElementById("print-preview")?.remove();
  const company = await api("GET", "/company").then((list) => list[0] || {}).catch(() => ({}));
  const state = { form: opts.form || "order", size: opts.size || "full" };
  const sheet = el("div", { id: "print-sheet" });
  const render = () => {
    sheet.replaceChildren();
    for (const doc of docs) fillPrintSheet(sheet, doc, company, { ...opts, form: state.form, size: state.size });
    sizeSel.hidden = !SIZE_CHOICE_FORMS.includes(state.form);
  };
  const note = el("span", { class: "pp-msg" });
  let preview;
  const onKey = (e) => {
    if (e.key === "Escape") close();
  };
  const close = () => {
    preview.remove();
    document.removeEventListener("keydown", onKey);
  };
  const printNow = async () => {
    note.textContent = "";
    try {
      if (opts.onPrint) await opts.onPrint();
    } catch (e) {
      note.textContent = e.message;
      return;
    }
    window.print();
  };
  const sizeSel = el(
    "select",
    { class: "pp-select", onchange: () => { state.size = sizeSel.value; render(); } },
    el("option", { value: "full", text: "기존 크기 (한 장씩)" }),
    el("option", { value: "half", text: "작게 (한 장에 2부)" })
  );
  sizeSel.value = state.size;
  const formSel = opts.forms
    ? el(
        "select",
        { class: "pp-select", onchange: () => { state.form = formSel.value; render(); } },
        ...opts.forms.map((f) => el("option", { value: f.value, text: f.label }))
      )
    : null;
  if (formSel) formSel.value = state.form;
  preview = el(
    "div",
    { id: "print-preview" },
    el(
      "div",
      { class: "pp-bar" },
      el("span", { class: "pp-title", text: "인쇄 미리보기" }),
      formSel,
      sizeSel,
      note,
      el("span", { class: "pp-spacer" }),
      el("button", {
        class: "pp-btn",
        text: "엑셀",
        onclick: () => {
          const docNo = docs.length === 1 ? docs[0].doc_no || "" : "";
          const base = [PRINT_TITLES[state.form] || "거래명세서", docNo].filter(Boolean).join("_").replace(/\s+/g, "");
          downloadSheetXlsx(sheet, `${base}.xlsx`, note);
        },
      }),
      el("button", { class: "pp-btn", text: "닫기", onclick: close }),
      el("button", { class: "pp-btn primary", text: "인쇄", onclick: printNow })
    ),
    el("div", { class: "pp-scroll" }, sheet)
  );
  render();
  document.body.append(preview);
  document.addEventListener("keydown", onKey);
}

// ---------- 전표 목록 (체크박스): 인쇄·회계 반영처럼 고른 전표로 작업하는 화면 ----------
// cfg: { title, path, columns: [{label, key|render, num}], searchFields: ["partner","item","doc"],
//        defaultChecked, note, actions: [{label, primary, run(rows)}], onNew(ctx) }
const SEARCH_LABELS = {
  partner: ["거래처", "거래처명"],
  item: ["품목", "품목명"],
  doc: ["전표번호", "예: 2032-07-10"],
};

function selectListPage(loadedCfg) {
  const cfg = { searchFields: [], ...loadedCfg };
  return async function (view) {
    setTitle(cfg.title);
    const filters = { from: today().slice(0, 8) + "01", to: today(), partner: "", item: "", doc: "" };
    let rows = [];
    const selected = new Set();
    const msg = el("div", { class: "msg" });
    const body = el("tbody");
    const countEl = el("span", { class: "count-note" });
    const periodLabel = el("span", { class: "period-label", onclick: () => openSearch(), title: "눌러서 기간·조건 정하기 (F3)" });
    const paintPeriod = () => {
      periodLabel.textContent = `${filters.from.replaceAll("-", "/")} ~ ${filters.to.replaceAll("-", "/")}`;
    };
    const pg = pager(() => render());
    const allBox = el("input", {
      type: "checkbox",
      onchange: (e) => {
        selected.clear();
        if (e.target.checked) rows.forEach((r) => selected.add(r.id));
        render();
      },
    });

    const fromInput = el("input", { type: "date", value: filters.from, onchange: () => load() });
    const toInput = el("input", { type: "date", value: filters.to, onchange: () => load() });

    function openSearch() {
      const fields = [{ key: "period", label: "기준일자", type: "range" }].concat(
        cfg.searchFields.map((k) => ({ key: k, label: SEARCH_LABELS[k][0], placeholder: SEARCH_LABELS[k][1] }))
      );
      const values = { period: { from: filters.from, to: filters.to } };
      for (const k of cfg.searchFields) values[k] = filters[k];
      openSearchDialog({
        title: cfg.title,
        fields,
        values,
        periods: true,
        onApply: (v) => {
          filters.from = v.period.from;
          filters.to = v.period.to;
          fromInput.value = v.period.from;
          toInput.value = v.period.to;
          for (const k of cfg.searchFields) filters[k] = v[k];
          load();
        },
      });
    }
    const searchBtn = el("button", { class: "btn small primary", text: "Search(F3)", onclick: openSearch });

    const onKey = (e) => {
      if (!view.isConnected) {
        document.removeEventListener("keydown", onKey);
        return;
      }
      if (document.querySelector(".modal-overlay")) return;
      if (e.key === "F3") {
        e.preventDefault();
        openSearch();
      } else if (e.key === "F2" && cfg.onNew) {
        e.preventDefault();
        cfg.onNew({ reload: load });
      }
    };
    document.addEventListener("keydown", onKey);

    function updateCount() {
      allBox.checked = rows.length > 0 && selected.size === rows.length;
      countEl.textContent = `선택 ${selected.size}건 / 전체 ${rows.length}건`;
    }

    function render() {
      const shown = pg.slice(rows);
      const trs = shown.length
        ? shown.map((r) => {
            const box = el("input", {
              type: "checkbox",
              checked: selected.has(r.id),
              onchange: (e) => {
                if (e.target.checked) selected.add(r.id);
                else selected.delete(r.id);
                updateCount();
              },
            });
            return el(
              "tr",
              {},
              el("td", { class: "chk" }, box),
              cfg.columns.map((c) =>
                el("td", {
                  class: c.num ? "num" : c.class || "",
                  text: c.render ? c.render(r) : c.num ? fmt(r[c.key]) : r[c.key] ?? "",
                })
              )
            );
          })
        : [el("tr", {}, el("td", { class: "empty", colspan: cfg.columns.length + 1, text: "조건에 맞는 전표가 없습니다." }))];
      body.replaceChildren(...trs);
      updateCount();
    }

    async function load() {
      msg.className = "msg";
      msg.textContent = "";
      paintPeriod();
      const q = new URLSearchParams({ from: filters.from, to: filters.to });
      for (const k of cfg.searchFields) if (filters[k]) q.set(k, filters[k]);
      try {
        const res = await api("GET", `${cfg.path}?${q}`);
        rows = Array.isArray(res) ? res : res.rows;
        pg.setTotal(rows.length);
        selected.clear();
        if (cfg.defaultChecked) rows.forEach((r) => selected.add(r.id));
        render();
      } catch (e) {
        msg.className = "msg error";
        msg.textContent = e.message;
      }
    }

    const barButtons = (cfg.actions || []).map((a) =>
      el("button", {
        class: "btn" + (a.primary ? " primary" : ""),
        text: a.label,
        onclick: async () => {
          const chosen = rows.filter((r) => selected.has(r.id));
          if (!chosen.length) {
            msg.className = "msg error";
            msg.textContent = "선택한 전표가 없습니다.";
            return;
          }
          msg.className = "msg";
          msg.textContent = "";
          try {
            const note = await a.run(chosen);
            await load();
            if (note) msg.textContent = note;
          } catch (e) {
            msg.className = "msg error";
            msg.textContent = e.message;
          }
        },
      })
    );

    setTitleTools(searchBtn);
    view.replaceChildren(
      el("div", { class: "list-head" }, el("div", { class: "list-left" }, pg.node, countEl), periodLabel),
      cfg.note ? el("p", { class: "msg", text: cfg.note }) : null,
      msg,
      el(
        "div",
        { class: "table-wrap" },
        el(
          "table",
          { class: "grid" },
          el(
            "thead",
            {},
            el("tr", {}, el("th", { class: "chk" }, allBox), cfg.columns.map((c) => el("th", { class: c.num ? "num" : "", text: c.label })))
          ),
          body
        )
      ),
      el(
        "div",
        { class: "actions bar-left" },
        cfg.onNew ? el("button", { class: "btn primary", text: "신규(F2)", onclick: () => cfg.onNew({ reload: load }) }) : null,
        barButtons
      )
    );
    await load();
  };
}

// 판매 전표 목록의 공통 열 (일자-No., 거래처명, 품목명 요약, 합계)
const SALE_LIST_COLUMNS = [
  { label: "일자-No.", render: (r) => `${r.date} · ${r.doc_no}`, class: "doc-link" },
  { label: "거래처명", key: "partner_name" },
  { label: "품목명(요약)", render: (r) => (r.line_count > 1 ? `${r.first_item} 외 ${r.line_count - 1}건` : r.first_item || "") },
  { label: "합계", key: "total", num: true },
];

// 선택한 판매 전표를 한 번에 인쇄합니다 (거래명세서 / 출하지시서)
function salePrintListPage(title, printOpts) {
  return selectListPage({
    title,
    path: "/sales",
    searchFields: ["partner", "item", "doc"],
    columns: SALE_LIST_COLUMNS,
    actions: [
      {
        label: "선택 인쇄",
        primary: true,
        run: async (chosen) => {
          const docs = [];
          for (const r of chosen) docs.push(await api("GET", `/sales/${r.id}`));
          await printSheets(docs, printOpts);
        },
      },
    ],
  });
}

// 수금 등록 창: 거래처·수금액을 적으면 수금 전표와 회계 전표(보통예금 / 외상매출금)를 함께 만듭니다
function openReceiptForm(onSaved) {
  if (document.querySelector(".modal-overlay")) return;
  const dateInput = el("input", { type: "date", value: today() });
  // 거래처는 이름이나 코드를 쳐서 고릅니다 (거래처가 많아서 목록 선택 대신 검색)
  const partnerInput = el("input", { type: "search", placeholder: "거래처명 또는 코드 입력" });
  const suggestBox = el("div", { class: "suggest" });
  let partners = [];
  let partnerId = "";
  const pickPartner = (p) => {
    partnerId = p.id;
    partnerInput.value = p.name;
    suggestBox.hidden = true;
  };
  const paintPartnerSuggest = () => {
    const v = partnerInput.value.trim().toLowerCase();
    const hits = v
      ? partners.filter((p) => p.name.toLowerCase().includes(v) || String(p.code || "").toLowerCase().includes(v)).slice(0, 30)
      : [];
    suggestBox.replaceChildren(
      ...hits.map((p) =>
        el("div", {
          class: "suggest-item",
          text: `${p.name} (${p.code})`,
          onmousedown: (e) => {
            e.preventDefault();
            pickPartner(p);
          },
        })
      )
    );
    suggestBox.hidden = hits.length === 0;
  };
  partnerInput.addEventListener("input", () => {
    partnerId = "";
    paintPartnerSuggest();
  });
  partnerInput.addEventListener("blur", () => setTimeout(() => (suggestBox.hidden = true), 150));
  partnerInput.addEventListener("keydown", (e) => {
    if (e.key !== "Enter" || partnerId) return;
    e.preventDefault();
    const first = partners.find((p) => p.name === partnerInput.value.trim() || String(p.code) === partnerInput.value.trim());
    if (first) pickPartner(first);
    else paintPartnerSuggest();
  });
  const amountInput = el("input", { type: "number", min: "0", step: "any", placeholder: "수금액" });
  const memoInput = el("input", { type: "text", placeholder: "적요" });
  const msg = el("div", { class: "msg" });
  let overlay = null;
  const close = () => {
    overlay?.remove();
    document.removeEventListener("keydown", onKey);
  };
  const onKey = (e) => {
    if (e.key === "Escape") close();
  };
  async function save() {
    msg.className = "msg";
    msg.textContent = "";
    try {
      await api("POST", "/receipts", {
        date: dateInput.value,
        partner_id: partnerId,
        amount: amountInput.value,
        memo: memoInput.value,
      });
      close();
      onSaved();
    } catch (e) {
      msg.className = "msg error";
      msg.textContent = e.message;
    }
  }
  amountInput.addEventListener("keydown", (e) => {
    if (e.key === "Enter") save();
  });
  const modal = el(
    "div",
    { class: "modal" },
    el("div", { class: "modal-head" }, el("span", { text: "수금 등록" }), el("button", { type: "button", text: "✕", onclick: close })),
    el(
      "div",
      { class: "modal-body" },
      el("div", { class: "filter-grid" },
        el("label", {}, el("span", { text: "일자" }), dateInput),
        el("label", {}, el("span", { text: "거래처" }), el("div", { class: "suggest-wrap" }, partnerInput, suggestBox)),
        el("label", {}, el("span", { text: "수금액" }), amountInput),
        el("label", {}, el("span", { text: "적요" }), memoInput)
      ),
      msg
    ),
    el(
      "div",
      { class: "modal-foot" },
      el("button", { class: "btn small", type: "button", text: "취소", onclick: close }),
      el("button", { class: "btn primary", type: "button", text: "저장", onclick: save })
    )
  );
  overlay = el("div", { class: "modal-overlay", onclick: (e) => e.target === overlay && close() }, modal);
  document.body.append(overlay);
  document.addEventListener("keydown", onKey);
  api("GET", "/partners")
    .then((list) => {
      partners = list;
    })
    .catch((e) => {
      msg.className = "msg error";
      msg.textContent = e.message;
    });
  partnerInput.focus();
}

// 수금현황: 기간의 수금 목록, 신규(F2)로 수금 등록, 선택 삭제
function receiptsPage() {
  return selectListPage({
    title: "수금현황",
    path: "/receipts",
    searchFields: ["partner"],
    columns: [
      { label: "일자-No.", render: (r) => `${r.date} · ${r.doc_no}`, class: "doc-link" },
      { label: "거래처명", key: "partner_name" },
      { label: "수금액", key: "amount", num: true },
      { label: "적요", key: "memo" },
    ],
    onNew: ({ reload }) => openReceiptForm(reload),
    actions: [
      {
        label: "선택 삭제",
        run: async (chosen) => {
          if (!confirm(`${chosen.length}건을 삭제합니다. 연결된 회계 전표도 함께 지워집니다. 계속할까요?`)) return null;
          for (const r of chosen) await api("DELETE", `/receipts/${r.id}`);
          return `${chosen.length}건을 삭제했습니다.`;
        },
      },
    ],
  });
}

// 판매일괄회계반영: 아직 반영하지 않은 판매를 골라 한 번에 회계 전표로 반영합니다 (연결된 주문서는 완료)
function saleBatchPage() {
  return selectListPage({
    title: "판매일괄회계반영",
    path: "/sales-batch",
    defaultChecked: true,
    note: "아직 일괄 반영하지 않은 판매 전표입니다. 선택 회계반영을 하면 회계 전표가 맞춰지고, 연결된 주문서는 완료가 됩니다.",
    columns: [
      { label: "일자-No.", render: (r) => `${r.date} · ${r.doc_no}`, class: "doc-link" },
      { label: "거래처명", key: "partner_name" },
      { label: "전표 합계", key: "total", num: true },
      { label: "회계 전표 금액", key: "voucher_total", num: true },
      { label: "상태", key: "status" },
    ],
    actions: [
      {
        label: "선택 회계반영",
        primary: true,
        run: async (chosen) => {
          const res = await api("POST", "/sales-reflect", { ids: chosen.map((r) => r.id) });
          return `${res.reflected}건을 회계 전표에 반영했습니다.`;
        },
      },
    ],
  });
}

// 판매단가일괄변경: 품목의 판매단가를 금액 또는 비율로 한 번에 바꿉니다 (이미 저장된 판매 전표는 그대로)
function salePriceBulkPage() {
  return async function (view) {
    setTitle("판매단가일괄변경");
    const modeSel = el(
      "select",
      {},
      [["add", "금액 더하기"], ["sub", "금액 빼기"], ["up", "인상 (%)"], ["down", "인하 (%)"]].map(([v, t]) =>
        el("option", { value: v, text: t })
      )
    );
    const valueInput = el("input", { type: "number", min: "0", step: "any", value: "0" });
    const msg = el("div", { class: "msg" });
    const body = el("tbody");
    const countEl = el("span", { class: "count-note" });
    let items = [];
    const selected = new Set();
    const allBox = el("input", {
      type: "checkbox",
      onchange: (e) => {
        selected.clear();
        if (e.target.checked) items.forEach((x) => selected.add(x.id));
        paint();
      },
    });

    // 서버(bulk_sale_price)와 같은 계산: 0원 아래로 내려가지 않고 소수 둘째 자리까지
    const newPrice = (p, mode, v) => {
      let n = p;
      if (mode === "add") n = p + v;
      else if (mode === "sub") n = p - v;
      else if (mode === "up") n = p * (1 + v / 100);
      else n = p * (1 - v / 100);
      return Math.max(0, Math.round(n * 100) / 100);
    };

    function paint() {
      const mode = modeSel.value;
      const v = Number(valueInput.value) || 0;
      const trs = items.length
        ? items.map((x) => {
            const box = el("input", {
              type: "checkbox",
              checked: selected.has(x.id),
              onchange: (e) => {
                if (e.target.checked) selected.add(x.id);
                else selected.delete(x.id);
                paint();
              },
            });
            return el(
              "tr",
              {},
              el("td", { class: "chk" }, box),
              el("td", { text: x.code }),
              el("td", { text: x.name }),
              el("td", { text: x.spec || "" }),
              el("td", { text: x.unit || "" }),
              el("td", { class: "num", text: fmt(x.sale_price) }),
              el("td", { class: "num", text: selected.has(x.id) ? fmt(newPrice(x.sale_price, mode, v)) : "" })
            );
          })
        : [el("tr", {}, el("td", { class: "empty", colspan: 7, text: "등록된 품목이 없습니다." }))];
      body.replaceChildren(...trs);
      allBox.checked = items.length > 0 && selected.size === items.length;
      countEl.textContent = `선택 ${selected.size}건 / 전체 ${items.length}건`;
    }

    async function load() {
      msg.className = "msg";
      msg.textContent = "";
      try {
        items = await api("GET", "/items");
        selected.clear();
        paint();
      } catch (e) {
        msg.className = "msg error";
        msg.textContent = e.message;
      }
    }

    async function apply() {
      const ids = [...selected];
      if (!ids.length) {
        msg.className = "msg error";
        msg.textContent = "변경할 품목을 선택하세요.";
        return;
      }
      if (!confirm(`${ids.length}건의 판매단가를 바꿉니다. 이미 저장된 판매 전표는 바뀌지 않습니다. 계속할까요?`)) return;
      try {
        const res = await api("POST", "/sale-price-bulk", { mode: modeSel.value, value: valueInput.value, ids });
        await load();
        msg.textContent = `${res.changed}건의 판매단가를 바꿨습니다.`;
      } catch (e) {
        msg.className = "msg error";
        msg.textContent = e.message;
      }
    }

    modeSel.addEventListener("change", paint);
    valueInput.addEventListener("input", paint);

    view.replaceChildren(
      el(
        "div",
        { class: "toolbar" },
        el("span", { text: "변경 방식" }),
        modeSel,
        el("span", { text: "값" }),
        valueInput,
        el("span", { class: "hint-note", text: "체크한 품목의 변경 후 단가를 미리 보여 줍니다." }),
        countEl
      ),
      msg,
      el(
        "div",
        { class: "table-wrap" },
        el(
          "table",
          { class: "grid" },
          el(
            "thead",
            {},
            el(
              "tr",
              {},
              el("th", { class: "chk" }, allBox),
              ["품목코드", "품목명", "규격", "단위"].map((h) => el("th", { text: h })),
              el("th", { class: "num", text: "현재 판매단가" }),
              el("th", { class: "num", text: "변경 후 판매단가" })
            )
          ),
          body
        )
      ),
      el("div", { class: "actions bar-left" }, el("button", { class: "btn primary", text: "일괄 적용", onclick: apply }))
    );
    await load();
  };
}

const PAGES = {
  items: masterPage({
    title: "품목등록",
    api: "items",
    deletable: true,
    sortable: true,
    searchPlaceholder: "품목코드/품목명 검색",
    columns: [
      { key: "code", label: "품목코드" },
      { key: "name", label: "품목명" },
      { key: "spec", label: "규격" },
      { key: "unit", label: "단위" },
      { key: "category", label: "분류" },
      { key: "tax_type", label: "과세구분" },
      { key: "source", label: "구분" },
      { key: "purchase_price", label: "구매단가", num: true },
      { key: "sale_price", label: "판매단가", num: true },
    ],
    fields: [
      { key: "code", label: "품목코드", required: true },
      { key: "name", label: "품목명", required: true },
      { key: "spec", label: "규격" },
      { key: "unit", label: "단위", default: "EA" },
      { key: "category", label: "분류" },
      { key: "tax_type", label: "과세구분", options: ["과세", "면세", "영세"], default: "과세" },
      { key: "source", label: "구분", options: ["자생산", "외주구매", "반제품"], default: "자생산" },
      { key: "purchase_price", label: "구매단가", type: "number", default: 0 },
      { key: "sale_price", label: "판매단가", type: "number", default: 0 },
      { key: "memo", label: "비고", wide: true },
    ],
  }),

  partners: masterPage({
    title: "거래처등록",
    api: "partners",
    searchPlaceholder: "거래처코드/거래처명/사업자번호 검색",
    activeFilter: true,
    deletable: true,
    sortable: true,
    tabs: ["기본", "거래처정보", "부가정보"],
    columns: [
      { key: "code", label: "거래처코드" },
      { key: "biz_no", label: "사업자등록번호" },
      { key: "name", label: "거래처명" },
      { key: "ceo", label: "대표자명" },
      { key: "contact", label: "담당자" },
      { key: "phone", label: "전화" },
      { key: "mobile", label: "모바일" },
      { key: "fax", label: "Fax" },
      { key: "address", label: "주소1" },
      { key: "memo", label: "적요" },
      { key: "use_flag", label: "사용구분" },
      { key: "transfer", label: "이체정보", value: (r) => (r.bank_account ? "등록" : "") },
      { key: "first_date", label: "최초등록일" },
    ],
    fields: [
      // 기본 탭
      { key: "code", label: "거래처코드 (비우면 사업자번호 아래 다음 번호로 자동)", tab: "기본" },
      { key: "name", label: "상호(이름)", required: true, tab: "기본" },
      { key: "biz_no", label: "사업자등록번호", tab: "기본" },
      { key: "ceo", label: "대표자명", tab: "기본" },
      { key: "industry", label: "업태", tab: "기본" },
      { key: "business_type", label: "종목", tab: "기본" },
      { key: "phone", label: "전화", tab: "기본" },
      { key: "fax", label: "Fax", tab: "기본" },
      { key: "mobile", label: "모바일", tab: "기본" },
      { key: "email", label: "Email", tab: "기본" },
      { key: "zip", label: "주소1 우편번호", tab: "기본" },
      { key: "address", label: "주소1", wide: true, tab: "기본" },
      { key: "memo", label: "적요", wide: true, tab: "기본" },
      { key: "contact", label: "담당자", tab: "기본" },
      // 거래처정보 탭
      { key: "code_type", label: "거래처코드구분", options: ["사업자등록번호", "비사업자(내국인)", "비사업자(외국인)"], default: "사업자등록번호", tab: "거래처정보" },
      { key: "kind", label: "거래구분", options: ["매출", "매입", "매출매입"], default: "매출", tab: "거래처정보" },
      { key: "tax_partner", label: "세무신고거래처", tab: "거래처정보" },
      { key: "branch_no", label: "종사업장번호", tab: "거래처정보" },
      { key: "use_flag", label: "사용구분", options: ["YES", "NO"], default: "YES", tab: "거래처정보" },
      // 부가정보 탭
      { key: "first_date", label: "최초등록일", type: "date", default: "today", tab: "부가정보" },
      { key: "bank_account", label: "매입처계좌번호", tab: "부가정보" },
      { key: "building", label: "건설사명or아파트명", tab: "부가정보" },
      { key: "special_note", label: "특이사항", wide: true, tab: "부가정보" },
    ],
  }),

  sales: docListPage({
    title: "판매조회",
    api: "sales",
    ecountList: true,
    printForm: "sale",
    printForms: SALE_PRINT_FORMS,
    newHash: "#/sales_input",
    detailHash: "#/sales_input?id=",
    searchTitle: "판매 조회",
    emptyText: "조건에 맞는 판매 전표가 없습니다.",
  }),

  purchase_list: docListPage({
    title: "구매조회",
    api: "purchases",
    newHash: "#/purchases",
    detailHash: "#/purchases?id=",
    searchTitle: "구매 조회",
    emptyText: "조건에 맞는 구매 전표가 없습니다.",
  }),

  sales_input: documentPage({
    title: "판매입력",
    api: "sales",
    listHash: "#/sales",
    partnerKind: "매출",
    partnerLabel: "거래처",
    priceKey: "sale_price",
    typed: true,
    printForm: "sale",
    printForms: SALE_PRINT_FORMS,
    ecountGrid: true,
    headerFields: true,
    warehouseField: true,
  }),

  purchases: documentPage({
    title: "구매입력",
    api: "purchases",
    partnerKind: "매입",
    partnerLabel: "공급처",
    priceKey: "purchase_price",
    printForm: "purchase",
  }),

  orders: orderListPage(),

  orders_input: documentPage({
    title: "주문서",
    api: "orders",
    listHash: "#/orders",
    partnerKind: "매출",
    partnerLabel: "거래처",
    priceKey: "sale_price",
    convertLabel: "판매로 전환",
    orderFields: true,
  }),

  purchase_orders: documentPage({
    title: "발주서",
    api: "purchase-orders",
    partnerKind: "매입",
    partnerLabel: "공급처",
    priceKey: "purchase_price",
    printForm: "purchase_order",
  }),

  purchase_requests: masterPage({
    title: "발주요청",
    api: "purchase_requests",
    searchPlaceholder: "요청번호 검색",
    columns: [
      { key: "code", label: "요청번호" },
      { key: "date", label: "요청일" },
      { key: "item_name", label: "품목" },
      { key: "qty", label: "요청수량", num: true },
      { key: "status", label: "상태" },
      { key: "memo", label: "비고" },
    ],
    fields: [
      { key: "code", label: "요청번호", required: true },
      { key: "date", label: "요청일", type: "date", default: "today", required: true },
      { key: "item_id", label: "품목", ref: "items", required: true },
      { key: "qty", label: "요청수량", type: "number", default: 1, required: true },
      { key: "status", label: "상태", options: ["요청", "승인", "발주완료"], default: "요청" },
      { key: "memo", label: "비고", wide: true },
    ],
  }),

  price_requests: masterPage({
    title: "단가요청",
    api: "price_requests",
    searchPlaceholder: "요청번호 검색",
    columns: [
      { key: "code", label: "요청번호" },
      { key: "date", label: "요청일" },
      { key: "item_name", label: "품목" },
      { key: "partner_name", label: "거래처" },
      { key: "price", label: "요청단가", num: true },
      { key: "status", label: "상태" },
    ],
    fields: [
      { key: "code", label: "요청번호", required: true },
      { key: "date", label: "요청일", type: "date", default: "today", required: true },
      { key: "item_id", label: "품목", ref: "items", required: true },
      { key: "partner_id", label: "거래처", ref: "partners", required: true },
      { key: "price", label: "요청단가", type: "number", default: 0 },
      { key: "status", label: "상태", options: ["요청", "회신", "확정"], default: "요청" },
      { key: "memo", label: "비고", wide: true },
    ],
  }),

  sales_report: periodReportPage({
    title: "판매현황",
    api: "sales-report",
    note: "기간 안의 판매 전표를 품목별로 합계합니다. 금액은 공급가액 기준이며 세액은 따로 표시합니다.",
    columns: [
      { key: "code", label: "품목코드" },
      { key: "name", label: "품목명" },
      { key: "qty", label: "판매수량", num: true, total: true },
      { key: "supply", label: "공급가액", num: true, total: true },
      { key: "vat", label: "부가세", num: true, total: true },
      { key: "total", label: "합계", num: true, total: true },
    ],
  }),

  purchase_report: periodReportPage({
    title: "구매현황",
    api: "purchase-report",
    note: "기간 안의 구매 전표를 품목별로 합계합니다. 금액은 공급가액 기준이며 세액은 따로 표시합니다.",
    columns: [
      { key: "code", label: "품목코드" },
      { key: "name", label: "품목명" },
      { key: "qty", label: "구매수량", num: true, total: true },
      { key: "supply", label: "공급가액", num: true, total: true },
      { key: "vat", label: "부가세", num: true, total: true },
      { key: "total", label: "합계", num: true, total: true },
    ],
  }),

  sale_batch: saleBatchPage(),

  sale_price_bulk: salePriceBulkPage(),

  receipts: receiptsPage(),

  sales_discount: periodReportPage({
    title: "판매할인현황",
    api: "sales-discount",
    note: "품목의 판매단가(기준단가)보다 싸게 판 줄만 모읍니다. 할인액 = (기준단가 - 판매단가) × 수량. 기준단가는 지금의 품목 판매단가라서, 나중에 단가를 바꾸면 값이 달라질 수 있습니다.",
    columns: [
      { key: "date", label: "일자" },
      { key: "doc_no", label: "전표번호" },
      { key: "partner_name", label: "거래처명" },
      { key: "item_code", label: "품목코드" },
      { key: "item_name", label: "품목명" },
      { key: "qty", label: "수량", num: true, total: true },
      { key: "list_price", label: "기준단가", num: true },
      { key: "unit_price", label: "판매단가", num: true },
      { key: "discount", label: "할인액", num: true, total: true },
      { key: "rate", label: "할인율", num: true, format: (v) => `${v}%` },
    ],
  }),

  sales_unreflected: periodReportPage({
    title: "회계미반영현황(판매)",
    api: "sales-unreflected",
    note: "회계 전표가 없거나 금액이 다른 판매 전표입니다. 반영은 판매일괄회계반영 화면에서 합니다.",
    columns: [
      { key: "date", label: "일자" },
      { key: "doc_no", label: "전표번호" },
      { key: "partner_name", label: "거래처명" },
      { key: "total", label: "전표 합계", num: true, total: true },
      { key: "voucher_total", label: "회계 전표 금액", num: true, total: true },
      { key: "status", label: "상태" },
    ],
  }),

  sales_print: salePrintListPage("거래명세서인쇄", { form: "sale", forms: SALE_PRINT_FORMS }),

  shipping_instructions: salePrintListPage("출하지시서", { form: "order", title: "출 하 지 시 서" }),

  shipments: periodReportPage({
    title: "출하",
    api: "shipments",
    note: "판매 전표를 저장할 때 재고가 출고됩니다. 이 화면은 그 출고 기록을 기간별로 보여 줍니다.",
    columns: [
      { key: "date", label: "출하일자" },
      { key: "doc_no", label: "전표번호" },
      { key: "partner_name", label: "거래처명" },
      { key: "item_code", label: "품목코드" },
      { key: "item_name", label: "품목명" },
      { key: "unit", label: "단위" },
      { key: "qty", label: "출하수량", num: true, total: true },
    ],
  }),

  purchase_batch: noticePage(
    "구매일괄회계반영",
    "구매 전표를 저장하면 회계 전표가 자동으로 만들어지므로 일괄 반영 작업이 필요하지 않습니다. 구매 전표는 구매입력 화면에서 관리하세요."
  ),

  accounts: masterPage({
    title: "계정과목",
    api: "accounts",
    deletable: true,
    searchPlaceholder: "계정코드/계정과목명 검색",
    columns: [
      { key: "code", label: "계정코드" },
      { key: "name", label: "계정과목명" },
      { key: "category", label: "구분" },
      { key: "memo", label: "비고" },
    ],
    fields: [
      { key: "code", label: "계정코드", required: true },
      { key: "name", label: "계정과목명", required: true },
      { key: "category", label: "구분", options: ["자산", "부채", "자본", "수익", "비용"], default: "자산" },
      { key: "memo", label: "비고", wide: true },
    ],
  }),

  adjustments: masterPage({
    title: "기타입출고",
    api: "adjustments",
    searchPlaceholder: "번호 검색",
    columns: [
      { key: "code", label: "번호" },
      { key: "date", label: "일자" },
      { key: "item_name", label: "품목" },
      { key: "direction", label: "구분" },
      { key: "qty", label: "수량", num: true },
      { key: "memo", label: "비고" },
    ],
    fields: [
      { key: "code", label: "번호", required: true },
      { key: "date", label: "일자", type: "date", default: "today", required: true },
      { key: "item_id", label: "품목", ref: "items", required: true },
      { key: "direction", label: "구분", options: ["입고", "출고"], default: "입고" },
      { key: "qty", label: "수량", type: "number", default: 1, required: true },
      { key: "memo", label: "비고", wide: true },
    ],
  }),

  productions: masterPage({
    title: "생산입력",
    api: "productions",
    searchPlaceholder: "생산번호 검색",
    columns: [
      { key: "code", label: "생산번호" },
      { key: "date", label: "일자" },
      { key: "item_name", label: "완제품" },
      { key: "qty", label: "생산수량", num: true },
      { key: "memo", label: "비고" },
    ],
    fields: [
      { key: "code", label: "생산번호", required: true },
      { key: "date", label: "일자", type: "date", default: "today", required: true },
      { key: "item_id", label: "완제품", ref: "items", required: true },
      { key: "qty", label: "생산수량", type: "number", default: 1, required: true },
      { key: "memo", label: "비고", wide: true },
    ],
  }),

  bom: masterPage({
    title: "BOM 등록",
    api: "bom",
    searchPlaceholder: "BOM 번호 검색",
    columns: [
      { key: "code", label: "BOM 번호" },
      { key: "item_name", label: "완제품" },
      { key: "component_name", label: "투입재료" },
      { key: "qty_per", label: "완제품 1개당 수량", num: true },
      { key: "memo", label: "비고" },
    ],
    fields: [
      { key: "code", label: "BOM 번호", required: true },
      { key: "item_id", label: "완제품", ref: "items", required: true },
      { key: "component_id", label: "투입재료", ref: "items", required: true },
      { key: "qty_per", label: "완제품 1개당 수량", type: "number", default: 1, required: true },
      { key: "memo", label: "비고", wide: true },
    ],
  }),

  shop_orders: masterPage({
    title: "쇼핑몰 주문",
    api: "shop_orders",
    searchPlaceholder: "주문번호/주문자/상품명 검색",
    columns: [
      { key: "code", label: "주문번호" },
      { key: "date", label: "주문일" },
      { key: "mall", label: "쇼핑몰" },
      { key: "buyer", label: "주문자" },
      { key: "item_name", label: "상품명" },
      { key: "qty", label: "수량", num: true },
      { key: "amount", label: "주문금액", num: true },
      { key: "status", label: "상태" },
    ],
    fields: [
      { key: "code", label: "주문번호", required: true },
      { key: "date", label: "주문일", type: "date", default: "today", required: true },
      { key: "mall", label: "쇼핑몰" },
      { key: "buyer", label: "주문자" },
      { key: "item_name", label: "상품명" },
      { key: "qty", label: "수량", type: "number", default: 1 },
      { key: "amount", label: "주문금액", type: "number", default: 0 },
      { key: "status", label: "상태", options: ["접수", "배송", "완료"], default: "접수" },
      { key: "memo", label: "비고", wide: true },
    ],
  }),

  stockledger: stockLedgerPage,

  // 재고 II
  as_requests: masterPage({
    title: "A/S 접수",
    api: "as_requests",
    searchPlaceholder: "접수번호 검색",
    columns: [
      { key: "code", label: "접수번호" },
      { key: "date", label: "접수일" },
      { key: "partner_name", label: "거래처" },
      { key: "item_name", label: "품목" },
      { key: "status", label: "상태" },
      { key: "symptom", label: "증상" },
    ],
    fields: [
      { key: "code", label: "접수번호", required: true },
      { key: "date", label: "접수일", type: "date", default: "today", required: true },
      { key: "partner_id", label: "거래처", ref: "partners", required: true },
      { key: "item_id", label: "품목", ref: "items", required: true },
      { key: "symptom", label: "증상", wide: true },
      { key: "status", label: "상태", options: ["접수", "처리중", "완료"], default: "접수" },
      { key: "memo", label: "비고", wide: true },
    ],
  }),

  serials: masterPage({
    title: "시리얼/로트No.",
    api: "serials",
    searchPlaceholder: "시리얼번호/로트 검색",
    columns: [
      { key: "code", label: "시리얼번호" },
      { key: "item_name", label: "품목" },
      { key: "lot_no", label: "로트번호" },
      { key: "status", label: "상태" },
    ],
    fields: [
      { key: "code", label: "시리얼번호", required: true },
      { key: "item_id", label: "품목", ref: "items", required: true },
      { key: "lot_no", label: "로트번호" },
      { key: "status", label: "상태", options: ["재고", "출고"], default: "재고" },
      { key: "memo", label: "비고", wide: true },
    ],
  }),

  inspections: masterPage({
    title: "품질검사",
    api: "inspections",
    searchPlaceholder: "검사번호/로트 검색",
    columns: [
      { key: "code", label: "검사번호" },
      { key: "date", label: "검사일" },
      { key: "item_name", label: "품목" },
      { key: "lot_no", label: "로트번호" },
      { key: "result", label: "결과" },
      { key: "inspector", label: "검사자" },
    ],
    fields: [
      { key: "code", label: "검사번호", required: true },
      { key: "date", label: "검사일", type: "date", default: "today", required: true },
      { key: "item_id", label: "품목", ref: "items", required: true },
      { key: "lot_no", label: "로트번호" },
      { key: "result", label: "결과", options: ["합격", "불합격"], default: "합격" },
      { key: "inspector", label: "검사자" },
      { key: "memo", label: "비고", wide: true },
    ],
  }),

  plans: masterPage({
    title: "계획관리",
    api: "plans",
    searchPlaceholder: "계획번호 검색",
    columns: [
      { key: "code", label: "계획번호" },
      { key: "date", label: "예정일" },
      { key: "item_name", label: "품목" },
      { key: "qty", label: "계획수량", num: true },
      { key: "plan_type", label: "구분" },
      { key: "status", label: "상태" },
    ],
    fields: [
      { key: "code", label: "계획번호", required: true },
      { key: "date", label: "예정일", type: "date", default: "today", required: true },
      { key: "item_id", label: "품목", ref: "items", required: true },
      { key: "qty", label: "계획수량", type: "number", default: 1, required: true },
      { key: "plan_type", label: "구분", options: ["생산", "구매"], default: "생산" },
      { key: "status", label: "상태", options: ["계획", "완료"], default: "계획" },
      { key: "memo", label: "비고", wide: true },
    ],
  }),

  profit: periodReportPage({
    title: "이익관리",
    api: "profit",
    note: "이익 = 판매 공급가액 − (판매수량 × 품목의 구매단가). 평균원가는 아직 계산하지 않습니다.",
    columns: [
      { key: "code", label: "품목코드" },
      { key: "name", label: "품목명" },
      { key: "qty", label: "판매수량", num: true, total: true },
      { key: "sales_amount", label: "판매금액", num: true, total: true },
      { key: "cost", label: "원가", num: true, total: true },
      { key: "profit", label: "이익", num: true, total: true },
      { key: "margin", label: "이익률", num: true, format: (v) => `${v}%` },
    ],
  }),

  sales_orders: masterPage({
    title: "오더관리 (수주)",
    api: "sales_orders",
    searchPlaceholder: "수주번호 검색",
    columns: [
      { key: "code", label: "수주번호" },
      { key: "date", label: "수주일" },
      { key: "partner_name", label: "거래처" },
      { key: "item_name", label: "품목" },
      { key: "qty", label: "수량", num: true },
      { key: "amount", label: "금액", num: true },
      { key: "status", label: "상태" },
    ],
    fields: [
      { key: "code", label: "수주번호", required: true },
      { key: "date", label: "수주일", type: "date", default: "today", required: true },
      { key: "partner_id", label: "거래처", ref: "partners", required: true },
      { key: "item_id", label: "품목", ref: "items", required: true },
      { key: "qty", label: "수량", type: "number", default: 1, required: true },
      { key: "amount", label: "금액", type: "number", default: 0 },
      { key: "status", label: "상태", options: ["접수", "출고", "완료"], default: "접수" },
      { key: "memo", label: "비고", wide: true },
    ],
  }),

  export_declarations: masterPage({
    title: "수출관리",
    api: "export_declarations",
    searchPlaceholder: "신고번호 검색",
    columns: [
      { key: "code", label: "신고번호" },
      { key: "date", label: "신고일" },
      { key: "partner_name", label: "거래처" },
      { key: "currency", label: "통화" },
      { key: "amount", label: "금액", num: true },
      { key: "status", label: "상태" },
    ],
    fields: [
      { key: "code", label: "신고번호", required: true },
      { key: "date", label: "신고일", type: "date", default: "today", required: true },
      { key: "partner_id", label: "거래처", ref: "partners", required: true },
      { key: "currency", label: "통화", options: ["USD", "EUR", "JPY", "KRW"], default: "USD" },
      { key: "amount", label: "금액", type: "number", default: 0 },
      { key: "status", label: "상태", options: ["신고", "수리", "선적"], default: "신고" },
      { key: "memo", label: "비고", wide: true },
    ],
  }),

  warehouses: masterPage({
    title: "WMS 창고",
    api: "warehouses",
    deletable: true,
    searchPlaceholder: "창고코드/창고명 검색",
    columns: [
      { key: "code", label: "창고코드" },
      { key: "name", label: "창고명" },
      { key: "zone", label: "구역" },
      { key: "memo", label: "비고" },
    ],
    fields: [
      { key: "code", label: "창고코드", required: true },
      { key: "name", label: "창고명", required: true },
      { key: "zone", label: "구역" },
      { key: "memo", label: "비고", wide: true },
    ],
  }),

  // 회계 I
  transactions: periodReportPage({
    title: "매출매입거래",
    api: "transactions",
    note: "매출·매입은 기간 합계, 외상 잔액은 종료일까지의 누계입니다. 거래가 없는 거래처는 숨깁니다.",
    columns: [
      { key: "code", label: "거래처코드" },
      { key: "name", label: "거래처명" },
      { key: "kind", label: "구분" },
      { key: "sales", label: "매출", num: true, total: true },
      { key: "purchases", label: "매입", num: true, total: true },
      { key: "receivable", label: "외상매출 잔액", num: true, total: true },
      { key: "payable", label: "외상매입 잔액", num: true, total: true },
    ],
  }),

  // 관리
  employees: masterPage({
    title: "급여관리 (직원)",
    api: "employees",
    searchPlaceholder: "사번/이름 검색",
    columns: [
      { key: "code", label: "사번" },
      { key: "name", label: "이름" },
      { key: "dept", label: "부서" },
      { key: "base_pay", label: "월 기본급", num: true },
      { key: "deduction", label: "4대보험 공제", num: true },
      { key: "net_pay", label: "공제 후 금액", num: true },
    ],
    fields: [
      { key: "code", label: "사번", required: true },
      { key: "name", label: "이름", required: true },
      { key: "dept", label: "부서" },
      { key: "position", label: "직급" },
      { key: "base_pay", label: "월 기본급", type: "number", default: 0 },
      { key: "hire_date", label: "입사일", type: "date" },
      { key: "memo", label: "비고", wide: true },
    ],
  }),

  daily_wages: masterPage({
    title: "일용근로급여",
    api: "daily_wages",
    searchPlaceholder: "번호/성명 검색",
    columns: [
      { key: "code", label: "번호" },
      { key: "date", label: "지급일" },
      { key: "name", label: "성명" },
      { key: "job", label: "업무" },
      { key: "days", label: "근무일수", num: true },
      { key: "daily_rate", label: "일당", num: true },
      { key: "gross", label: "지급액", num: true },
      { key: "income_tax", label: "소득세", num: true },
      { key: "local_tax", label: "지방소득세", num: true },
      { key: "net_pay", label: "실지급액", num: true },
    ],
    fields: [
      { key: "code", label: "번호", required: true },
      { key: "date", label: "지급일", type: "date", default: "today", required: true },
      { key: "name", label: "성명", required: true },
      { key: "job", label: "업무" },
      { key: "days", label: "근무일수", type: "number", default: 1, required: true },
      { key: "daily_rate", label: "일당", type: "number", default: 0, required: true },
      { key: "memo", label: "비고", wide: true },
    ],
  }),

  // 그룹웨어
  notices: masterPage({
    title: "공유정보",
    api: "notices",
    searchPlaceholder: "번호/제목 검색",
    columns: [
      { key: "code", label: "번호" },
      { key: "date", label: "등록일" },
      { key: "name", label: "제목" },
      { key: "writer", label: "작성자" },
    ],
    fields: [
      { key: "code", label: "번호", required: true },
      { key: "date", label: "등록일", type: "date", default: "today", required: true },
      { key: "name", label: "제목", required: true, wide: true },
      { key: "writer", label: "작성자" },
      { key: "body", label: "내용", wide: true },
      { key: "memo", label: "비고", wide: true },
    ],
  }),

  approvals: masterPage({
    title: "전자결재",
    api: "approvals",
    searchPlaceholder: "문서번호/제목 검색",
    columns: [
      { key: "code", label: "문서번호" },
      { key: "date", label: "기안일" },
      { key: "name", label: "제목" },
      { key: "drafter", label: "기안자" },
      { key: "status", label: "상태" },
    ],
    fields: [
      { key: "code", label: "문서번호", required: true },
      { key: "date", label: "기안일", type: "date", default: "today", required: true },
      { key: "name", label: "제목", required: true, wide: true },
      { key: "drafter", label: "기안자" },
      { key: "status", label: "상태", options: ["기안", "결재중", "승인", "반려"], default: "기안" },
      { key: "memo", label: "비고", wide: true },
    ],
  }),

  tasks: masterPage({
    title: "업무관리",
    api: "tasks",
    searchPlaceholder: "업무번호/업무명 검색",
    columns: [
      { key: "code", label: "업무번호" },
      { key: "date", label: "마감일" },
      { key: "name", label: "업무명" },
      { key: "owner", label: "담당자" },
      { key: "status", label: "상태" },
    ],
    fields: [
      { key: "code", label: "업무번호", required: true },
      { key: "date", label: "마감일", type: "date", default: "today", required: true },
      { key: "name", label: "업무명", required: true, wide: true },
      { key: "owner", label: "담당자" },
      { key: "status", label: "상태", options: ["진행", "완료"], default: "진행" },
      { key: "memo", label: "비고", wide: true },
    ],
  }),

  customers: masterPage({
    title: "고객관리",
    api: "customers",
    searchPlaceholder: "고객코드/고객명 검색",
    columns: [
      { key: "code", label: "고객코드" },
      { key: "name", label: "고객명" },
      { key: "contact", label: "담당자" },
      { key: "phone", label: "전화" },
      { key: "email", label: "이메일" },
    ],
    fields: [
      { key: "code", label: "고객코드", required: true },
      { key: "name", label: "고객명", required: true },
      { key: "contact", label: "담당자" },
      { key: "phone", label: "전화" },
      { key: "email", label: "이메일" },
      { key: "memo", label: "비고", wide: true },
    ],
  }),

  mail_log: masterPage({
    title: "공용메일 기록",
    api: "mail_log",
    searchPlaceholder: "메일번호/제목 검색",
    columns: [
      { key: "code", label: "메일번호" },
      { key: "date", label: "날짜" },
      { key: "name", label: "제목" },
      { key: "recipient", label: "받는 사람" },
    ],
    fields: [
      { key: "code", label: "메일번호", required: true },
      { key: "date", label: "날짜", type: "date", default: "today", required: true },
      { key: "name", label: "제목", required: true, wide: true },
      { key: "recipient", label: "받는 사람" },
      { key: "body", label: "내용", wide: true },
      { key: "memo", label: "비고", wide: true },
    ],
  }),

  // 데이터센터 / Self-Customizing
  import: importPage,
  export: exportPage,
  backup: backupPage,

  company: masterPage({
    title: "회사정보",
    api: "company",
    searchPlaceholder: "회사코드/상호 검색",
    columns: [
      { key: "code", label: "회사코드" },
      { key: "name", label: "상호" },
      { key: "biz_no", label: "사업자번호" },
      { key: "ceo", label: "대표자" },
      { key: "phone", label: "전화" },
    ],
    fields: [
      { key: "code", label: "회사코드", required: true },
      { key: "name", label: "상호", required: true },
      { key: "biz_no", label: "사업자번호" },
      { key: "ceo", label: "대표자" },
      { key: "address", label: "주소", wide: true },
      { key: "phone", label: "전화" },
      { key: "fax", label: "팩스" },
      { key: "stamp", label: "도장 (이미지)", type: "image", wide: true },
      { key: "memo", label: "비고", wide: true },
    ],
  }),

  users: masterPage({
    title: "사용자관리",
    api: "users",
    searchPlaceholder: "아이디/이름 검색",
    columns: [
      { key: "code", label: "아이디" },
      { key: "name", label: "이름" },
      { key: "dept", label: "부서" },
      { key: "role", label: "권한" },
    ],
    fields: [
      { key: "code", label: "아이디", required: true },
      { key: "name", label: "이름", required: true },
      { key: "dept", label: "부서" },
      { key: "role", label: "권한", options: ["관리자", "사용자"], default: "사용자" },
      { key: "memo", label: "비고", wide: true },
    ],
  }),

  settings: masterPage({
    title: "환경설정",
    api: "settings",
    searchPlaceholder: "키/항목 검색",
    columns: [
      { key: "code", label: "키" },
      { key: "name", label: "항목" },
      { key: "value", label: "값" },
    ],
    fields: [
      { key: "code", label: "키", required: true },
      { key: "name", label: "항목", required: true },
      { key: "value", label: "값", wide: true },
      { key: "memo", label: "비고", wide: true },
    ],
  }),

  vouchers: voucherPage,
  trialbalance: trialBalancePage,
  ledger: ledgerPage,
  vat: vatPage,
  inventory: inventoryPage,
};

// ---------- 메뉴 ----------
const currentHash = () => location.hash || "#/inventory";

function leafHref(node) {
  return node.page ? `#/${node.page}` : `#/todo/${encodeURIComponent(node.name)}`;
}

function containsHash(node, hash) {
  if (!node.children) return leafHref(node) === hash;
  return node.children.some((c) => containsHash(c, hash));
}

function renderMenuTree(nodes, hash) {
  return nodes.map((node) => {
    if (!node.children) {
      return el("a", { class: "leaf", href: leafHref(node) }, node.name);
    }
    return el(
      "details",
      { open: containsHash(node, hash) ? true : undefined },
      el("summary", { class: containsHash(node, hash) ? "current" : "", text: node.name }),
      el("div", { class: "children" }, renderMenuTree(node.children, hash))
    );
  });
}

function flattenLeaves(nodes, trail = []) {
  const out = [];
  for (const n of nodes) {
    if (n.children) out.push(...flattenLeaves(n.children, [...trail, n.name]));
    else out.push({ name: n.name, href: leafHref(n), path: trail.join(" › ") });
  }
  return out;
}

function markActive(hash) {
  document.querySelectorAll("#menu a.leaf").forEach((a) => {
    const on = a.getAttribute("href") === hash;
    a.classList.toggle("active", on);
    if (on) {
      for (let d = a.closest("details"); d; d = d.parentElement.closest("details")) d.open = true;
    }
  });
}

// 화면 구성 (이카운트와 같은 3단): 상단 대분류 탭 → 중분류 탭(밑줄) → 왼쪽 소분류 트리
// 중분류가 없는 잎 메뉴(예: 재고현황)는 중분류 줄에 바로 링크로 나옵니다.
let activeTop = 0;
let activeMid = 0; // 중분류(그룹) 번호, -1 이면 왼쪽에 대분류 바로 아래 잎 메뉴를 보입니다

const groupsOf = (top) => MENU[top].children.filter((c) => c.children);

// 화면이 바뀔 때 (주소가 바뀔 때) 그 화면이 속한 대분류·중분류를 선택합니다
function syncActiveTop() {
  const hash = currentHash().split("?")[0];
  const top = MENU.findIndex((g) => containsHash(g, hash));
  if (top < 0) return;
  activeTop = top;
  activeMid = groupsOf(top).findIndex((g) => containsHash(g, hash));
}

function renderMenu(filter = "") {
  const nav = $("#menu");
  const hash = currentHash().split("?")[0];
  $("#top-menu").replaceChildren(
    ...MENU.map((g, i) =>
      el("button", {
        class: i === activeTop ? "top-tab on" : "top-tab",
        text: g.name,
        onclick: () => {
          activeTop = i;
          activeMid = groupsOf(i).length ? 0 : -1;
          renderMenu($("#menu-search").value);
        },
      })
    )
  );
  const children = MENU[activeTop].children;
  const groups = groupsOf(activeTop);
  $("#mid-menu").replaceChildren(
    ...children.map((c) => {
      if (c.children) {
        const gi = groups.indexOf(c);
        return el("button", {
          class: gi === activeMid ? "mid-tab on" : "mid-tab",
          text: c.name,
          onclick: () => {
            activeMid = gi;
            renderMenu($("#menu-search").value);
          },
        });
      }
      return el("a", { class: "mid-tab" + (leafHref(c) === hash ? " on" : ""), href: leafHref(c), text: c.name });
    })
  );
  const f = filter.trim().toLowerCase();
  if (f) {
    const matches = flattenLeaves(MENU).filter((l) => `${l.name} ${l.path}`.toLowerCase().includes(f));
    nav.replaceChildren(
      ...(matches.length
        ? matches.map((l) => el("a", { class: "leaf", href: l.href }, l.name, el("span", { class: "path", text: l.path })))
        : [el("div", { class: "placeholder", text: "검색 결과가 없습니다." })])
    );
  } else if (activeMid >= 0) {
    nav.replaceChildren(...renderMenuTree(groups[activeMid].children, hash));
  } else {
    nav.replaceChildren(...renderMenuTree(children.filter((c) => !c.children), hash));
  }
  markActive(hash);
}

// 빠른 실행 링크 (상단 줄): 자주 쓰는 화면
const QUICK_MENU = ["품목등록", "거래처등록", "구매입력", "판매입력", "주문서입력"];
function renderQuickMenu() {
  const leaves = flattenLeaves(MENU);
  $("#quick-menu").replaceChildren(
    ...QUICK_MENU.map((name) => leaves.find((l) => l.name === name)).filter(Boolean).map((l) =>
      el("a", { class: "quick", href: l.href, text: l.name })
    )
  );
}

// ---------- 라우팅 ----------
async function route() {
  const hash = currentHash();
  markActive(hash.split("?")[0]);
  const view = $("#page");
  const [, pageWithQuery, ...rest] = hash.split("/");
  const page = (pageWithQuery || "").split("?")[0]; // "#/orders_input?id=3" → "orders_input"

  if (page === "todo") {
    setTitle(decodeURIComponent(rest.join("/")));
    view.replaceChildren(el("div", { class: "card placeholder", text: "준비 중인 메뉴입니다. 1차 구현 범위에 포함되지 않았습니다." }));
    return;
  }
  if (!PAGES[page]) {
    location.hash = "#/inventory";
    return;
  }
  try {
    await PAGES[page](view);
  } catch (e) {
    showError(view, e);
  }
}

// ---------- 모든 표 정렬: 열 제목을 누르면 오름차순 → 내림차순 ----------
// 표마다 현재 정렬 열과 방향을 기억합니다. 화면이 다시 그려져도(MutationObserver) 같은 순서를 유지합니다.
const tableSort = new WeakMap(); // table -> { col, dir }

function parseNum(s) {
  if (s === "") return null;
  const n = Number(s.replace(/[,\s원%]/g, ""));
  return Number.isFinite(n) ? n : null;
}

function applyTableSort(table) {
  const st = tableSort.get(table);
  const tbody = table.tBodies[0];
  if (!st || !tbody) return;
  const all = [...tbody.rows];
  const placeholder = all.filter((r) => r.querySelector("td.empty")); // "전표가 없습니다" 같은 안내 줄
  const data = all.filter((r) => !placeholder.includes(r));
  const texts = data.map((r) => (r.cells[st.col] ? r.cells[st.col].textContent.trim() : ""));
  const nonEmpty = texts.filter((t) => t !== "");
  const numeric = nonEmpty.length > 0 && nonEmpty.every((t) => parseNum(t) !== null);
  const keyed = data.map((r, i) => ({ r, v: texts[i] }));
  keyed.sort((a, b) => {
    if (a.v === "" || b.v === "") return (a.v === "") - (b.v === ""); // 빈 값은 방향과 관계없이 마지막
    const cmp = numeric
      ? parseNum(a.v) - parseNum(b.v)
      : a.v.localeCompare(b.v, "ko", { numeric: true });
    return cmp * st.dir;
  });
  const want = [...keyed.map((k) => k.r), ...placeholder];
  // 순서가 이미 같으면 DOM을 건드리지 않습니다 (관찰 콜백이 다시 돌지 않도록)
  if (want.every((r, i) => tbody.rows[i] === r)) return;
  tbody.append(...want);
}

function updateSortMarks(table) {
  const st = tableSort.get(table);
  const head = table.tHead && table.tHead.rows[0];
  if (!head) return;
  [...head.cells].forEach((th, i) => {
    if (!th.classList.contains("sortable")) return;
    let mark = th.querySelector(".sort-mark");
    if (!mark) {
      mark = el("span", { class: "sort-mark" });
      th.append(mark);
    }
    const want = st && st.col === i ? (st.dir === 1 ? " ▲" : " ▼") : " ⇅";
    if (mark.textContent !== want) mark.textContent = want;
  });
}

function bindTableSort(table) {
  if (table.dataset.ownSort || table.hasAttribute("data-no-sort") || !table.tHead) return;
  [...table.tHead.rows[0].cells].forEach((th, i) => {
    // 제목이 없거나 체크박스·버튼이 있는 열(선택, 삭제 등)은 정렬하지 않습니다
    if (!th.textContent.trim() || th.querySelector("input, button") || th.dataset.sortBound) return;
    th.dataset.sortBound = "1";
    th.classList.add("sortable");
    th.addEventListener("click", () => {
      const st = tableSort.get(table);
      const dir = st && st.col === i ? -st.dir : 1;
      tableSort.set(table, { col: i, dir });
      applyTableSort(table);
      updateSortMarks(table);
    });
  });
}

function syncTables() {
  document.querySelectorAll("#page table.grid").forEach((table) => {
    bindTableSort(table);
    if (tableSort.has(table) && !table.hasAttribute("data-no-sort")) applyTableSort(table);
    if (!table.hasAttribute("data-no-sort")) updateSortMarks(table);
  });
}
new MutationObserver(syncTables).observe(document.getElementById("page"), { childList: true, subtree: true });

window.addEventListener("hashchange", () => {
  syncActiveTop();
  renderMenu($("#menu-search").value);
  route();
});
$("#menu-search").addEventListener("input", (e) => renderMenu(e.target.value));
syncActiveTop();
renderQuickMenu();
renderMenu();
if (!location.hash) {
  location.hash = "#/inventory"; // hashchange 이벤트로 route() 가 실행됩니다.
} else {
  route();
}
