/*
 * 조각으로 오는 답을 한 말풍선에 이어 붙이는 일 (Z-4, 2026-12-04).
 *
 * AI 는 답을 글자 몇 개씩 조각으로 보냅니다. 조각마다 줄을 만들면 답이
 *
 *   목
 *   차를 만들었고
 *   , 지
 *
 * 처럼 보입니다. 실제로 그렇게 보였습니다. 그래서 조각은 글만 모으고, 말풍선은
 * **처음 한 번만** 만듭니다. 마크다운은 이어 붙인 전체 글로 다시 그립니다.
 *
 * 조각마다 다시 그리면 긴 답에서 화면이 버벅입니다. 100ms 에 한 번만 그리고,
 * 그 사이에 온 글은 다음 차례에 함께 그립니다. 답이 끝나면 `flush()` 로
 * 마지막 글까지 그립니다. 그래야 끝의 몇 글자가 빠지지 않습니다.
 *
 * 이 파일은 브라우저와 시험(node) 둘 다에서 읽습니다. 그래서 시계와 타이머를
 * 바깥에서 넣을 수 있게 두었습니다.
 */

(function (global) {
  "use strict";

  /** 다시 그리는 간격 (ms). */
  var EVERY_MS = 100;

  function createStream(options) {
    var settings = options || {};
    var open = settings.open;
    var draw = settings.draw;
    var every = settings.every === undefined ? EVERY_MS : settings.every;
    var now = settings.now || function () { return Date.now(); };
    var later = settings.later || function (fn, ms) { return setTimeout(fn, ms); };
    var cancel = settings.cancel || function (id) { clearTimeout(id); };

    var text = "";
    var bubble = null;
    var timer = null;
    var painted = 0;

    function paint() {
      timer = null;
      painted = now();
      if (!bubble) bubble = open();
      draw(bubble, text);
    }

    return {
      /** 조각 하나를 더합니다. */
      push: function (chunk) {
        if (!chunk) return;
        text += chunk;
        if (timer !== null) return; // 이미 그릴 차례를 잡아 두었습니다
        var wait = every - (now() - painted);
        if (wait <= 0) paint();
        else timer = later(paint, wait);
      },
      /** 남은 글까지 지금 그립니다. 답이 끝났을 때 부릅니다. */
      flush: function () {
        if (timer !== null) {
          cancel(timer);
          timer = null;
        }
        if (text) paint();
      },
      /** 지금까지 이어 붙인 전체 글. */
      get text() {
        return text;
      },
      /** 이 답을 담고 있는 말풍선. 조각이 올 때 한 번만 만듭니다. */
      get bubble() {
        return bubble;
      },
    };
  }

  var api = { createStream: createStream, EVERY_MS: EVERY_MS };

  if (typeof module !== "undefined" && module.exports) module.exports = api;
  if (global) global.ChatStream = api;
})(typeof window !== "undefined" ? window : null);
