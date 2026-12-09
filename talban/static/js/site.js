/* Небольшие удобства страницы. Без этого файла сайт остаётся полностью рабочим:
   поиск ищет, видео открывается по ссылке на сервисе. */
(function () {
  "use strict";

  /* Кнопки якутских букв вставляют букву в поле поиска на место курсора. */
  document.querySelectorAll(".search").forEach(function (form) {
    var field = form.querySelector(".search__field");
    form.classList.add("search--keys");
    form.querySelectorAll(".key").forEach(function (key) {
      key.addEventListener("click", function () {
        var start = field.selectionStart === null ? field.value.length : field.selectionStart;
        var end = field.selectionEnd === null ? field.value.length : field.selectionEnd;
        field.value = field.value.slice(0, start) + key.dataset.letter + field.value.slice(end);
        field.focus();
        field.setSelectionRange(start + 1, start + 1);
      });
    });
  });

  /* Плеер видео подгружается с внешнего сервиса только после нажатия. */
  document.querySelectorAll(".video[data-embed]").forEach(function (box) {
    var link = box.querySelector(".video__link");
    link.addEventListener("click", function (event) {
      event.preventDefault();
      var frame = document.createElement("iframe");
      frame.src = box.dataset.embed;
      frame.title = box.dataset.title || "";
      frame.allow = "autoplay; encrypted-media; picture-in-picture; fullscreen";
      frame.allowFullscreen = true;
      frame.referrerPolicy = "strict-origin-when-cross-origin";
      link.replaceWith(frame);
    });
  });

  /* Карусель: листается сама раз в 3 секунды, замирает под мышью, при фокусе и в скрытой вкладке.
     Тем, кто просил в системе меньше анимации, сама не листается — только стрелками и пальцем. */
  var AUTO_MS = 3000;
  var calm = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  document.querySelectorAll("[data-carousel]").forEach(function (box) {
    var track = box.querySelector(".carousel__track");
    var slides = track.children;
    var dots = box.querySelectorAll("[data-carousel-dot]");
    var paused = false;
    if (slides.length < 2) { return; }
    box.classList.add("carousel--live");

    function current() { return Math.round(track.scrollLeft / track.clientWidth); }
    function show(index) {
      var count = slides.length;
      track.scrollTo({ left: ((index % count) + count) % count * track.clientWidth });
    }
    function markDot() {
      var index = current();
      dots.forEach(function (dot, i) { dot.setAttribute("aria-current", i === index ? "true" : "false"); });
    }
    box.querySelector("[data-carousel-prev]").addEventListener("click", function () { show(current() - 1); });
    box.querySelector("[data-carousel-next]").addEventListener("click", function () { show(current() + 1); });
    dots.forEach(function (dot) {
      dot.addEventListener("click", function () { show(Number(dot.dataset.carouselDot)); });
    });
    track.addEventListener("scroll", function () { window.requestAnimationFrame(markDot); }, { passive: true });
    ["mouseenter", "focusin", "touchstart"].forEach(function (name) {
      box.addEventListener(name, function () { paused = true; }, { passive: true });
    });
    ["mouseleave", "focusout"].forEach(function (name) {
      box.addEventListener(name, function () { paused = false; });
    });
    markDot();
    if (!calm) {
      window.setInterval(function () {
        if (!paused && !document.hidden) { show(current() + 1); }
      }, AUTO_MS);
    }
  });

  /* ИИ-помощник на якутском (5 сценариев): один запрос — один ответ, ничего не запоминается. */
  document.querySelectorAll("[data-ai]").forEach(function (box) {
    var form = box.querySelector(".ai-form");
    var field = form.querySelector("textarea");
    var send = form.querySelector("button");
    var answer = box.querySelector(".ai-answer");
    var output = box.querySelector(".ai-answer__text");
    var copy = box.querySelector(".ai-copy");
    var sendLabel = send.textContent;
    var copyLabel = copy.textContent;
    var messages = { limit: box.dataset.limit, busy: box.dataset.busy, day_limit: box.dataset.day };
    box.hidden = false;
    form.querySelectorAll("input[name=mode]").forEach(function (radio) {
      radio.addEventListener("change", function () { field.placeholder = radio.dataset.placeholder; });
    });

    function show(text, isGreeting) {
      output.textContent = text;
      answer.hidden = false;
      copy.hidden = !isGreeting;
    }
    form.addEventListener("submit", function (event) {
      event.preventDefault();
      var text = field.value.trim();
      if (!text) { return; }
      send.disabled = true;
      send.textContent = box.dataset.wait;
      fetch(box.dataset.url, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text: text, mode: (form.querySelector("input[name=mode]:checked") || {}).value }),
        credentials: "same-origin"
      })
        .then(function (response) { return response.json(); })
        .then(function (data) {
          if (data.ok) { show(data.text, true); }
          else { show(messages[data.error] || box.dataset.error, false); }
        })
        .catch(function () { show(box.dataset.error, false); })
        .then(function () {
          send.disabled = false;
          send.textContent = sendLabel;
        });
    });
    copy.addEventListener("click", function () {
      if (!navigator.clipboard) { return; }
      navigator.clipboard.writeText(output.textContent).then(function () {
        copy.textContent = box.dataset.copied;
        window.setTimeout(function () { copy.textContent = copyLabel; }, 2000);
      });
    });
  });

  /* Форма заявки на конкурс: переключатель статуса заявителя, маска +7, доп. руководители и блокировка без согласия. */
  document.querySelectorAll("[data-contest-form]").forEach(function (form) {
    var childOnlyFields = form.querySelectorAll("[data-child-only]");
    var repOnlyFields = form.querySelectorAll("[data-rep-only]");
    var selfOnlyFields = form.querySelectorAll("[data-self-only]");
    var roleTextNodes = form.querySelectorAll("[data-role-text]");
    var adultNameInput = form.querySelector("[name='applicant_full_name']");
    var childRequiredInput = form.querySelector("[name='participant_full_name']");
    var dupNameWarn = form.querySelector("[data-dup-name-warn]");
    var ageInput = form.querySelector("[name='participant_age_or_birth']");
    var ageRequiredMark = form.querySelector("[data-age-required]");
    var typeRadios = form.querySelectorAll("input[name='applicant_type']");
    var consentBox = form.querySelector("[data-consent-required]");
    var submitBtn = form.querySelector("[data-contest-submit]");
    var phoneInput = form.querySelector("[data-phone-mask]");
    var addSupBtn = form.querySelector("[data-add-supervisor]");
    var supList = form.querySelector("[data-supervisors-list]");

    function checkDuplicateNames() {
      if (!dupNameWarn || !adultNameInput || !childRequiredInput) { return; }
      var checked = form.querySelector("input[name='applicant_type']:checked");
      var isRepresentative = !checked || checked.value === "representative";
      var n1 = adultNameInput.value.trim().toLowerCase().replace(/\s+/g, " ");
      var n2 = childRequiredInput.value.trim().toLowerCase().replace(/\s+/g, " ");
      dupNameWarn.hidden = !(isRepresentative && n1.length >= 5 && n1 === n2);
    }

    function syncParticipantBlock() {
      var checked = form.querySelector("input[name='applicant_type']:checked");
      var isRepresentative = !checked || checked.value === "representative";
      childOnlyFields.forEach(function (el) { el.hidden = !isRepresentative; });
      repOnlyFields.forEach(function (el) { el.hidden = !isRepresentative; });
      selfOnlyFields.forEach(function (el) { el.hidden = isRepresentative; });
      roleTextNodes.forEach(function (el) {
        var next = el.getAttribute(isRepresentative ? "data-rep-text" : "data-self-text");
        if (next) { el.textContent = next; }
      });
      if (childRequiredInput) { childRequiredInput.required = isRepresentative; }
      if (ageInput) { ageInput.required = isRepresentative; }
      if (ageRequiredMark) { ageRequiredMark.hidden = !isRepresentative; }
      checkDuplicateNames();
    }

    if (addSupBtn && supList) {
      addSupBtn.hidden = false;
      addSupBtn.addEventListener("click", function () {
        if (supList.children.length >= 5) { return; }
        var row = document.createElement("div");
        row.style.cssText = "display:flex;gap:6px;margin-top:6px;align-items:center;";
        var inp = document.createElement("input");
        inp.type = "text";
        inp.name = "supervisor_extra";
        inp.maxLength = 180;
        inp.placeholder = "ФИО ещё одного руководителя";
        inp.style.flex = "1";
        var del = document.createElement("button");
        del.type = "button";
        del.className = "button button--quiet";
        del.style.cssText = "padding:6px 10px;line-height:1;";
        del.textContent = "×";
        del.setAttribute("aria-label", "Удалить руководителя");
        del.addEventListener("click", function () {
          row.remove();
          addSupBtn.hidden = supList.children.length >= 5;
        });
        row.appendChild(inp);
        row.appendChild(del);
        supList.appendChild(row);
        inp.focus();
        addSupBtn.hidden = supList.children.length >= 5;
      });
    }

    function syncSubmitButton() {
      if (submitBtn && consentBox) {
        submitBtn.disabled = !consentBox.checked;
      }
    }

    function formatRuPhone(raw) {
      var digits = raw.replace(/\D/g, "");
      if (!digits) { return ""; }
      if (digits[0] === "8") { digits = "7" + digits.slice(1); }
      else if (digits[0] !== "7") { digits = "7" + digits; }
      digits = digits.slice(0, 11);
      var out = "+7";
      if (digits.length > 1) { out += " (" + digits.slice(1, 4); }
      if (digits.length >= 4) { out += ")"; }
      if (digits.length > 4) { out += " " + digits.slice(4, 7); }
      if (digits.length > 7) { out += "-" + digits.slice(7, 9); }
      if (digits.length > 9) { out += "-" + digits.slice(9, 11); }
      return out;
    }

    typeRadios.forEach(function (radio) {
      radio.addEventListener("change", syncParticipantBlock);
    });
    if (adultNameInput) { adultNameInput.addEventListener("input", checkDuplicateNames); }
    if (childRequiredInput) { childRequiredInput.addEventListener("input", checkDuplicateNames); }
    if (consentBox) {
      consentBox.addEventListener("change", syncSubmitButton);
    }
    if (phoneInput) {
      phoneInput.addEventListener("focus", function () {
        if (!phoneInput.value) { phoneInput.value = "+7 ("; }
      });
      phoneInput.addEventListener("input", function () {
        phoneInput.value = formatRuPhone(phoneInput.value);
      });
      phoneInput.addEventListener("blur", function () {
        if (phoneInput.value === "+7 (" || phoneInput.value === "+7") { phoneInput.value = ""; }
      });
    }

    syncParticipantBlock();
    syncSubmitButton();
  });

  /* В меню рубрик на телефоне текущая рубрика прокручивается в видимую часть. */
  var current = document.querySelector(".head__nav [aria-current]");
  if (current && current.scrollIntoView) {
    current.scrollIntoView({ block: "nearest", inline: "center" });
  }
})();
