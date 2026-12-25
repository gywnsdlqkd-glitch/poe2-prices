// 표의 찾기 · 거르개 · 줄 세우기, 액체 감정 조합, 그래프 바꾸기와 짚기, 낡은 자료 알림. 이 파일이 없어도 값 · 그래프 · 표는 다 보인다.
(() => {
  const root = document.documentElement, $ = (s, at = document) => at.querySelector(s), $$ = (s, at = document) => [...at.querySelectorAll(s)];

  // 만든 뒤에 자료가 낡았으면 (새로 만들기가 멈춘 때) 그 사실을 적는다. 열어 둔 동안에 낡은 것도 보이게 5분마다 다시 견준다
  const time = $(".at time"), late = $(".at .late");
  if (time && late) {
    const [text, h, d, limit] = JSON.parse(late.dataset.words);
    const check = () => {
      const age = (Date.now() - Date.parse(time.dateTime)) / 36e5, hours = Math.floor(age);
      late.hidden = !(age > limit);
      if (!late.hidden) late.textContent = text.replace("{0}", hours < 48 ? h.replace("{0}", hours) : d.replace("{0}", Math.floor(hours / 24)));
    };
    check();
    setInterval(check, 3e5);
  }

  // 찾을 말과 이름을 같은 모양으로 견준다: 악센트를 떼고 글자와 숫자만 남긴다 ("Mórrigan's" 는 morrigans, "(Level 20)" 은 level20)
  const squeeze = s => s.normalize("NFD").replace(/\p{M}/gu, "").normalize("NFC").toLowerCase().replace(/[^\p{L}\p{N}]+/gu, "");
  // 초성으로도 찾는다: "ㅅㅅㅎ" 은 "신성한 …". 닿소리 하나는 그것으로 시작하는 글자 전부와 맞는다 (ㅅ 은 사 ~ 싷). 한글 자판이 겹받침으로 묶은 것(ㄱㅅ 을 ㄳ 으로)은 도로 푼다
  const heads = "ㄱㄲㄴㄷㄸㄹㅁㅂㅃㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎ", pairs = { "ㄳ": "ㄱㅅ", "ㄵ": "ㄴㅈ", "ㄶ": "ㄴㅎ", "ㄺ": "ㄹㄱ", "ㄻ": "ㄹㅁ", "ㄼ": "ㄹㅂ", "ㄽ": "ㄹㅅ", "ㄾ": "ㄹㅌ", "ㄿ": "ㄹㅍ", "ㅀ": "ㄹㅎ", "ㅄ": "ㅂㅅ" };
  const syllables = c => { const from = 0xAC00 + heads.indexOf(c) * 588; return `[${String.fromCharCode(from)}-${String.fromCharCode(from + 587)}]`; };
  const pattern = s => new RegExp(squeeze(s).replace(/[ㄱ-ㅎ]/g, c => pairs[c] || c).replace(/[ㄱ-ㅎ]/g, syllables));
  const plainClick = e => !(e.ctrlKey || e.metaKey || e.shiftKey || e.altKey);        // 새 탭 · 새 창으로 여는 누름이 아닌 것
  // 머리 칸의 글을 단추로 감싼다
  const headButton = (th, press) => {
    const button = document.createElement("button");
    button.type = "button";
    button.append(...th.childNodes);
    button.addEventListener("click", press);
    th.append(button);
  };

  // 첫 쪽과 종류 쪽의 표
  const table = $("#all");
  if (table) {
    const body = table.tBodies[0], input = $(".tools input"), chips = $$(".chips [data-c]"),        // 종류 쪽의 단추에는 data-c 가 없다: 그 종류의 쪽으로 가는 보통 링크
       none = $(".sheet .none"), more = $(".more");
    const number = cell => parseFloat(cell.dataset.v ?? cell.textContent.replace(/[,+%]/g, ""));        // 거래량은 묶어 적은 글("1.2만") 대신 data-v 의 수
    const columns = $$("thead th", table).map(th => th.dataset.sort);
    // 자료의 줄 순서가 값이 큰 차례다. 이름은 보이는 이름과 주소에 든 영어 이름 어느 쪽으로도 찾고, 종류 쪽에서는 쓰임 한 줄에서도 찾는다.
    const rows = $$("tr", body).map((tr, i) => {
      const a = $("a", tr), row = { tr, cat: tr.dataset.c, name: a.textContent, key: squeeze(a.textContent) + "\n" + squeeze(a.getAttribute("href").split("/").slice(-2)[0]) + "\n" + squeeze($(".use", tr)?.textContent ?? ""), price: -i };
      columns.forEach((name, n) => { if (name && !(name in row)) row[name] = number(tr.cells[n]); });        // 1일 · 7일 · 최저~최고 · 거래량
      return row;
    });
    let cat = "", sort = "price", down = true, limit = 100;       // 처음에는 백 줄. 나머지는 "모두 보기" (찾기 · 줄 세우기는 늘 전체에서 한다)

    const filter = () => {
      const want = pattern(input.value);
      let shown = 0;
      for (const r of rows) r.tr.hidden = !((!cat || r.cat === cat) && want.test(r.key) && ++shown <= limit);
      none.hidden = shown > 0;
      more.hidden = shown <= limit;
      $("i", more).textContent = shown.toLocaleString("en");
      for (const c of chips) c.dataset.c === cat ? c.setAttribute("aria-current", "true") : c.removeAttribute("aria-current");
    };
    const pick = value => {
      cat = chips.some(c => c.dataset.c === value) ? value : "";
      filter();
    };
    const order = () => {
      const way = down ? -1 : 1;
      rows.sort((a, b) => sort === "name" ? way * a.name.localeCompare(b.name, root.lang) : isNaN(a[sort]) - isNaN(b[sort]) || way * (a[sort] - b[sort]) || b.price - a.price);
      body.append(...rows.map(r => r.tr));
      for (const th of $$("[data-sort]", table)) th.dataset.sort === sort ? th.setAttribute("aria-sort", down ? "descending" : "ascending") : th.removeAttribute("aria-sort");
      filter();
    };

    input.addEventListener("input", filter);
    more.addEventListener("click", () => { limit = Infinity; filter(); });
    // 첫 쪽의 종류는 링크지만 그 자리에서 거른다. 새 탭 · 새 창으로 여는 누름은 그대로 둔다
    for (const c of chips) c.addEventListener("click", e => {
      if (!plainClick(e)) return;
      e.preventDefault();
      pick(c.dataset.c);
      history.replaceState(null, "", cat ? "#" + cat : location.pathname + location.search);
    });
    for (const th of $$("[data-sort]", table)) headButton(th, () => {
      down = sort === th.dataset.sort ? !down : th.dataset.sort !== "name";
      sort = th.dataset.sort;
      order();
    });
    // 자기 쪽이 없는 종류로 온 때(#other)는 그 종류만 보인다
    const open = () => {
      const value = location.hash.slice(1);
      if (!value) return;
      pick(value);
      if (cat) $(".all").scrollIntoView();
    };
    addEventListener("hashchange", open);
    // 줄을 세운 열이 좁은 화면에서 빠지면 처음 차례(시세)로 돌린다: 무엇으로 섰는지 보이지 않는 표가 되지 않게
    addEventListener("resize", () => {
      if (!$$("[data-sort]", table).some(th => th.dataset.sort === sort && !th.offsetWidth)) return;
      [sort, down] = ["price", true];
      order();
    });
    // 없는 쪽(404)의 찾기 칸에서 온 때(?q=이름)는 그 이름으로 찾아 둔다
    const asked = /[?&]q=([^&]+)/.exec(location.search || "");
    if (asked) {
      try { input.value = decodeURIComponent(asked[1].replace(/\+/g, " ")); } catch { }
      history.replaceState(null, "", location.pathname + location.hash);        // 지운 이름이 새로 고침에 되살아나지 않게
    }
    // 종류가 옆으로 넘치는 좁은 화면에서 지금 종류의 단추가 보이게 넘겨 둔다
    const here = $(".chips [aria-current=page]"), strip = here?.parentNode;
    if (here) strip.scrollLeft = here.offsetLeft - (strip.clientWidth - here.offsetWidth) / 2;
    filter();        // 뒤로 가기로 돌아왔으면 적어 둔 이름으로
    table.className += " ready";
    open();
    if (asked && !cat) $(".all")?.scrollIntoView();
  }

  // 액체 감정 조합: 이름 · 효과로 찾기, 가진 감정만으로 되는 것, 값 차례 뒤집기. 재료가 같은 조합은 한 묶음(tbody)이다
  const mix = $("#mix");
  if (mix) {
    const input = $(".tools input"), none = $(".sheet .none"), more = $(".more"), own = $$(".own [data-i]"), have = new Set(), cost = $("[data-sort]", mix);
    const sets = [...mix.tBodies].map(body => ({
      body, need: body.dataset.m.split(" "), sum: body.rows[0].cells[0], unknown: body.rows[0].cells[0].textContent === "–",
      rows: [...body.rows].map(tr => ({ tr, key: [...tr.cells].slice(-3).map(td => squeeze(td.textContent) + "\n" + squeeze(td.title)).join("\n") })),        // 넣는 차례 · 이름(한국어 쪽은 영어 이름도) · 효과
    }));
    let limit = 60, up = true;

    const filter = () => {
      const want = input.value.split(/\s+/).filter(Boolean).map(pattern);        // 낱말마다 맞으면 된다 ("치명타 확률" 은 "치명타 명중 확률 …" 도)
      let shown = 0, found = 0;
      for (const { body, need, sum, rows } of sets) {
        const fit = have.size && !need.every(n => have.has(n)) ? [] : rows.filter(r => want.every(w => w.test(r.key)));
        found += fit.length;
        body.hidden = !fit.length || ++shown > limit;
        if (body.hidden) continue;
        // 찾은 것이 묶음의 위로 온다. 재료가 같고 차례만 다른 나머지는 그 아래에 흐리게 남긴다
        const lines = [...fit, ...rows.filter(r => !fit.includes(r))];
        lines.forEach((r, n) => { r.tr.className = n < fit.length ? "" : "off"; });
        lines[0].tr.prepend(sum);        // 묶음의 값은 늘 첫 줄에
        body.append(...lines.map(r => r.tr));
      }
      none.hidden = found > 0;
      more.hidden = shown <= limit;
      $("i", more).textContent = found.toLocaleString("en");
      for (const a of own) a.setAttribute("aria-pressed", have.has(a.dataset.i));
    };
    input.addEventListener("input", filter);
    more.addEventListener("click", () => { limit = Infinity; filter(); });
    // 감정은 그 품목의 쪽으로 가는 링크지만, 누르면 가진 것으로 고른다. 글쇠로도: 띄어쓰기 · Enter (거래가 없는 감정은 링크가 아니라 브라우저가 Enter 를 눌러 주지 않는다)
    for (const a of own) {
      a.setAttribute("role", "button");
      a.tabIndex = 0;
      a.addEventListener("keydown", e => {
        if (e.key !== " " && !(e.key === "Enter" && !a.href)) return;
        e.preventDefault();
        a.click();
      });
      a.addEventListener("click", e => {
        if (!plainClick(e)) return;
        e.preventDefault();
        have.delete(a.dataset.i) || have.add(a.dataset.i);
        filter();
      });
    }
    headButton(cost, () => {
      up = !up;
      sets.reverse().sort((a, b) => a.unknown - b.unknown);        // 값을 모르는 묶음은 어느 차례에서나 뒤에
      mix.append(...sets.map(s => s.body));
      cost.setAttribute("aria-sort", up ? "ascending" : "descending");
      filter();
    });
    filter();
    mix.className = "ready";
  }

  // 품목 쪽의 그래프: 7일 / 24시간
  for (const b of $$(".tabs button")) {
    const press = () => $$(".tabs button").forEach(t => t.setAttribute("aria-pressed", t.dataset.k === root.dataset.chart));
    b.addEventListener("click", () => {
      root.dataset.chart = b.dataset.k;
      try { localStorage["poe2-prices-chart"] = b.dataset.k; } catch { }
      press();
    });
    press();
  }

  // 그래프에 마우스를 올리면(손가락으로 짚으면) 가장 가까운 칸의 때와 값. 글은 아래의 값 표에서 읽는다.
  for (const plot of $$(".plot")) {
    const area = $(".area", plot), ys = plot.dataset.y.split(","), cells = $$("tbody tr", plot.parentNode);
    const cross = document.createElement("span"), tip = document.createElement("span"), when = document.createElement("span"), value = document.createElement("b");
    cross.className = "cross";
    tip.className = "tip";
    when.style.cssText = "position:static;transform:none;color:inherit";
    tip.append(when, value);
    const show = e => {
      const box = area.getBoundingClientRect(), at = (e.clientX - box.left) / box.width * (ys.length - 1);
      let best = -1;
      ys.forEach((y, i) => { if (y !== "" && (best < 0 || Math.abs(i - at) < Math.abs(best - at))) best = i; });
      if (best < 0) return;
      const x = best / (ys.length - 1);
      [when.textContent, value.textContent] = [...cells[best].cells].map(c => c.textContent);
      if (!tip.isConnected) area.append(cross, tip);
      cross.style.left = x * 100 + "%";
      tip.style.left = Math.max(0, Math.min(box.width - tip.offsetWidth, x * box.width - tip.offsetWidth / 2)) + "px";
    };
    area.addEventListener("pointermove", show);
    area.addEventListener("pointerdown", show);
    area.addEventListener("pointerleave", () => { cross.remove(); tip.remove(); });
  }
})();
