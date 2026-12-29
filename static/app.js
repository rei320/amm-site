// AMM: 期限切れセールの自動非表示・残り日数表示・フィルター
(function(){
  // 日本時間の今日 (YYYY-MM-DD)
  var now = new Date(Date.now() + 9*3600*1000);
  var today = now.toISOString().slice(0,10);
  var DAY = 86400000;

  function daysLeft(end){
    var a = Date.parse(today + "T00:00:00Z"), b = Date.parse(end + "T00:00:00Z");
    return Math.round((b - a) / DAY);
  }

  document.querySelectorAll(".card[data-end]").forEach(function(card){
    var end = card.getAttribute("data-end"), start = card.getAttribute("data-start");
    var cd = card.querySelector(".countdown");
    var live = card.closest("[data-live]");
    if (end < today) {               // 終了
      if (live) { card.hidden = true; card.setAttribute("data-expired","1"); }
      else { card.classList.add("ended"); if (cd) cd.textContent = "終了"; }
      return;
    }
    if (start && start > today) {     // 開始前
      if (cd) cd.textContent = "開始前";
      return;
    }
    var d = daysLeft(end);
    if (cd) {
      cd.textContent = d === 0 ? "本日まで" : "あと" + d + "日";
      if (d <= 2) { cd.classList.add("soon"); card.classList.add("is-soon"); }
    }
  });

  // 表示中が0件になった一覧には空メッセージを出す
  document.querySelectorAll("[data-live]").forEach(function(list){
    var visible = list.querySelectorAll(".card:not([hidden])").length;
    var empty = list.parentNode.querySelector(".empty[data-auto]");
    if (empty) empty.hidden = visible > 0;
    var counter = document.querySelector("[data-count-for='" + list.id + "']");
    if (counter) counter.textContent = visible;
  });

  // フィルター（セール一覧ページ）
  var filters = document.querySelector(".filters");
  if (filters) {
    var state = { type: "all", tag: "all" };
    filters.addEventListener("click", function(e){
      var b = e.target.closest(".fbtn"); if (!b) return;
      var key = b.getAttribute("data-key");
      state[key] = b.getAttribute("data-val");
      filters.querySelectorAll(".fbtn[data-key='" + key + "']").forEach(function(x){
        x.setAttribute("aria-pressed", x === b ? "true" : "false");
      });
      document.querySelectorAll("#list-active .card").forEach(function(card){
        if (card.getAttribute("data-expired")) return;
        var okT = state.type === "all" || card.getAttribute("data-type") === state.type;
        var okG = state.tag === "all" || (" " + card.getAttribute("data-tags") + " ").indexOf(" " + state.tag + " ") >= 0;
        card.hidden = !(okT && okG);
      });
      var list = document.getElementById("list-active");
      var visible = list.querySelectorAll(".card:not([hidden])").length;
      var empty = list.parentNode.querySelector(".empty[data-auto]");
      if (empty) empty.hidden = visible > 0;
    });
  }

  // 編集部メモの折りたたみ
  document.querySelectorAll(".memo").forEach(function(m){
    var c = m.querySelector(".comment"), b = m.querySelector(".more");
    m.classList.add("clamp");
    if (c.scrollHeight - c.clientHeight > 4) {
      b.hidden = false;
      b.addEventListener("click", function(){
        var open = m.classList.toggle("clamp") === false;
        b.textContent = open ? "閉じる" : "続きを読む";
      });
    } else { m.classList.remove("clamp"); }
  });

  // スクロールでふわっと表示
  if ("IntersectionObserver" in window && !matchMedia("(prefers-reduced-motion: reduce)").matches) {
    document.documentElement.classList.add("js-reveal");
    var io = new IntersectionObserver(function(es){
      es.forEach(function(e){ if (e.isIntersecting) { e.target.classList.add("is-in"); io.unobserve(e.target); } });
    }, { rootMargin: "0px 0px -40px 0px" });
    document.querySelectorAll(".card, .work, .section-head").forEach(function(el, i){
      el.classList.add("reveal"); el.style.transitionDelay = (i % 3) * 60 + "ms"; io.observe(el);
    });
  }
})();
