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
    var emailInput = form.querySelector("[name='applicant_email']");
    var fileInput = form.querySelector("input[type='file'][name='work_file']");
    var uploadStatus = form.querySelector("[data-upload-status]");
    var uploadProgress = form.querySelector("[data-upload-progress]");
    var submitErrors = form.querySelector("[data-submit-errors]");
    var submissionProgress = form.querySelector("[data-submit-progress]");
    var submissionProgressBar = submissionProgress && submissionProgress.querySelector("[data-submit-progress-bar]");
    var submissionProgressTitle = submissionProgress && submissionProgress.querySelector("[data-submit-progress-title]");
    var submissionProgressDetail = submissionProgress && submissionProgress.querySelector("[data-submit-progress-detail]");
    var submitButtonLabel = submitBtn ? submitBtn.textContent : "";
    var inlinePayment = form.parentNode.querySelector("[data-inline-payment]");
    var paymentFrame = inlinePayment && inlinePayment.querySelector("[data-payment-widget]");
    var paymentStatus = inlinePayment && inlinePayment.querySelector("[data-payment-widget-status]");
    var paymentFallback = inlinePayment && inlinePayment.querySelector("[data-payment-fallback]");
    var paymentSummary = inlinePayment && inlinePayment.querySelector("[data-inline-payment-summary]");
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

    function formatBytes(bytes) {
      if (bytes < 1024) { return bytes + " Б"; }
      if (bytes < 1024 * 1024) { return (bytes / 1024).toFixed(1) + " КБ"; }
      return (bytes / (1024 * 1024)).toFixed(1) + " МБ";
    }

    function showUploadStatus(text) {
      if (!uploadStatus) { return; }
      uploadStatus.textContent = text;
      uploadStatus.hidden = !text;
    }

    function showSubmitErrors(errors) {
      if (!submitErrors) { return; }
      submitErrors.textContent = "";
      var messages = [];
      Object.keys(errors || {}).forEach(function (key) {
        (Array.isArray(errors[key]) ? errors[key] : [errors[key]]).forEach(function (message) {
          if (message) { messages.push(message); }
        });
      });
      if (!messages.length) { return; }
      var heading = document.createElement("strong");
      heading.textContent = uploadStatus ? uploadStatus.dataset.formErrorsText : "Проверьте форму";
      var list = document.createElement("ul");
      messages.forEach(function (message) {
        var item = document.createElement("li");
        item.textContent = message;
        list.appendChild(item);
      });
      submitErrors.appendChild(heading);
      submitErrors.appendChild(list);
      submitErrors.hidden = false;
      submitErrors.focus();
    }

    if (emailInput) {
      var paymentConnectionReady = false;
      function warmPaymentConnection() {
        if (paymentConnectionReady || !emailInput.value || !emailInput.checkValidity()) { return; }
        paymentConnectionReady = true;
        ["preconnect", "dns-prefetch"].forEach(function (rel) {
          var link = document.createElement("link");
          link.rel = rel;
          link.href = "https://yookassa.ru";
          if (rel === "preconnect") { link.crossOrigin = "anonymous"; }
          document.head.appendChild(link);
        });
      }
      emailInput.addEventListener("input", warmPaymentConnection);
      emailInput.addEventListener("change", warmPaymentConnection);
    }

    if (fileInput && uploadStatus && uploadProgress && submitBtn && window.FormData && window.XMLHttpRequest) {
      fileInput.addEventListener("change", function () {
        var file = fileInput.files && fileInput.files[0];
        if (!file) {
          showUploadStatus("");
          uploadProgress.hidden = true;
          uploadProgress.value = 0;
          return;
        }
        var selectedLabel = uploadStatus.dataset.selectedText || "Файл выбран";
        showUploadStatus(selectedLabel + ": " + file.name + " (" + formatBytes(file.size) + "). ");
        uploadProgress.hidden = true;
        uploadProgress.value = 0;
        if (submitErrors) { submitErrors.hidden = true; }
      });

      var uploadInProgress = false;
      form.addEventListener("submit", function (event) {
        if (uploadInProgress) {
          event.preventDefault();
          return;
        }
        var xhr = new XMLHttpRequest();
        if (!xhr.upload) { return; }
        var body;
        try {
          body = new FormData(form);
        } catch (error) {
          return; // Let the browser use its regular multipart form submission.
        }

        event.preventDefault();
        uploadInProgress = true;
        form.setAttribute("aria-busy", "true");
        if (submitErrors) { submitErrors.hidden = true; }
        if (submissionProgress) { submissionProgress.hidden = false; }
        if (submissionProgressTitle) { submissionProgressTitle.textContent = form.dataset.sendingText || "Отправляем заявку…"; }
        if (submissionProgressDetail) { submissionProgressDetail.textContent = form.dataset.sendingDetail || "Не закрывайте страницу: после сохранения заявки откроется оплата."; }
        if (submissionProgressBar) { submissionProgressBar.hidden = false; submissionProgressBar.value = 0; }
        uploadProgress.hidden = false;
        uploadProgress.value = 0;
        showUploadStatus(uploadStatus.dataset.uploadingText || "Загрузка файла…");
        submitBtn.textContent = form.dataset.sendingText || "Отправляем заявку…";
        submitBtn.disabled = true;
        if (submissionProgress) { submissionProgress.scrollIntoView({ behavior: "smooth", block: "center" }); }

        xhr.upload.onprogress = function (progressEvent) {
          if (!progressEvent.lengthComputable || !progressEvent.total) { return; }
          var percent = Math.min(100, Math.round(progressEvent.loaded * 100 / progressEvent.total));
          uploadProgress.value = percent;
          if (submissionProgressBar) { submissionProgressBar.value = percent; }
          if (submissionProgressTitle) { submissionProgressTitle.textContent = (form.dataset.sendingText || "Загружаем файл…") + " " + percent + "%"; }
          if (submissionProgressDetail) { submissionProgressDetail.textContent = formatBytes(progressEvent.loaded) + " из " + formatBytes(progressEvent.total) + ". Не закрывайте страницу — оплата появится автоматически."; }
          showUploadStatus((uploadStatus.dataset.uploadingText || "Загрузка файла") + ": " + percent + "% (" + formatBytes(progressEvent.loaded) + " из " + formatBytes(progressEvent.total) + ")");
        };

        function finishWithError(message, errors) {
          uploadInProgress = false;
          form.removeAttribute("aria-busy");
          if (submitBtn) { submitBtn.textContent = submitButtonLabel; }
          syncSubmitButton();
          showUploadStatus(message);
          if (submissionProgressTitle) { submissionProgressTitle.textContent = message; }
          if (submissionProgressDetail) { submissionProgressDetail.textContent = "Проверьте интернет и нажмите кнопку отправки ещё раз."; }
          if (errors) { showSubmitErrors(errors); }
        }

        xhr.onload = function () {
          var result = null;
          try { result = JSON.parse(xhr.responseText); } catch (error) { result = null; }
          if (xhr.status >= 200 && xhr.status < 300 && result && result.ok && result.payment_widget_url && inlinePayment && paymentFrame) {
            uploadInProgress = false;
            form.removeAttribute("aria-busy");
            form.hidden = true;
            if (submissionProgress) { submissionProgress.hidden = true; }
            if (paymentSummary && result.summary) {
              paymentSummary.textContent = "Номер заявки: " + result.summary.public_number + " · К оплате: " + result.summary.fee_display + " ₽";
            }
            if (paymentFallback && result.payment_action && result.payment_fields) {
              paymentFallback.action = result.payment_action;
              Object.keys(result.payment_fields).forEach(function (name) {
                var input = document.createElement("input");
                input.type = "hidden";
                input.name = name;
                input.value = result.payment_fields[name];
                paymentFallback.appendChild(input);
              });
              paymentFallback.hidden = false;
            }
            inlinePayment.hidden = false;
            var paymentWidgetLoaded = false;
            paymentFrame.addEventListener("load", function () {
              paymentWidgetLoaded = true;
              if (paymentStatus) { paymentStatus.textContent = "Форма ЮKassa загружена. Выберите способ оплаты в окне ниже."; }
            }, { once: true });
            window.addEventListener("message", function (messageEvent) {
              if (messageEvent.source !== paymentFrame.contentWindow || !["https://yookassa.ru", "https://yoomoney.ru"].includes(messageEvent.origin)) { return; }
              var message = messageEvent.data;
              if (typeof message === "string") {
                try { message = JSON.parse(message); } catch (error) { return; }
              }
              if (!message || typeof message !== "object") { return; }
              if (message.m_type === "widgetSize") {
                var height = Number(message.height);
                if (Number.isFinite(height) && height >= 320 && height <= 1400) { paymentFrame.style.height = height + "px"; }
              } else if (message.m_type === "status" && paymentStatus) {
                var labels = { created: "Выберите способ оплаты в окне ЮKassa.", inprogress: "Платёж обрабатывается…", success: "Оплата прошла. Проверяем подтверждение…", failed: "Оплата не завершена. Можно попробовать ещё раз.", timeout: "Время оплаты истекло. Можно начать оплату снова." };
                paymentStatus.textContent = labels[message.status] || paymentStatus.textContent;
              }
            });
            paymentFrame.src = result.payment_widget_url;
            window.setTimeout(function () {
              if (!paymentWidgetLoaded && paymentStatus) {
                paymentStatus.textContent = form.dataset.paymentLoadingText || "Оплата загружается. Если это затянулось, используйте кнопку ниже.";
              }
            }, 15000);
            inlinePayment.scrollIntoView({ behavior: "smooth", block: "start" });
            return;
          }
          if (xhr.status >= 200 && xhr.status < 300 && result && result.ok && result.redirect) {
            showUploadStatus(uploadStatus.dataset.processingText || "Файл передан. Проверяем заявку…");
            uploadProgress.value = 100;
            if (submissionProgress) { submissionProgress.hidden = true; }
            window.location.assign(result.redirect);
            return;
          }
          var message = result && result.errors
            ? (uploadStatus.dataset.formErrorsText || "Исправьте ошибки и отправьте форму ещё раз")
            : (uploadStatus.dataset.failedText || "Не удалось отправить файл. Проверьте соединение и попробуйте ещё раз");
          finishWithError(message, result && result.errors);
        };
        xhr.onerror = function () {
          finishWithError(uploadStatus.dataset.failedText || "Не удалось отправить файл. Проверьте соединение и попробуйте ещё раз");
        };
        xhr.ontimeout = xhr.onerror;
        xhr.onabort = xhr.onerror;
        xhr.timeout = 15 * 60 * 1000;
        xhr.open("POST", form.action, true);
        xhr.setRequestHeader("X-Requested-With", "XMLHttpRequest");
        xhr.send(body);
      });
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

  /* Платные публикации: маска телефона, отображение выбранного файла и автообновление статуса обработки. */
  document.querySelectorAll(".pub-form [data-phone-mask]").forEach(function (input) {
    function formatRu(raw) {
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
    input.addEventListener("focus", function () { if (!input.value) { input.value = "+7 ("; } });
    input.addEventListener("input", function () { input.value = formatRu(input.value); });
    input.addEventListener("blur", function () { if (input.value === "+7 (" || input.value === "+7") { input.value = ""; } });
  });

  var pubCoverInput = document.querySelector("[data-pub-cover-input]");
  var pubCoverMeta = document.querySelector("[data-pub-cover-meta]");
  var pubCoverWarn = document.querySelector("[data-pub-cover-warn]");
  if (pubCoverInput && pubCoverMeta) {
    pubCoverInput.addEventListener("change", function () {
      var file = pubCoverInput.files && pubCoverInput.files[0];
      if (!file) {
        pubCoverMeta.hidden = true;
        pubCoverMeta.textContent = "";
        if (pubCoverWarn) { pubCoverWarn.hidden = true; pubCoverWarn.textContent = ""; }
        return;
      }
      var mb = (file.size / (1024 * 1024)).toFixed(2);
      pubCoverMeta.textContent = "Выбрана обложка: " + file.name + " (" + mb + " МБ)";
      pubCoverMeta.hidden = false;
      if (pubCoverWarn && window.URL && URL.createObjectURL) {
        var objUrl = URL.createObjectURL(file);
        var probe = new Image();
        probe.onload = function () {
          if (probe.naturalHeight > probe.naturalWidth) {
            pubCoverWarn.textContent = "Совет: выбрано вертикальное фото (" + probe.naturalWidth + "×" + probe.naturalHeight + "). На карточке на главной оно обрежется по центру — лучше смотрятся горизонтальные фото.";
            pubCoverWarn.hidden = false;
          } else {
            pubCoverWarn.hidden = true;
            pubCoverWarn.textContent = "";
          }
          URL.revokeObjectURL(objUrl);
        };
        probe.onerror = function () { URL.revokeObjectURL(objUrl); };
        probe.src = objUrl;
      }
    });
  }

  var pubFileInput = document.querySelector("[data-pub-file-input]");
  var pubFileMeta = document.querySelector("[data-pub-file-meta]");
  if (pubFileInput && pubFileMeta) {
    pubFileInput.addEventListener("change", function () {
      var file = pubFileInput.files && pubFileInput.files[0];
      if (!file) {
        pubFileMeta.hidden = true;
        pubFileMeta.textContent = "";
        return;
      }
      var mb = (file.size / (1024 * 1024)).toFixed(2);
      pubFileMeta.textContent = "Выбран файл: " + file.name + " (" + mb + " МБ)";
      pubFileMeta.hidden = false;
    });
  }

  var pollBox = document.querySelector("[data-pub-poll-url]");
  if (pollBox) {
    var pollUrl = pollBox.getAttribute("data-pub-poll-url");
    var pollTimer = window.setInterval(function () {
      fetch(pollUrl, { credentials: "same-origin" })
        .then(function (resp) { return resp.ok ? resp.json() : null; })
        .then(function (data) {
          if (data && data.ok && data.ready) {
            window.clearInterval(pollTimer);
            window.location.reload();
          }
        })
        .catch(function () {});
    }, 4000);
  }
  /* Editorial promo auto-carousel (sidebar on desktop, swipeable card on mobile) */
  document.querySelectorAll("[data-promo-carousel]").forEach((root) => {
    const slides = Array.from(root.querySelectorAll(".promo-strip__slide, .side-promo__slide"));
    if (slides.length <= 1) return;
    const prevBtn = root.querySelector("[data-promo-prev]");
    const nextBtn = root.querySelector("[data-promo-next]");
    const counter = root.querySelector("[data-promo-counter]");
    const progress = root.querySelector("[data-promo-progress]");
    const dotsWrap = root.querySelector("[data-promo-dots]");
    let idx = Math.max(0, slides.findIndex((s) => s.classList.contains("is-active")));
    let timer = null;
    let startX = 0;
    let startY = 0;
    let lastSwipeAt = 0;

    const dots = dotsWrap
      ? slides.map((_, i) => {
          const dot = document.createElement("span");
          dot.className = "promo-strip__dot" + (i === idx ? " is-active" : "");
          dotsWrap.appendChild(dot);
          return dot;
        })
      : [];

    function restartProgress() {
      if (!progress) return;
      progress.classList.remove("is-running");
      void progress.offsetWidth;
      progress.classList.add("is-running");
    }

    function show(next) {
      idx = (next + slides.length) % slides.length;
      slides.forEach((s, i) => s.classList.toggle("is-active", i === idx));
      dots.forEach((d, i) => d.classList.toggle("is-active", i === idx));
      if (counter) counter.textContent = `${idx + 1} / ${slides.length}`;
      restartProgress();
    }

    function start() {
      stop();
      root.classList.remove("is-paused");
      restartProgress();
      timer = window.setInterval(() => show(idx + 1), 4000);
    }

    function stop() {
      root.classList.add("is-paused");
      if (timer) {
        window.clearInterval(timer);
        timer = null;
      }
    }

    if (prevBtn) prevBtn.addEventListener("click", () => { show(idx - 1); start(); });
    if (nextBtn) nextBtn.addEventListener("click", () => { show(idx + 1); start(); });
    root.addEventListener("mouseenter", stop);
    root.addEventListener("mouseleave", start);
    root.addEventListener("focusin", stop);
    root.addEventListener("focusout", start);

    root.addEventListener(
      "touchstart",
      (e) => {
        if (e.touches.length !== 1) return;
        startX = e.touches[0].clientX;
        startY = e.touches[0].clientY;
        stop();
      },
      { passive: true }
    );
    root.addEventListener(
      "touchend",
      (e) => {
        if (e.changedTouches.length !== 1) {
          start();
          return;
        }
        const dx = e.changedTouches[0].clientX - startX;
        const dy = e.changedTouches[0].clientY - startY;
        if (Math.abs(dx) > 36 && Math.abs(dx) > Math.abs(dy) * 1.2) {
          lastSwipeAt = Date.now();
          show(dx < 0 ? idx + 1 : idx - 1);
        }
        start();
      },
      { passive: true }
    );
    root.addEventListener("touchcancel", start, { passive: true });
    root.addEventListener("click", (e) => {
      if (Date.now() - lastSwipeAt < 350) {
        e.preventDefault();
      }
    });

    if (counter) counter.textContent = `${idx + 1} / ${slides.length}`;
    start();
  });
})();
