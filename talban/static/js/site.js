/* Небольшие удобства страницы. Без этого файла сайт остаётся полностью рабочим:
   меню открывается, поиск ищет, видео открывается по ссылке на сервисе. */
(function () {
  "use strict";

  var STAGGER_MS = 80;
  /* Плавное появление блоков при прокрутке; соседние блоки выходят с небольшой задержкой. */
  function setUpReveal() {
    /* Картинки и плееры внутри текста статьи тоже появляются плавно. */
    document.querySelectorAll(".prose figure, .prose > img, .prose audio, .prose table").forEach(function (block) {
      block.setAttribute("data-reveal", "");
    });
    var items = Array.prototype.slice.call(document.querySelectorAll("[data-reveal], .shutter"));
    if (!("IntersectionObserver" in window)) {
      items.forEach(function (item) { item.classList.add("is-in"); });
      return;
    }
    var observer = new IntersectionObserver(function (entries) {
      var order = 0;
      entries.forEach(function (entry) {
        if (!entry.isIntersecting) { return; }
        entry.target.style.transitionDelay = (order * STAGGER_MS) + "ms";
        entry.target.classList.add("is-in");
        observer.unobserve(entry.target);
        order += 1;
      });
    }, { rootMargin: "0px 0px -8% 0px" });
    items.forEach(function (item) { observer.observe(item); });
  }

  /* Меню рубрик закрывается по Esc и по щелчку мимо. */
  function setUpMenu() {
    var menu = document.querySelector(".menu");
    if (!menu) { return; }
    document.addEventListener("click", function (event) {
      if (menu.open && !menu.contains(event.target)) { menu.open = false; }
    });
    document.addEventListener("keydown", function (event) {
      if (event.key === "Escape" && menu.open) {
        menu.open = false;
        menu.querySelector("summary").focus();
      }
    });
  }

  /* Кнопки якутских букв вставляют букву в поле поиска на место курсора. */
  function setUpLetterKeys() {
    document.querySelectorAll(".search").forEach(function (form) {
      var field = form.querySelector(".search__field");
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
  }

  /* Плеер видео подгружается с внешнего сервиса только после нажатия. */
  function setUpVideo() {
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
  }

  setUpReveal();
  setUpMenu();
  setUpLetterKeys();
  setUpVideo();
})();
