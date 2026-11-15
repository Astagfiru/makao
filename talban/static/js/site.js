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

  /* В меню рубрик на телефоне текущая рубрика прокручивается в видимую часть. */
  var current = document.querySelector(".head__nav [aria-current]");
  if (current && current.scrollIntoView) {
    current.scrollIntoView({ block: "nearest", inline: "center" });
  }
})();
